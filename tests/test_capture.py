"""Synthetic offline captures. No recordings or local garage are required."""

import csv
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import check_capture as cli
from src.telemetry.packet import parse_packet
from src.tuning.review import sample_packet


class CaptureTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "capture.bin"

    def test_binary_cli_counts_runs_and_skips_duplicates(self):
        self.path.write_bytes(
            sample_packet(0)
            + b"".join(sample_packet(t) for t in range(0, 15001, 25))
            + bytes(324)
            + sample_packet(15025)
        )
        output = io.StringIO()
        with redirect_stdout(output):
            cli.main([str(self.path), "--json"])
        result = json.loads(output.getvalue())
        self.assertEqual((result["records"], result["idle"], result["skipped_active"]), (604, 1, 1))
        (car,) = result["vehicles"]
        self.assertEqual((car["runs"], car["frames"], car["bends"]), (2, 602, 2))
        self.assertEqual(car["speed_mismatches"], 0)
        self.assertFalse(result["warnings"])

    def test_fhs1_and_length_prefixed_container_boundaries(self):
        payloads = [sample_packet(t) for t in range(0, 7000, 25)]
        for kind, header, fmt in (
            ("fhs1", struct.pack("<4sHHd", b"FHS1", 1, 0, 0), "<IH"),
            ("length_prefixed", b"", "<I"),
        ):
            with self.subTest(kind=kind):

                def size(n, fmt=fmt, header=header):
                    return struct.pack(fmt, 0, n) if header else struct.pack(fmt, n)

                self.path.write_bytes(header + b"".join(size(len(p)) + p for p in payloads))
                result = cli.check_capture(self.path)
                self.assertEqual((result["source"], result["records"]), (kind, len(payloads)))
                self.assertEqual(result["vehicles"][0]["bends"], 1)
                self.path.write_bytes(header + size(324) + payloads[0] + size(331) + payloads[1])
                with self.assertRaises(ValueError):
                    cli.check_capture(self.path)

    def test_bad_packet_or_truncated_tail_stops_validation(self):
        for payload in (b"", sample_packet(0) + b"x", bytes([2]) + bytes(323)):
            with self.subTest(size=len(payload)):
                self.path.write_bytes(payload)
                with self.assertRaises(ValueError):
                    cli.check_capture(self.path)

    def test_six_clean_bends_score_once_each_and_only_after_warmup(self):
        with self.path.open("wb") as stream:
            for lap in range(6):
                for offset in range(0, 7000, 25):
                    t = lap * 7000 + offset
                    frame = bytearray(sample_packet(offset))
                    struct.pack_into("<I", frame, 4, t)
                    struct.pack_into("<f", frame, 308, t / 1000)
                    struct.pack_into("<4f", frame, 164, 0.29, 0.31, 0.23, 0.21)
                    stream.write(frame)
        (car,) = cli.check_capture(self.path)["vehicles"]
        self.assertEqual((car["bends"], car["accepted"], car["max_prior_matches"]), (6, 6, 5))
        self.assertEqual(car["statuses"], {"learning": 5, "typical": 1})

    def test_replaying_one_bend_does_not_satisfy_the_minimum(self):
        packets = []
        for offset in range(0, 7000, 25):
            p = bytearray(sample_packet(offset))
            struct.pack_into("<4f", p, 164, 0.3, 0.3, 0.2, 0.2)
            packets.append(p)
        self.path.write_bytes(b"".join(packets) * 6)
        (car,) = cli.check_capture(self.path)["vehicles"]
        self.assertEqual((car["runs"], car["accepted"], car["max_prior_matches"]), (6, 1, 0))

    def write_csv(self, **changes):
        path = self.path.with_suffix(".csv")
        row = {k: "0" for k in reversed(cli.CSV_FIELDS) if k is not None}
        row.update(
            dash_base=244,
            is_race_on=1,
            timestamp_ms=900,
            car_ordinal=101,
            car_class=3,
            car_performance_index=775,
            drivetrain_type=2,
            position_x=11.5,
            velocity_z=30,
            speed=30,
            steer=-30,
            brake=46,
            tire_temp_fl=176,
            tire_slip_angle_fr=1.5,
            wheel_rot_speed_rl=77,
            wheel_in_puddle_rr=0.1,
            ignored="True",
        )
        for key, value in changes.items():
            if value is None:
                del row[key]
            else:
                row[key] = value
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=row)
            writer.writeheader()
            writer.writerow(row)
        return path

    def test_csv_uses_column_names_and_warns_about_omitted_fields(self):
        path = self.write_csv()
        (packet,) = cli._csv_packets(path)
        frame = parse_packet(packet)
        self.assertEqual((frame.timestamp_ms, frame.position_x, frame.tire_temp.fl), (900, 11.5, 80))
        self.assertEqual((frame.steer, frame.brake, frame.wheel_rotation_speed.rl), (-30, 46, 77))
        self.assertEqual((frame.tire_slip_angle.fr, frame.wheel_in_puddle.rr), (1.5, 1))
        result = cli.check_capture(path)
        self.assertIn("collision", result["warnings"][0])
        (car,) = result["vehicles"]
        self.assertEqual((car["ordinal"], car["pi"], car["drivetrain"]), (101, 775, "AWD"))
        self.assertEqual((car["bends"], car["accepted"]), (0, 0))

    def test_csv_rejects_missing_misidentified_or_invalid_data(self):
        for change in (
            {"speed": None},
            {"dash_base": 232},
            {"steer": -200},
            {"gear": 1.3},
            {"speed": "nan"},
            {"brake": ""},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                cli.check_capture(self.write_csv(**change))

    def test_history_is_past_only_per_vehicle_and_excludes_rejected_bends(self):
        # Isolate replay ordering by treating each frame as one candidate.
        packets = []
        for i, pi in enumerate([900, 900, 901, 900] + [900] * 241):
            packet = bytearray(sample_packet(25 * i))
            struct.pack_into("<i", packet, 220, pi)
            packets.append(packet)
        self.path.write_bytes(b"".join(packets))
        seen = []

        def evaluate(corner, probe, points, reason, prior, label):
            self.assertEqual(label, "offline")
            seen.append(list(prior))
            return {"status": "test", "accepted": len(seen) != 2, "count": len(prior)}

        feed = self.enterContext(patch.object(cli.BendCollector, "feed"))
        feed.side_effect = lambda run_id, f: [([f], f.timestamp_ms)]
        self.enterContext(patch.object(cli, "extract", side_effect=lambda w, t: ({}, None, [t], None)))
        self.enterContext(patch.object(cli, "evaluate", side_effect=evaluate))
        self.enterContext(
            patch.object(
                cli, "prepare_history", side_effect=lambda t, e, p, r, h: (p, r, [v[2] for v in h])
            )
        )
        first, second = cli.check_capture(self.path)["vehicles"]
        self.assertEqual(seen[:4], [[], [[10000]], [], [[10000]]])
        self.assertEqual((first["accepted"], second["accepted"]), (243, 1))
        self.assertEqual(first["max_prior_matches"], 240)
        self.assertEqual((seen[-1][0], seen[-1][-1]), ([10100], [16075]))
