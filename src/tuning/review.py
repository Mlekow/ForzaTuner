"""Read-only review payloads. Analyze every sample, thin only the plotted traces."""

from __future__ import annotations

import math
import statistics
import struct
from bisect import bisect_left, bisect_right

from src.telemetry.packet import TelemetryData, parse_packet
from src.telemetry.store import Window

from .analyzer import HandlingReport, analyze_telemetry, build_structured_diagnosis
from .corners import MAX_GAP_MS, SPEED_MIN_MS, axle_slip
from .dynamics import WINDOW_MS
from .inputs import speed_mismatch


def sample_packet(ms: int, variant: str = "a") -> bytes:
    """Independent byte-offset fixture. Two artificial bends, not a physics simulation."""
    t = ms / 1000
    p = bytearray(324)
    first = 2 <= t < 6
    second = 9 <= t < 12
    lat = (
        math.sin(math.pi * (t - 2) / 4)
        if first
        else (-0.94 * math.sin(math.pi * (t - 9) / 3) if second else 0)
    )
    speed = 39 - 15 * math.exp(-(((t - 3.9) / 1.6) ** 2)) - 11 * math.exp(-(((t - 10.2) / 1.4) ** 2))
    throttle = 0.86 if t < 1 or 5.4 <= t < 8 or t >= 10.6 else 0.12
    # C shifts 300 ms of braking while preserving both whole-corner pedal averages.
    braking = 1 <= t < 2.70
    if variant == "c":
        braking = 1 <= t < 2.4 or 2.85 <= t < 3.15
    brake = 0.65 if braking or 8 <= t < 9.6 else 0
    throttle = 0 if brake else throttle
    slip_end = {"a": 4.9, "a2": 4.85}.get(variant, 3.65)
    front = abs(lat) * (0.86 + (0.54 if 3.15 <= t < slip_end else 0))
    rear = abs(lat) * (0.66 + (1.05 if 10.6 <= t < 11.25 else 0))
    long_g = 0.48 * throttle - 1.18 * brake
    gear = 3 if speed < 30 else 4
    struct.pack_into("<iI3f", p, 0, 1, 10000 + ms, 8500.0, 900.0, speed * 700 / gear)
    # Two distinct response patterns. Keep synthetic input identical across A/A2/B.
    # In bend 1 the driver adds steering while rotation per metre plateaus.
    steer = int(lat * 63)
    vx = 0.0
    if 2.85 <= t < 3.55:
        lat = 0.0097 * speed**2 / 9.81
        steer += 7 if t >= 3.15 else 0
    # In bend 2 the car rotates to the left while its velocity moves outward.
    # Positive local X is right. Include dVx/dt in the yaw channel.
    dvx = 0.0
    if 10.60 <= t < 11.40:
        dvx = 8 if t < 10.90 else -4.8
        vx = 8 * (t - 10.60) if t < 10.90 else 2.4 - 4.8 * (t - 10.90)
    vz = math.sqrt(speed**2 - vx**2)
    yaw_rate = (lat * 9.81 - dvx) / vz
    struct.pack_into("<6f", p, 20, lat * 9.81, 0.0, long_g * 9.81, vx, 0.0, vz)
    struct.pack_into("<f", p, 48, yaw_rate)
    struct.pack_into("<4f", p, 100, *([speed / 0.34] * 4))
    if 10.6 <= t < 11.25:
        # RWD, inside left rear slips alone. A repeat can promote a lock test.
        struct.pack_into("<2f", p, 92, 1.35, 0.25)
        struct.pack_into("<f", p, 108, 1.25 * speed / 0.34)
    struct.pack_into(
        "<4f", p, 68, 0.51 + lat * 0.14, 0.51 - lat * 0.14, 0.47 + lat * 0.12, 0.47 - lat * 0.12
    )
    struct.pack_into("<4f", p, 164, front * 0.98, front * 1.02, rear * 0.98, rear * 1.02)
    struct.pack_into("<5i", p, 212, 3482, 4, 900, 1, 8)
    struct.pack_into("<4f", p, 244, 260 - 25 * math.sin(0.52 * t), 9.0, 100 + 28 * t, speed)
    struct.pack_into("<4f", p, 268, 181 + 3 * lat, 178 - 3 * lat, 173 + 2 * lat, 170 - 2 * lat)
    struct.pack_into("<fH6Bb", p, 308, t, 1, 1, int(throttle * 255), int(brake * 255), 0, 0, gear, steer)
    return bytes(p)


def sample_window(variant: str) -> Window:
    frames = [parse_packet(sample_packet(ms, variant)) for ms in range(0, 15001, 25)]
    return Window(frames, "sample-" + variant, False, 0.0)


def quality(frames: list[TelemetryData]) -> dict:
    """Independent speed channels help flag a shifted layout or a damaged recording."""
    moving = mismatches = gaps = 0
    last = None
    for f in frames:
        if last is not None and f.timestamp_ms - last > MAX_GAP_MS:
            gaps += 1
        last = f.timestamp_ms
        if not f.is_race_on or f.speed_ms < SPEED_MIN_MS:
            continue
        moving += 1
        if speed_mismatch(f):
            mismatches += 1
    span = frames[-1].timestamp_ms - frames[0].timestamp_ms if frames else 0
    return {
        "mean_hz": round((len(frames) - 1) * 1000 / span, 1) if span > 0 else None,
        "gaps": gaps,
        "speed_checks": moving,
        "speed_mismatches": mismatches,
        "suspect": moving >= 12 and mismatches >= 0.2 * moving,
    }


def summary(window: Window) -> dict:
    frames = window.frames
    result = {**window.metadata(), "sample_count": len(frames), "quality": quality(frames)}
    if not frames:
        return result
    speed = [f.speed_kmh for f in frames]
    rpm = [f.current_rpm for f in frames]
    front, rear = zip(*(axle_slip(f) for f in frames))
    return {
        **result,
        "car": frames[-1].to_dict()["car"],
        "duration_seconds": (frames[-1].timestamp_ms - frames[0].timestamp_ms) / 1000,
        "speed_kmh": {"avg": round(statistics.mean(speed), 1), "max": round(max(speed), 1)},
        "rpm": {"avg": round(statistics.mean(rpm)), "max": round(max(rpm))},
        "slip_normalized": {
            "front_avg": round(statistics.mean(front), 3),
            "rear_avg": round(statistics.mean(rear), 3),
        },
    }


def _motion_windows(frames, corners):
    """Short unsampled excerpts for calibration. Keep them out of pins and the journal."""
    fields = (
        "timestamp_ms",
        "speed_ms",
        "velocity_x",
        "velocity_y",
        "velocity_z",
        "acceleration_x",
        "angular_velocity_y",
        "roll",
        "pitch",
        "steer",
        "accel",
        "brake",
        "clutch",
        "gear",
    )
    wheel_fields = ("tire_slip_angle", "tire_slip_ratio", "wheel_rotation_speed", "suspension_travel")
    stamps = [f.timestamp_ms for f in frames]
    windows = []
    for i, corner in enumerate(corners):
        if not (corner["clean"] and corner["complete"] and corner.get("event")):
            continue
        onset = corner["start_ms"] + corner["event"]["offset_ms"]
        # Keep one bracketing sample at each edge for partial intervals.
        start = max(0, bisect_right(stamps, onset - WINDOW_MS) - 1)
        stop = bisect_left(stamps, onset + WINDOW_MS) + 1
        windows.append(
            {
                "corner_index": i,
                "onset_ms": onset,
                "frames": [
                    {
                        **{k: getattr(f, k) for k in fields},
                        **{k: getattr(f, k).to_dict() for k in wheel_fields},
                    }
                    for f in frames[start:stop]
                ],
            }
        )
    return windows


def review(window: Window, *, structured=False, trace=False, sample=None, full_trace=False) -> dict:
    frames = window.frames
    check = quality(frames)
    if check["suspect"]:
        report = HandlingReport(
            [],
            None,
            "Speed and velocity magnitude disagree. Verify the FH6 source and layout.",
            status="suspect",
        )
    else:
        report = analyze_telemetry(frames)
    result = build_structured_diagnosis(report) if structured else report.to_dict()
    result.update(window.metadata(), quality=check)
    if sample:
        result.update(source="sample", sample=sample, connected=False, seconds_since_update=None)
    if frames:
        result["car"] = frames[-1].to_dict()["car"]
        result["start_ms"] = frames[0].timestamp_ms
        result["end_ms"] = frames[-1].timestamp_ms
    if trace:
        result["motion_windows"] = _motion_windows(frames, report.corners)
        # Reserve exact onset timestamps so the cursor and the evidence agree
        # even on a thinned trace. The remaining samples cover the full window.
        markers = {c["start_ms"] + c["event"]["offset_ms"] for c in report.corners if c.get("event")}
        indices = {i for i, f in enumerate(frames) if f.timestamp_ms in markers}
        span_ms = frames[-1].timestamp_ms - frames[0].timestamp_ms if frames else 0
        # Keep ~6 Hz on extended previews too. Replay clips retain all samples.
        budget = min(1801, max(361, 1 + span_ms * 6 // 1000))
        count = len(frames) if full_trace or len(frames) <= budget else budget - len(indices)
        indices.update(round(i * (len(frames) - 1) / max(1, count - 1)) for i in range(count))
        result["trace"] = [
            {
                **frames[i].to_dict(),
                "world_m": [frames[i].position_x, frames[i].position_y, frames[i].position_z],
            }
            for i in sorted(indices)
        ]
    return result
