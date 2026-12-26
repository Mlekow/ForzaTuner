"""Synthetic closed-course telemetry. Coordinates and times test logic, not vehicle physics."""

import math
import struct
import tempfile
import unittest
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

from src.telemetry.recording import Recorder
from src.tuning.laps import lap_match, scan_laps
from src.tuning.replay import open_replay
from tests.aba_packets import aba_packet


@lru_cache(maxsize=1)
def _stations():
    speeds = [struct.unpack_from("<f", aba_packet(t), 256)[0] for t in range(0, 15001, 25)]
    result = [0.0]
    for a, b in pairwise(speeds):
        result.append(result[-1] + (a + b) * 0.025 / 2)
    return result


def closed_packet(ms, variant="a", *, start_ms=0, duration_ms=15000, number=1, reverse=False, offset=0):
    """A marked circuit with two P2 bends. Change time on the final straight only."""
    lap, t = divmod(ms - start_ms, duration_ms)
    rate = 1.0
    if t > 12000:
        u = (t - 12000) / (duration_ms - 12000)
        rate += (15000 - duration_ms) * 6 * u * (1 - u) / (duration_ms - 12000)
        t += (15000 - duration_ms) * u * u * (3 - 2 * u)
    p = bytearray(aba_packet(int(t), "b" if variant == "remote_cost" else variant))
    if variant == "remote_cost" and 11250 <= t < 11575:
        struct.pack_into("<2f", p, 164, 1.4, 1.4)
    if rate != 1:
        speed = struct.unpack_from("<f", p, 256)[0] * rate
        struct.pack_into("<f", p, 256, speed)
        struct.pack_into("<f", p, 40, speed)
    path = _stations()
    i = int(t // 25)
    distance = path[i] + (path[i + 1] - path[i]) * (t / 25 - i)
    radius = path[-1] / math.tau
    angle = distance / radius * (-1 if reverse else 1)
    struct.pack_into(
        "<3f", p, 244, 90 + radius * math.cos(angle) + offset, 9, 120 + radius * math.sin(angle)
    )
    struct.pack_into("<I", p, 4, 10000 + ms)
    struct.pack_into(
        "<4fH",
        p,
        296,
        duration_ms / 1000,
        duration_ms / 1000,
        ((ms - start_ms) % duration_ms) / 1000,
        ms / 1000,
        number + lap,
    )
    return bytes(p)


class ClosedLaps(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.rec = Recorder(Path(tmp), queue_size=18000)
        self.addCleanup(self.rec.stop)

    def capture(self, stream):
        rid = self.rec.start()["id"]
        for run, packet in stream:
            self.rec.receive(packet)
            self.rec.mark_run(run)
        self.assertEqual(self.rec.stop()["dropped"], 0)
        return scan_laps(open_replay(self.rec, rid))

    def lap(self, change=None, **kwargs):
        duration = kwargs.get("duration_ms", 15000)

        def packets():
            for t in range(-100, duration + 100, 25):
                p = bytearray(closed_packet(30000 + t, start_ms=30000, **kwargs))
                if change is not None and change(t, p) is False:
                    continue
                yield "a" * 32, bytes(p)

        (only,) = self.capture(packets())
        return only

    def test_only_observed_boundaries_and_original_clocks(self):
        rows = self.capture(("a" * 32, closed_packet(t, number=5)) for t in range(14000, 46500, 25))
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["number"] for r in rows], [6, 7])
        self.assertEqual([r["indices"] for r in rows], [[0, 1], [2, 3]])
        self.assertEqual([r["reasons"] for r in rows], [[], []])
        first, second = rows
        self.assertLess(first["guard_ns"], first["start_ns"])
        self.assertEqual(first["start_ms"], 25000)
        self.assertEqual(first["end_ms"], second["start_ms"])
        self.assertEqual(first["end_ns"], second["start_ns"])
        self.assertEqual(first["offset_ms"], 1000)
        self.assertEqual(first["time_ms"], 15000)
        self.assertEqual(len(first["path"]), 257)
        self.assertEqual(len(first["controls"]), 100)
        self.assertTrue(all(len(c) == 3 for c in first["controls"]))
        self.assertTrue(max(c[2] for c in first["controls"]) > 20)
        self.assertTrue(min(c[2] for c in first["controls"]) < -20)
        self.assertEqual(first["controls"], second["controls"])
        self.assertFalse(lap_match(first, second))

    def test_one_boundary_or_missing_lap_sensor_gives_no_lap(self):
        self.assertEqual(self.capture(("a" * 32, closed_packet(t)) for t in range(0, 30000, 25)), [])
        self.assertEqual(self.capture(("a" * 32, aba_packet(t)) for t in range(0, 31000, 25)), [])

    def test_segment_break_does_not_join_two_half_laps(self):
        self.assertEqual(
            self.capture(
                ("a" * 32 if t < 23000 else "b" * 32, closed_packet(t)) for t in range(14800, 31000, 25)
            ),
            [],
        )

    def test_clock_restarts_are_scanned_inside_each_run(self):
        rows = self.capture(
            (run * 32, closed_packet(t)) for run in ("a", "b") for t in range(14800, 31000, 25)
        )
        self.assertEqual([r["segment"] for r in rows], [0, 1])
        self.assertEqual([r["indices"] for r in rows], [[0, 1], [2, 3]])
        self.assertEqual(rows[0]["start_ms"], rows[1]["start_ms"])
        self.assertLess(rows[0]["end_ns"], rows[1]["guard_ns"])

    def test_a_different_time_on_same_track_is_not_a_geometry_mismatch(self):
        a = self.lap()
        b = self.lap(variant="remote_cost", duration_ms=14750)
        self.assertEqual(b["time_ms"] - a["time_ms"], -250)
        self.assertEqual(lap_match(a, b), [])
        self.assertEqual(b["indices"], [0, 1])
        self.assertLess(
            max(
                abs(x - y)
                for u, v in zip(a["controls"], b["controls"], strict=True)
                for x, y in zip(u, v, strict=True)
            ),
            1.0,
        )

    def test_counter_jump_lost_timer_and_bad_last_lap(self):
        cases = (
            (312, "H", 3, "lap_counter", 0),
            (304, "f", 12, "lap_clock", 0),
            (304, "f", 0, "lap_clock", 8000),
            (304, "f", 1, "lap_clock", 15000),
            (300, "f", 0, "lap_clock", 15000),
            (300, "f", 13, "lap_clock", 15000),
        )
        for offset, fmt, value, reason, when in cases:
            with self.subTest(offset=offset, when=when):

                def change(t, p, offset=offset, fmt=fmt, value=value, when=when):
                    if t >= when:
                        struct.pack_into("<" + fmt, p, offset, value + (offset == 312 and t >= 15000))

                self.assertIn(reason, self.lap(change)["reasons"])

    def test_motion_loss_and_interference_affect_straights_too(self):
        cases = (
            (244, "f", 500.0, "lap_motion"),
            (256, "f", 0, "lap_motion"),
            (318, "B", 255, "lap_disturbed"),
            (124, "i", 1, "lap_disturbed"),
        )
        for offset, fmt, value, reason in cases:
            with self.subTest(offset=offset):

                def change(t, p, offset=offset, fmt=fmt, value=value):
                    if t == 13000:
                        struct.pack_into("<" + fmt, p, offset, value)

                self.assertIn(reason, self.lap(change)["reasons"])
        self.assertIn("lap_gap", self.lap(lambda t, p: not 13000 <= t < 13100)["reasons"])
        self.assertIn("lap_gap", self.lap(lambda t, p: not 0 <= t < 100)["reasons"])

    def test_stopped_or_reversing_but_shift_code_is_inconclusive(self):
        def change(t, p):
            if t == 13000:
                struct.pack_into("<f", p, 40, speed)
                struct.pack_into("<f", p, 256, abs(speed))
                p[319] = gear

        speed, gear = 0, 2
        self.assertIn("lap_motion", self.lap(change)["reasons"])
        speed, gear = -38.8, 0
        self.assertIn("lap_motion", self.lap(change)["reasons"])
        speed, gear = 38.8, 11
        self.assertFalse(self.lap(change)["reasons"])

    def test_between_ticks_crossing_and_clock_drift(self):
        off_grid = self.capture(("a" * 32, closed_packet(t)) for t in range(14811, 30200, 25))
        self.assertEqual(off_grid[0]["start_ms"], 25011)
        self.assertFalse(lap_match(off_grid[0], self.lap()))

        def drift(t, p):
            if t > 5000:
                race_time = struct.unpack_from("<f", p, 308)[0]
                struct.pack_into("<f", p, 308, race_time - 0.3)

        self.assertIn("lap_clock", self.lap(drift)["reasons"])

    def test_long_lap_beyond_clip_limit_after_path_decimation(self):
        def packets():
            # Scale space and time equally to retain the fixture's speed.
            for t in range(-9, 15010):
                p = bytearray(closed_packet(t + 30000, start_ms=30000))
                for offset in (244, 252, 296, 300, 304, 308):
                    value = struct.unpack_from("<f", p, offset)[0]
                    struct.pack_into("<f", p, offset, 10 * value)
                struct.pack_into("<I", p, 4, (40000 + t) * 10)
                yield "a" * 32, bytes(p)

        (lap,) = self.capture(packets())
        self.assertEqual(lap["time_ms"], 150000)
        self.assertEqual(lap["indices"], [0, 1])
        self.assertEqual(lap["reasons"], [])
        self.assertAlmostEqual(lap["length_m"], _stations()[-1] * 10, delta=0.1)
        self.assertEqual(len(lap["path"]), 257)
        self.assertEqual(len(lap["controls"]), 100)
        self.assertTrue(any(c[2] > 20 for c in lap["controls"]))
        self.assertTrue(any(c[2] < -20 for c in lap["controls"]))

    def test_route_direction_line_and_distinct_mid_lap_detour(self):
        a = self.lap()
        self.assertIn("lap_route", lap_match(a, self.lap(reverse=True)))
        self.assertIn("lap_route", lap_match(a, self.lap(offset=6)))

        def detour(t, p):
            if 5500 <= t < 9000:
                x = struct.unpack_from("<f", p, 244)[0]
                struct.pack_into("<f", p, 244, x + 16 * math.sin(math.pi * (t - 5500) / 3500))

        b = self.lap(detour)
        self.assertEqual(a["path"][0], b["path"][0])
        self.assertIn("lap_route", lap_match(a, b))

    def test_missing_xyz_and_open_path_cannot_be_timed(self):
        def frozen(t, p):
            struct.pack_into("<3f", p, 244, 0, 0, 0)

        def unclosed(t, p):
            struct.pack_into("<f", p, 248, 9 + t / 1000)

        self.assertIn("lap_motion", self.lap(frozen)["reasons"])
        self.assertIn("lap_motion", self.lap(unclosed)["reasons"])

    def test_bend_straddling_finish_disqualifies_both_adjacent_laps(self):
        def packets():
            for t in range(14800, 45200, 25):
                p = bytearray(closed_packet(t))
                if abs(t - 30000) < 500:
                    struct.pack_into("<f", p, 20, 6.0)
                yield "a" * 32, bytes(p)

        first, second = self.capture(packets())
        for lap in (first, second):
            self.assertIn("lap_route", lap["reasons"])
        self.assertEqual(first["indices"], [0, 1])
        self.assertEqual(second["indices"], [3, 4])

    def test_a_long_lift_on_a_straight_changes_distance_controls(self):
        def lift(t, p):
            if 12500 <= t <= 13500:
                p[315] = 0

        a, b = self.lap(), self.lap(lift)
        self.assertEqual(lap_match(a, b), [])
        deltas = [x[1] - y[1] for x, y in zip(a["controls"], b["controls"], strict=True)]
        self.assertGreater(sum(d > 50 for d in deltas), 5)
