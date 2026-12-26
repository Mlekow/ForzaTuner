"""Replay FH6 telemetry in file order with isolated, in-memory vehicle histories.

uv run --frozen python -m scripts.check_capture capture.bin --json

Supply a ForzaTuner .fh6raw file, 324-byte UDP payloads (plain, uint32 length-prefixed
or FHS1), or FH6 Logger CSV.
Use one setup per vehicle per file. The replay never reads or trains the live garage.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import struct
from collections import Counter, defaultdict
from pathlib import Path

from src.telemetry.packet import PACKET_FORMAT, PACKET_SIZE, parse_packet
from src.telemetry.recording import MAGIC, inspect_file, iter_file
from src.telemetry.store import TelemetryStore
from src.tuning.inputs import speed_mismatch
from src.tuning.learning import (
    MAX_BENDS,
    BendCollector,
    evaluate,
    extract,
    prepare_history,
)

CSV_WARNING = (
    "Logger CSV omits car group and collision fields. Collision checks are incomplete. "
    "Use raw FH6 frames for full validation."
)


def _wheels(*channels):
    return [f"{channel}_{wheel}" for channel in channels for wheel in ("fl", "fr", "rl", "rr")]


# Translate logger headers by name. Use the same packet parser and units as UDP.
# None marks the three omitted wire fields at offsets 232 through 243.
CSV_FIELDS = [
    "is_race_on",
    "timestamp_ms",
    "engine_max_rpm",
    "engine_idle_rpm",
    "current_engine_rpm",
    *(f"{key}_{axis}" for key in ("acceleration", "velocity", "angular_velocity") for axis in "xyz"),
    "yaw",
    "pitch",
    "roll",
    *_wheels(
        "norm_susp_travel",
        "tire_slip_ratio",
        "wheel_rot_speed",
        "wheel_on_rumble",
        "wheel_in_puddle",
        "surface_rumble",
        "tire_slip_angle",
        "tire_combined_slip",
        "susp_travel_m",
    ),
    "car_ordinal",
    "car_class",
    "car_performance_index",
    "drivetrain_type",
    "num_cylinders",
    None,
    None,
    None,
    "position_x",
    "position_y",
    "position_z",
    "speed",
    "power",
    "torque",
    *_wheels("tire_temp"),
    "boost",
    "fuel",
    "distance_traveled",
    "best_lap",
    "last_lap",
    "current_lap",
    "current_race_time",
    "lap_number",
    "race_position",
    "accel",
    "brake",
    "clutch",
    "handbrake",
    "gear",
    "steer",
    "normalized_driving_line",
    "normalized_ai_brake_difference",
]


def _csv_packets(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.DictReader(source, strict=True)
        names = rows.fieldnames or []
        missing = (set(CSV_FIELDS) - {None} | {"dash_base"}) - set(names)
        if missing:
            raise ValueError(f"Missing CSV columns: {', '.join(sorted(missing))}")
        if len(names) != len(set(names)):
            raise ValueError("Duplicate CSV columns")
        for row in rows:
            if None in row or None in row.values() or row["dash_base"] != "244":
                raise ValueError(
                    f"CSV line {rows.line_num}: expected complete FH6 row with dash_base=244"
                )
            values = []
            try:
                for i, name in enumerate(CSV_FIELDS):
                    value = 0.0 if name is None else float(row[name])
                    if not math.isfinite(value):
                        raise ValueError("non-finite value")
                    if 33 <= i < 37:
                        # This logger represents puddle flags as floats. Keep any nonzero flag.
                        value = int(value != 0)
                    elif i < 2 or 29 <= i < 33 or 53 <= i < 59 or i >= 78:
                        if not value.is_integer():
                            raise ValueError("expected integer")
                        value = int(value)
                    values.append(value)
                yield struct.pack(PACKET_FORMAT, *values)
            except (ValueError, OverflowError, struct.error) as exc:
                raise ValueError(f"CSV line {rows.line_num}: {exc}") from exc


def _framing(path):
    if path.suffix.lower() == ".csv":
        return "logger_csv"
    with path.open("rb") as source:
        head = source.read(4)
    if head == MAGIC:
        return "fh6raw"
    if head == b"FHS1":
        return "fhs1"
    if head == struct.pack("<I", PACKET_SIZE):
        return "length_prefixed"
    return "udp324"


def _binary_packets(path, kind):
    """The first four bytes in raw FH6 are always IsRaceOn (0 or 1)."""
    header = {"udp324": 0, "length_prefixed": 4, "fhs1": 6}[kind]
    with path.open("rb") as source:
        if kind == "fhs1":
            meta = source.read(16)
            if len(meta) != 16 or struct.unpack_from("<H", meta, 4)[0] != 1:
                raise ValueError("Invalid FHS1 header")
        while record := source.read(header + PACKET_SIZE):
            offset = source.tell() - len(record)
            if len(record) != header + PACKET_SIZE:
                raise ValueError(f"Truncated payload at byte {offset}")
            if (
                header
                and int.from_bytes(record[4:6] if header == 6 else record[:4], "little") != PACKET_SIZE
            ):
                raise ValueError(f"Expected a 324-byte payload at byte {offset}")
            yield record[header:]


def check_capture(path: Path) -> dict:
    """Score a bend against prior accepted bends of this vehicle, then learn."""
    kind = _framing(path)
    logger = kind == "logger_csv"
    warnings = [CSV_WARNING] if logger else []
    if kind == "fh6raw":
        meta = inspect_file(path)
        if meta["incomplete"]:
            warnings.append(meta["error"] or f"{meta['dropped']} datagrams dropped while recording")
        packets = iter_file(path)
    else:
        source = _csv_packets(path) if logger else _binary_packets(path, kind)
        packets = ((None, packet) for packet in source)
    store, collector = TelemetryStore(history_seconds=1), BendCollector()
    history = defaultdict(list)
    vehicles = {}
    total = idle = skipped = invalid = 0
    previous = None
    for total, (elapsed, packet) in enumerate(packets, 1):
        frame = parse_packet(packet)
        if frame is None:
            if kind == "fh6raw":
                invalid += 1
                continue
            raise ValueError(f"Invalid FH6 frame {total}")
        run_id = store.update(frame, now=elapsed / 1e9 if elapsed is not None else None)
        if not frame.is_race_on:
            idle += 1
            continue
        if run_id is None:
            skipped += 1
            continue
        key = (frame.car_ordinal, frame.car_class, frame.car_pi, frame.drivetrain)
        if key not in vehicles:
            vehicles[key] = {
                "ordinal": frame.car_ordinal,
                "class": frame.car_class_name,
                "pi": frame.car_pi,
                "drivetrain": frame.drivetrain_name,
                "runs": 0,
                "frames": 0,
                "speed_mismatches": 0,
                "bends": 0,
                "accepted": 0,
                "max_prior_matches": 0,
                "statuses": Counter(),
                "reasons": Counter(),
            }
        car = vehicles[key]
        car["runs"] += run_id != previous
        previous = run_id
        car["frames"] += 1
        car["speed_mismatches"] += speed_mismatch(frame)
        for window, start in collector.feed(run_id, frame):
            candidate = extract(window, start)
            if candidate is None:
                continue
            corner, probe, points, reason = candidate
            prior = history[key]
            points, reason, peers = prepare_history(start, corner.get("end_ms"), points, reason, prior)
            result = evaluate(corner, probe, points, reason, peers, label="offline")
            car["bends"] += 1
            car["statuses"][result["status"]] += 1
            car["max_prior_matches"] = max(car["max_prior_matches"], result["count"])
            if result.get("reason"):
                car["reasons"][result["reason"]] += 1
            if result["accepted"]:
                prior.append((start, corner.get("end_ms"), points))
                del prior[:-MAX_BENDS]
                car["accepted"] += 1
    if invalid:
        warnings.append(f"Skipped {invalid} invalid UDP datagrams")
    if total == invalid:
        raise ValueError("No FH6 frames in capture")
    return {
        "source": kind,
        "warnings": warnings,
        "records": total,
        "invalid": invalid,
        "idle": idle,
        "skipped_active": skipped,
        "vehicles": list(vehicles.values()),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--json", action="store_true", help="Print a machine-readable summary")
    args = parser.parse_args(argv)
    try:
        summary = check_capture(args.capture)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(summary, indent=2))
        return
    print(
        f"Offline only | {summary['records']} records | {summary['idle']} idle | "
        f"{summary['skipped_active']} duplicate or out-of-order frames skipped"
    )
    for warning in summary["warnings"]:
        print(warning)
    for car in summary["vehicles"]:
        print(
            f"#{car['ordinal']} {car['class']} {car['pi']} {car['drivetrain']} | "
            f"{car['runs']} runs | {car['frames']} frames | {car['speed_mismatches']} speed mismatches | "
            f"{car['bends']} bends | {car['accepted']} learned | "
            f"up to {car['max_prior_matches']} prior matches"
        )
        for key in ("statuses", "reasons"):
            if car[key]:
                print(f"  {key}: " + ", ".join(f"{k}={v}" for k, v in car[key].items()))


if __name__ == "__main__":
    main()
