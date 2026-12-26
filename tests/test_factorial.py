"""Closed-course synthetic bytes and isolated arithmetic checks. No setup physics."""

import tempfile
import unittest
from copy import deepcopy
from itertools import pairwise
from pathlib import Path

from src.telemetry.recording import Recorder
from src.tuning.factorial import measure, prepare, schedule
from src.tuning.laps import scan_laps
from src.tuning.replay import open_replay
from src.tuning.track_measure import extract_laps, passage
from tests.test_laps import closed_packet


class Design(unittest.TestCase):
    def test_closed_permutations_and_fresh_controls(self):
        for k in (2, 3):
            n = 2**k
            stages = schedule(k)
            self.assertEqual(len(stages), 3 * (n + 1))
            blocks = [stages[i : i + n + 1] for i in range(0, len(stages), n + 1)]
            for block in blocks:
                self.assertEqual(block[0], 0)
                self.assertEqual(block[-1], 0)
                self.assertEqual(sorted(block[1:-1]), list(range(1, n)))
                self.assertTrue(all((a ^ b).bit_count() == 1 for a, b in pairwise(block)))
            self.assertEqual(len({b[1] for b in blocks}), k)
            self.assertEqual(len({b[-2] for b in blocks}), k)
            if k == 3:
                self.assertEqual({b.index(7) for b in blocks}, {3, 5})
        self.assertEqual(schedule(2)[:10], [0, 1, 3, 2, 0, 0, 2, 3, 1, 0])

    def test_invalid_design(self):
        for k, groups in ((1, 3), (4, 3), (2, 1), (2.0, 3), (2, True)):
            with self.assertRaises(ValueError):
                schedule(k, groups)


class Factorial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = cls.enterClassContext(tempfile.TemporaryDirectory())
        rec = Recorder(Path(tmp), queue_size=25000)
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
        cls.trials = {}
        for k in (2, 3):
            first = {"arm": 0, "ns": 0, "value": [30] * k}
            rid = rec.start(validation={"markers": [first]})["id"]
            for i, mask in enumerate(schedule(k)):
                if i:
                    rec.mark_stage(rid, i, mask, [29 if mask & (1 << j) else 30 for j in range(k)])
                start = (20 + 2 * i) * 15000
                variant = "remote_cost" if mask == 3 and k == 2 else "a"
                duration = (15000, 14925, 14950, 14450)[mask] if k == 2 else 15000
                for t in range(start - 100, start + duration + 100, 25):
                    rec.receive(closed_packet(t, variant, start_ms=start, duration_ms=duration))
                    rec.mark_run(f"{start:032x}")
            data = rec.stop()
            assert not data["dropped"]
            replay = open_replay(rec, rid)
            cls.trials[k] = (
                extract_laps(replay, scan_laps(replay), {}, template, refs),
                data["validation"]["markers"],
            )

    def setUp(self):
        self.aa = deepcopy(self.baseline)
        self.entries, self.marks = deepcopy(self.trials[2])

    def review(self, k=2):
        return measure(self.aa, self.entries, self.marks, k)

    def reject(self, code):
        report = self.review()
        self.assertFalse(report["eligible"])
        self.assertIn(code, report["reasons"])
        self.assertEqual(report["n"], 0)
        self.assertIsNone(report["delta_ms"])
        self.assertFalse(report["arms"])
        self.assertFalse(report["interactions"])

    def test_two_factor_raw_blocks_measure_interactions_and_off_target_harm(self):
        r = self.review()
        self.assertTrue(r["eligible"], r["reasons"])
        self.assertEqual((r["pairs"], r["n"], r["noise_ms"], r["required_ms"]), (6, 3, 100, 200))
        self.assertEqual(r["center_ms"], 15000)
        self.assertEqual((r["wins"], r["better"], r["losses"], r["worse"]), (3, 3, 0, 0))
        self.assertEqual((r["benefits"], r["costs"]), ([1], [2]))
        self.assertEqual(r["risks"], ["other"])
        self.assertEqual([a["delta_ms"]["median"] for a in r["arms"]], [-75, -50, -550])
        self.assertEqual([a["costs"] for a in r["arms"]], [[], [], [2]])
        self.assertEqual(r["vs_best_ms"]["median"], -475)
        self.assertEqual([g["best_mask"] for g in r["groups"]], [1, 1, 1])
        self.assertEqual([g["interaction_ms"] for g in r["groups"]], [-425] * 3)
        (inter,) = r["interactions"]
        self.assertEqual((inter["mask"], inter["required_ms"], inter["status"]), (3, 400, "synergy"))
        self.assertEqual(inter["corners"][0]["metrics"]["front_pp"]["status"], "synergy")
        self.assertEqual(inter["corners"][1]["metrics"]["front_pp"]["status"], "antagonism")
        self.assertEqual(inter["corners"][1]["metrics"]["gate_ms"]["status"], "unclear")
        self.assertEqual(self.aa, self.baseline)
        self.assertEqual((self.entries, self.marks), self.trials[2])

    def test_three_factor_effect_is_not_sum_or_pairwise_interaction(self):
        self.entries, self.marks = deepcopy(self.trials[3])
        # Synthetic direct responses, pair XY adds a 450 ms gain. A third
        # order interaction cancels 900 ms on top of the lower order effects.
        table = [0, -300, -200, -950, -50, -350, -250, -100]
        for e, m in zip(self.entries, self.marks, strict=True):
            e["row"]["time_ms"] += table[m["arm"]]
        r = self.review(3)
        self.assertTrue(r["eligible"], r["reasons"])
        self.assertEqual(r["delta_ms"]["median"], -100)
        self.assertEqual([a["mask"] for a in r["arms"]], list(range(1, 8)))
        self.assertEqual([g["best_mask"] for g in r["groups"]], [3] * 3)
        self.assertEqual((r["wins"], r["worse"]), (0, 3))
        self.assertEqual(r["vs_best_ms"]["median"], 850)
        self.assertEqual([i["mask"] for i in r["interactions"]], [3, 5, 6, 7])
        self.assertEqual([i["delta_ms"]["median"] for i in r["interactions"]], [-450, 0, 0, 900])
        self.assertEqual(
            [i["status"] for i in r["interactions"]], ["synergy", "unclear", "unclear", "antagonism"]
        )

    def test_weak_or_conflicting_contrasts_remain_unknown(self):
        self.entries[2]["row"]["time_ms"] += 26
        r = self.review()
        self.assertEqual(r["interactions"][0]["delta_ms"]["median"], -425)
        self.assertEqual(r["interactions"][0]["status"], "unclear")
        self.entries[2]["row"]["time_ms"] += 900
        r = self.review()
        self.assertEqual(r["interactions"][0]["status"], "unclear")
        self.assertEqual(r["n"], 3)
        self.assertEqual(r["losses"], 1)

    def test_must_beat_both_controls_and_actual_best_subset(self):
        for i in (0, 5, 10):
            self.entries[i]["row"]["time_ms"] = 14950
            self.entries[i + 4]["row"]["time_ms"] = 15050
            self.entries[i + 2]["row"]["time_ms"] = 14775
        r = self.review()
        self.assertTrue(r["eligible"])
        self.assertEqual(r["delta_ms"]["median"], -225)
        self.assertEqual(r["wins"], 0)
        self.assertEqual(r["better"], 0)
        self.assertEqual(r["vs_best_ms"]["median"], -150)

    def test_a_larger_baseline_noise_vetoes_an_apparent_interaction(self):
        self.aa[1]["row"]["time_ms"] += 150
        r = self.review()
        self.assertEqual(r["noise_ms"], 150)
        (inter,) = r["interactions"]
        self.assertEqual((inter["required_ms"], inter["status"]), (600, "unclear"))

    def test_pairs_preserve_bad_slots_and_require_12_laps(self):
        self.assertFalse(prepare(self.aa[:-1])["ready"])
        self.aa[0]["row"]["reasons"].append("lap_gap")
        r = prepare(self.aa)
        self.assertEqual((r["ready"], r["pairs"]), (True, 5))
        self.assertEqual(r["rejected_pairs"], [{"no": 1, "reasons": ["lap_gap"]}])
        self.aa[2]["row"]["start_temp_c"] = None
        self.reject("lap_aa")

    def test_missing_extra_or_mislabelled_lap_cannot_be_rescued(self):
        last = self.entries.pop()
        self.reject("counts")
        self.entries.extend([last, last])
        self.reject("counts")
        self.entries.pop()
        self.marks[2]["arm"] = 2
        self.reject("lap_order")

    def test_missing_and_double_stage_cannot_cancel_or_shift_later_slots(self):
        self.entries.pop(1)
        self.entries.insert(2, deepcopy(self.entries[1]))
        r = self.review()
        self.assertFalse(r["eligible"])
        self.assertIn("counts", r["reasons"])
        self.assertEqual(r["groups"][0]["times_ms"], [15000, None, None, 14950, 15000])
        self.assertEqual(r["groups"][1]["times_ms"], [15000, 14950, 14450, 14925, 15000])

    def test_local_drift_at_one_corner_invalidates_all_effects(self):
        self.entries[-1]["visits"][1]["gate_ms"] += 45
        self.reject("controls")
        self.assertEqual([g["reasons"] for g in self.review()["groups"]], [[], [], ["controls"]])

    def test_control_must_return_to_original_context(self):
        self.entries[-1]["row"]["time_ms"] += 101
        self.reject("lap_drift")
        self.entries[-5]["row"]["time_ms"] += 101
        self.reject("lap_context")

    def test_marker_must_bracket_the_lap_and_its_whole_corner_context(self):
        first, second = self.entries[:2]
        self.marks[1]["ns"] = second["lap"]["guard_ns"] + 1
        self.reject("marker")
        self.marks[1]["ns"] = second["lap"]["guard_ns"]
        first["visits"][-1]["end_ns"] = self.marks[1]["ns"]
        self.reject("marker")
        self.marks[1]["ns"] = 0
        self.reject("marker")

    def test_no_shared_lap_or_corner_identity_even_if_different_file(self):
        self.entries[5]["row"]["identity"] = self.aa[0]["row"]["identity"]
        self.reject("lap_reuse")
        self.entries[5]["row"]["identity"] = self.trials[2][0][5]["row"]["identity"]
        self.entries[5]["stamps"][1] = self.entries[4]["stamps"][1]
        self.reject("lap_reuse")
        self.aa[-1] = self.aa[0]
        self.assertFalse(prepare(self.aa)["ready"])

    def test_one_disturbed_stage_rejects_whole_file(self):
        self.entries[7]["row"]["reasons"].append("lap_motion")
        self.reject("lap_motion")
        self.assertEqual(self.review()["groups"][1]["reasons"], ["lap_motion"])

    def test_missing_temperature_or_unmatched_throttle_on_straight(self):
        self.entries[1]["row"]["start_temp_c"] = None
        self.reject("lap_data")
        self.entries[1]["row"]["start_temp_c"] = self.entries[0]["row"]["start_temp_c"]
        self.entries[2]["lap"]["controls"][0][1] -= 40
        self.reject("controls")
