"""Independent protocol offsets and conservative treatment of non-driving gear codes."""

import struct
import unittest
from dataclasses import replace

from src.telemetry.packet import parse_packet
from src.tuning.corners import compare_runs, find_corners
from src.tuning.review import sample_window
from tests.test_review import run
from tests.test_telemetry import packet


class GearTest(unittest.TestCase):
    def test_ordinal_and_gear_are_separate_from_neighbors(self):
        raw = packet()
        struct.pack_into("<i", raw, 212, 4086)
        for code, state in [
            (0, "reverse"),
            (4, "forward"),
            (11, "possible_shift"),
            (10, "forward"),
            (255, "unknown"),
        ]:
            raw[319] = code
            f = parse_packet(raw)
            self.assertEqual(f.car_name, "2025 Porsche Macan GTS")
            self.assertEqual((f.hand_brake, f.gear, f.steer), (5, code, -71))
            inputs = f.to_dict()["input"]
            self.assertEqual((inputs["gear"], inputs["gear_state"]), (code, state))
        struct.pack_into("<i", raw, 212, 999999)
        self.assertIn("#999999", parse_packet(raw).car_name)

    def test_shift_code_at_slip_onset_does_not_establish_a_gear(self):
        frames = [replace(f, gear=11) for f in sample_window("a").frames]
        c = find_corners(frames)[0]
        self.assertTrue(c["complete"])
        self.assertEqual(c["event"]["gear"], 11)
        self.assertEqual(c["dynamics"]["motion"]["state"], "unavailable")
        self.assertEqual(c["dynamics"]["cause"], "shift")
        a, b = run("a"), run("a2")
        for item in [a, b]:
            item["corner"]["event"]["gear"] = 11
        d = compare_runs(a, b, "repeat")["attribution"]
        self.assertFalse(d["matched"])
        self.assertIn("event_gear", d["flags"])
        self.assertIsNone(d["adjustment"])

    def test_isolated_code_outside_event_is_no_evidence_of_changed_ratios(self):
        a, b = run("a"), run("a2")
        b["corner"]["profile"]["gear"][0] = 11
        self.assertEqual(compare_runs(a, b)["attribution"]["changes"], [])
        b["corner"]["profile"]["gear"][1] = 11
        d = compare_runs(a, b)["attribution"]
        self.assertFalse(d["matched"])
        self.assertTrue(d["changes"][0]["unstable"])
        self.assertIsNone(d["changes"][0]["delta"])
