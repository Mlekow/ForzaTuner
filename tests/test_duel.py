"""Small prospective trials on synthetic timed packet streams, no game outcomes."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from src.telemetry.recording import Recorder
from src.tuning.duel import measure
from src.tuning.factorial import prepare
from src.tuning.laps import scan_laps
from src.tuning.replay import open_replay
from src.tuning.track_measure import _compatible, extract_laps, passage
from tests.test_laps import closed_packet


class Duel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = cls.enterClassContext(tempfile.TemporaryDirectory())
        rec = Recorder(Path(tmp), queue_size=14000)
        cls.addClassCleanup(rec.stop)
        rid = rec.start()["id"]
        for t in range(14900, 195100, 25):
            rec.receive(closed_packet(t))
            rec.mark_run("a" * 32)
        assert not rec.stop()["dropped"]
        base = open_replay(rec, rid)
        laps = scan_laps(base)
        template = laps[0]
        refs = [passage(base, i, {})["run"] for i in template["indices"]]
        cls.baseline = extract_laps(base, laps, {}, template, refs)

        def capture(order, variants):
            first = {"arm": 0, "ns": 0, "value": [30, 24]}
            rid = rec.start(validation={"markers": [first]})["id"]
            for i, arm in enumerate(order):
                if i:
                    rec.mark_stage(rid, i, arm, [[30, 24], [29, 24], [29, 25]][arm])
                start = (20 + 2 * i) * 15000
                duration = (15000, 14750, 14500)[arm]
                for t in range(start - 100, start + duration + 100, 25):
                    rec.receive(closed_packet(t, variants[arm], start_ms=start, duration_ms=duration))
                    rec.mark_run(f"{start:032x}")
            data = rec.stop()
            assert not data["dropped"]
            replay = open_replay(rec, rid)
            return (
                extract_laps(replay, scan_laps(replay), {}, template, refs),
                data["validation"]["markers"],
                order,
            )

        cls.full = capture([0, 1, 2, 0], ["a", "a", "b"])
        cls.clean = capture([0, 2, 0], ["a", "a", "b"])
        cls.short = capture([0, 2, 0], ["a", "a", "remote_cost"])
        cls.reverse = capture([0, 2, 1, 0], ["a", "a", "b"])
        cls.relative = capture([0, 1, 2, 0], ["a", "b", "a"])
        cls.adverse = capture([0, 1, 2, 0], ["a", "remote_cost", "b"])

    def setUp(self):
        self.aa = deepcopy(self.baseline)
        self.entries, self.marks, self.order = deepcopy(self.full)

    def review(self):
        return measure(self.aa, self.entries, self.marks, self.order)

    def reject(self, code):
        result = self.review()
        self.assertFalse(result["eligible"])
        self.assertIn(code, result["reasons"])
        for key in ("delta_ms", "incumbent_ms", "margin_ms"):
            self.assertIsNone(result[key])
        for key in ("corners", "incumbent_corners", "costs", "risks", "benefits"):
            self.assertFalse(result[key])
        return result

    def test_clean_short_and_long_rounds_use_the_same_physical_gates(self):
        for data in (self.clean, self.full, self.reverse):
            entries = data[0]
            for lap in entries:
                self.assertTrue(_compatible(self.aa[0], lap))
                self.assertEqual(
                    [v["gate_ms"] for v in lap["visits"]],
                    [v["gate_ms"] for v in self.aa[0]["visits"]],
                )
            r = measure(self.aa, *data)
            self.assertTrue(r["eligible"], r["reasons"])
            self.assertEqual(r["pairs"], 6)
            self.assertEqual((r["costs"], r["incumbent_costs"]), ([], []))
            self.assertEqual(r["delta_ms"], -500)

    def test_either_order_compares_only_the_assigned_arms(self):
        for data, times in (
            (self.full, [15000, 14750, 14500, 15000]),
            (self.reverse, [15000, 14500, 14750, 15000]),
        ):
            result = measure(self.aa, *data)
            self.assertTrue(result["eligible"], result["reasons"])
            self.assertEqual({k: result[k] for k in prepare(self.aa)}, prepare(self.aa))
            self.assertEqual(result["times_ms"], times)
            self.assertEqual(result["delta_ms"], -500)
            self.assertEqual(result["incumbent_ms"], -250)
            self.assertEqual(result["margin_ms"], -250)
            self.assertEqual(result["benefits"], [1])
            self.assertEqual(result["risks"], [])
            self.assertEqual(len(result["corners"]), 2)
            self.assertTrue(all(c["n"] == 1 for c in result["corners"]))
            self.assertNotIn("interactions", result)
        self.assertEqual(self.aa, self.baseline)
        self.assertEqual((self.entries, self.marks, self.order), self.full)

    def test_short_screen_measures_off_target_costs_against_original(self):
        result = measure(self.aa, *self.short)
        self.assertTrue(result["eligible"], result["reasons"])
        self.assertEqual(result["incumbent_ms"], 0)
        self.assertEqual(result["incumbent_corners"], [])
        self.assertEqual(result["margin_ms"], result["delta_ms"])
        self.assertEqual(result["costs"], [2])
        self.assertEqual(result["risks"], ["other"])
        self.assertEqual(result["relative_risks"], [])

    def test_faster_but_loses_incumbent_corner_gain(self):
        result = measure(self.aa, *self.relative)
        self.assertTrue(result["eligible"], result["reasons"])
        self.assertEqual(result["margin_ms"], -250)
        self.assertFalse(result["corners"][0]["risks"])
        self.assertGreater(result["corners"][0]["relative_metrics"]["front_pp"], 5)
        self.assertEqual(result["relative_costs"], [1])
        self.assertEqual(result["costs"], [1])
        self.assertEqual(result["relative_risks"], ["worse"])
        self.assertEqual(result["risks"], ["worse"])

    def test_incumbent_costs_separate_from_challenger(self):
        result = measure(self.aa, *self.adverse)
        self.assertTrue(result["eligible"], result["reasons"])
        self.assertEqual(result["incumbent_costs"], [2])
        self.assertEqual(result["incumbent_risks"], ["other"])
        self.assertEqual(result["costs"], [])

    def test_deltas_use_both_originals_and_keep_unrounded_times(self):
        self.entries[0]["row"]["time_ms"] += 33.01
        self.entries[-1]["row"]["time_ms"] -= 15
        r = self.review()
        self.assertEqual(r["delta_ms"], -509.005)
        self.assertEqual(r["incumbent_ms"], -259.005)
        self.assertEqual(r["margin_ms"], -250)

    def test_requires_fixed_arms_and_markers(self):
        for order in ([0, 1, 0], [0, 2, 2, 0], [0, True, 2, 0], [0, 1, 2], []):
            self.order = order
            self.reject("lap_order")
        self.order = self.full[-1]
        self.marks[2]["arm"] = 1
        self.reject("lap_order")
        self.marks[2]["arm"] = 2
        self.marks[1]["ns"] = 0
        self.reject("marker")

    def test_missing_stage_and_extra_data_cannot_shift_following_slots(self):
        del self.entries[1]
        self.assertEqual(self.reject("counts")["times_ms"], [15000, None, 14500, 15000])
        self.entries.insert(1, deepcopy(self.entries[1]))
        self.assertEqual(self.reject("counts")["times_ms"], [15000, None, None, 15000])

    def test_missing_final_registration_or_interrupted_recording_cannot_pass(self):
        self.marks.pop()
        self.entries.pop()
        self.assertEqual(self.reject("counts")["times_ms"], [15000, 14750, 14500, None])
        self.marks.clear()
        self.reject("counts")

    def test_missing_corner_or_unusable_clock_invalidates_trial(self):
        self.entries[1]["visits"].pop()
        self.reject("lap_route")
        self.entries[1]["lap"]["start_ns"] = -1
        self.reject("marker")

    def test_marker_must_bracket_whole_context(self):
        self.marks[1]["ns"] = self.entries[1]["lap"]["guard_ns"] + 1
        self.assertEqual(self.reject("marker")["times_ms"], [15000, None, 14500, 15000])
        self.marks[1]["ns"] -= 1
        self.entries[0]["visits"][-1]["end_ns"] = self.marks[1]["ns"]
        self.reject("marker")

    def test_baseline_must_pass_and_excluded_slots_stay_excluded(self):
        self.aa[0]["row"]["reasons"].append("lap_gap")
        r = self.review()
        self.assertTrue(r["eligible"], r["reasons"])
        self.assertEqual(r["pairs"], 5)
        self.assertEqual(r["rejected_pairs"], [{"no": 1, "reasons": ["lap_gap"]}])
        self.aa.pop()
        self.reject("lap_aa")

    def test_duplicate_lap_and_corner_or_unordered_lap(self):
        self.entries[1]["row"]["identity"] = self.aa[2]["row"]["identity"]
        self.reject("lap_reuse")
        self.entries[1]["row"]["identity"] = self.full[0][1]["row"]["identity"]
        self.entries[1]["stamps"][1] = self.entries[2]["stamps"][1]
        self.reject("lap_reuse")
        self.entries.reverse()
        self.reject("lap_order")

    def test_one_bad_input_or_annotation_invalidates_whole_duel(self):
        self.entries[2]["visits"][1]["label"] = {"kind": "uncertain", "disturbed": True}
        self.reject("controls")
        self.entries[2]["visits"][1]["label"] = None
        self.entries[1]["lap"]["controls"][0][1] -= 40
        self.reject("controls")

    def test_drift_or_shifted_baseline_voids_the_whole_duel(self):
        self.entries[-1]["row"]["time_ms"] += 101
        self.reject("lap_drift")
        self.entries[0]["row"]["time_ms"] += 101
        self.reject("lap_context")
        self.entries[0]["row"]["time_ms"] -= 101
        self.entries[-1]["row"]["time_ms"] -= 101
        self.entries[-1]["visits"][1]["gate_ms"] += 45
        self.reject("controls")
