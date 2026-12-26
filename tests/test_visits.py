"""Physical passage enumeration on artificial FH6 bytes. No calibration or effect claims."""

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.telemetry.packet import parse_packet
from src.telemetry.recording import Recorder
from src.tuning.corners import find_corners
from src.tuning.replay import open_replay
from src.tuning.visits import discover_visits
from tests.test_replay import lap_packet


def moved(packet, field, amount):
    struct.pack_into("<f", packet, field, struct.unpack_from("<f", packet, field)[0] + amount)


class Visits(unittest.TestCase):
    def record(self, laps=2, *, start=0, end=None, modify=None, marked=True, duplicate=False):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        r = Recorder(Path(folder), queue_size=15000)
        key = r.start()["id"]
        try:
            for i in range(start, end or 15000 * laps, 25):
                p = bytearray(lap_packet(i))
                name = modify(p, *divmod(i, 15000)) if modify else None
                if name == "drop":
                    continue
                for _ in range(2 if duplicate else 1):
                    r.receive(bytes(p))
                    if marked:
                        r.mark_run(name or "a" * 32)
        finally:
            self.assertEqual(r.stop()["dropped"], 0)
        return open_replay(r, key)

    def test_whole_recording_rehydrates_unthinned_canonical_turns(self):
        replay = self.record(12, duplicate=True)
        with patch.object(replay, "clip", side_effect=AssertionError("must not build a trace")):
            visits = discover_visits(replay, 14)
        self.assertEqual([v["index"] for v in visits], list(range(0, 24, 2)))
        for i, row in enumerate(visits):
            self.assertEqual(row["segment"], 0)
            self.assertEqual(row["offset_ms"], 2400 + 15000 * i)
            self.assertEqual(row["max_gap_ms"], 25)
            self.assertEqual(row["max_m"], 0)
            self.assertEqual(row["reasons"], [])
            self.assertAlmostEqual(row["gate_ms"], 3200, delta=1)
            self.assertEqual(row["run"]["run_id"], "a" * 32)
        canonical = find_corners([parse_packet(lap_packet(i)) for i in range(15000 * 7, 15000 * 8, 25)])
        self.assertEqual(visits[7]["run"]["corner"], canonical[0])

    def test_early_recording_boundary_last_partial_and_missing_approach(self):
        replay = self.record(start=3500, end=34500)
        rows = discover_visits(replay, 2)
        self.assertEqual([v["index"] for v in rows], [0, 2, 4])
        self.assertIn("partial", rows[0]["reasons"])
        self.assertIn("partial", rows[-1]["reasons"])
        self.assertFalse(rows[1]["reasons"])
        replay = self.record(start=2250)
        first, second = discover_visits(replay, 2)
        self.assertIn("approach", first["reasons"])
        self.assertFalse(second["reasons"])

    def test_gate_time_is_independent_of_lateral_detector_boundary_motion(self):
        def change(p, lap, t):
            if lap and (2400 <= t < 2500 or 5550 <= t <= 5600):
                struct.pack_into("<f", p, 20, 0)

        first, second = discover_visits(self.record(modify=change), 0)
        self.assertEqual(second["reasons"], [])
        self.assertEqual(first["gate_ms"], second["gate_ms"])
        self.assertEqual(first["run"]["corner"]["duration_ms"], 3200)
        self.assertEqual(second["run"]["corner"]["duration_ms"], 3025)

    def test_very_short_edge_stubs_need_both_a_gate_and_a_clipped_detection(self):
        replay = self.record(start=4900, end=33050)
        rows = discover_visits(replay, 2)
        self.assertEqual([v["index"] for v in rows], [0, 2, 4])
        self.assertIn("partial", rows[0]["reasons"])
        self.assertIn("partial", rows[2]["reasons"])

    def test_brief_dip_near_exit_does_not_promote_the_longer_piece(self):
        def change(p, lap, t):
            if lap and 5475 <= t < 5600:
                struct.pack_into("<f", p, 20, 0)

        rows = discover_visits(self.record(modify=change), 0)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["fragments"], [2])
        self.assertIn("split", rows[1]["reasons"])

    def test_repeated_threshold_dip_does_not_qualify_either_half_as_its_own_template(self):
        def change(p, lap, t):
            if 4730 <= t < 4870:
                struct.pack_into("<f", p, 20, 0)

        replay = self.record(3, modify=change)
        for i in (0, 1):
            rows = discover_visits(replay, i)
            self.assertEqual([r["fragments"] for r in rows], [[0, 1], [3, 4], [6, 7]])
            self.assertTrue(all("split" in r["reasons"] and r["run"] is None for r in rows))

    def test_early_departure_or_teleport_cannot_shift_subsequent_pairs(self):
        def change(p, lap, t):
            if lap == 2 and t >= 3250:
                moved(p, 244, min((t - 3250) * 0.022, 15))
            if lap == 5 and t >= 3450 or lap == 8 and t >= 2825:
                moved(p, 244, 30)

        rows = discover_visits(self.record(13, modify=change), 0)
        self.assertEqual([r["index"] for r in rows], list(range(0, 26, 2)))
        for i in (2, 5, 8):
            self.assertIn("partial", rows[i]["reasons"])
            self.assertIn("line", rows[i]["reasons"])
        for i in (5, 8):
            self.assertIn("path", rows[i]["reasons"])

    def test_one_frame_car_glitch_between_gates_is_one_rejected_passage(self):
        def change(p, lap, t):
            if lap == 2 and t == 3850:
                struct.pack_into("<i", p, 220, 899)
                return "b" * 32
            if lap > 2 or lap == 2 and t > 3850:
                return "c" * 32

        rows = discover_visits(self.record(13, modify=change), 0)
        self.assertEqual(len(rows), 13)
        self.assertEqual(rows[2]["reasons"], ["car", "split", "partial"])
        self.assertEqual(rows[2]["fragments"], [4, 5])
        self.assertIsNone(rows[2]["run"])

    def test_split_missing_and_gap_do_not_become_separate_runs(self):
        def change(p, lap, t):
            if (lap == 1 and t == 3725) or (lap == 2 and t < 6000):
                struct.pack_into("<f", p, 20, 0)
            if lap == 3 and 3600 < t < 3900 or lap == 4 and 2100 < t < 2200:
                return "drop"

        rows = discover_visits(self.record(5, modify=change), 0)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1]["fragments"], [2, 3])
        self.assertIsNone(rows[1]["run"])
        self.assertIn("split", rows[1]["reasons"])
        self.assertEqual(rows[2]["reasons"], ["missed"])
        self.assertIsNone(rows[2]["index"])
        self.assertIsNone(rows[2]["run"])
        self.assertIn("split", rows[3]["reasons"])
        self.assertIn("gap", rows[3]["reasons"])
        self.assertEqual(rows[3]["max_gap_ms"], 300)
        self.assertIsNone(rows[3]["gate_ms"])
        self.assertIn("gap", rows[4]["reasons"])
        self.assertEqual(rows[4]["max_gap_ms"], 100)

    def test_route_filter_uses_3d_forward_order_with_a_wider_search_radius(self):
        def change(p, lap, t):
            if lap == 1:
                moved(p, 244, 7)
            elif lap == 2:
                moved(p, 248, 8)
            elif lap == 3:
                p[244:256] = lap_packet(15000 - t)[244:256]
            elif lap == 4:
                moved(p, 244, 40)
            elif lap == 5 and t == 4025:
                moved(p, 244, 10)

        rows = discover_visits(self.record(7, modify=change), 12)
        self.assertEqual([v["index"] for v in rows], [0, 2, 10, 12])
        self.assertIn("line", rows[1]["reasons"])
        self.assertEqual(rows[1]["max_m"], 7)
        self.assertIn("path", rows[2]["reasons"])
        self.assertIsNone(rows[2]["gate_ms"])

    def test_pause_fragments_join_only_for_counting_and_retain_original_ids(self):
        def change(p, lap, t):
            if lap == 2 or lap == 1 and t >= 4050:
                return "b" * 32

        replay = self.record(3, modify=change)
        rows = discover_visits(replay, 0)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]["fragments"], [2, 3])
        self.assertIn("partial", rows[1]["reasons"])
        self.assertIn("split", rows[1]["reasons"])
        self.assertIsNone(rows[1]["gate_ms"])
        self.assertIsNone(rows[1]["run"])
        self.assertEqual(rows[2]["segment"], 1)
        self.assertEqual(rows[2]["run"]["run_id"], "b" * 32)

    def test_car_change_disturbed_ingress_and_recovered_recording(self):
        def change(p, lap, t):
            if lap == 1 and t == 2100 or lap == 2 and t == 4200:
                p[318] = 255
            elif lap == 3:
                struct.pack_into("<i", p, 220, 899)
                return "b" * 32

        replay = self.record(4, modify=change)
        rows = discover_visits(replay, 0)
        self.assertEqual([v["reasons"] for v in rows], [[], ["disturbed"], ["disturbed"], ["car"]])
        self.assertEqual(rows[1]["signals_ms"], {"handbrake": -300})
        self.assertEqual(rows[2]["signals_ms"], {"handbrake": 1800})
        self.assertEqual(rows[1]["gates"], [0, 1, 2, 3, 4])
        for i in (-1, 99, False, 4):
            with self.assertRaises(ValueError):
                discover_visits(replay, i)
        recovered = self.record(marked=False)
        self.assertTrue(all("recovered" in r["reasons"] for r in discover_visits(recovered, 0)))
