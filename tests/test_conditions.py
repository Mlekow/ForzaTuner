"""Decision details must explain the same gates as the compact A/B verdict."""

import unittest

from src.tuning.corners import compare_experiment, compare_runs
from tests.test_review import run


class ConditionTest(unittest.TestCase):
    def test_approach_is_separate_from_whole_corner_and_threshold_is_inclusive(self):
        a, b = run("a"), run("b")
        a["corner"]["profile"]["approach"]["brake"] = 43.2
        for value, expected in [(58.1, False), (58.2, True), (58.4, True), (28.2, True)]:
            with self.subTest(value=value):
                b["corner"]["profile"]["approach"]["brake"] = value
                outcome = compare_runs(a, b, "setup")
                self.assertTrue(outcome["comparable"])
                decision = outcome["attribution"]
                metric = decision["checks"]["approach_brake"]
                self.assertEqual(metric["a"], 43.2)
                self.assertEqual(metric["b"], value)
                self.assertEqual(metric["delta"], round(value - 43.2, 1))
                self.assertEqual((metric["unit"], metric["delta_unit"]), ("%", "pp"))
                self.assertEqual((metric["operator"], metric["limit"]), (">=", 15))
                self.assertEqual(metric["triggered"], expected)
                self.assertEqual(decision["matched"], not expected)
                self.assertEqual(decision["flags"], ["approach"] if expected else [])
                self.assertFalse(decision["checks"]["brake_pct"]["triggered"])

    def test_second_changed_bin_counts_for_overlap(self):
        a, b = run("a"), run("a2")
        for item in (a, b):
            item["corner"]["event"]["distance_pct"] = 7
        b["corner"]["profile"]["steer"][:2] = [v + 16 for v in a["corner"]["profile"]["steer"][:2]]
        change = compare_runs(a, b)["attribution"]["changes"][0]
        self.assertEqual((change["from_pct"], change["to_pct"], change["order"]), (0, 10, "overlap"))

    def test_position_and_duration_have_strict_limits(self):
        a, b = run("a"), run("b")
        x, y = a["corner"], b["corner"]
        x["profile"]["length_m"], y["profile"]["length_m"] = 100, 90
        y["profile"]["points"][3][2] += 5
        y["duration_ms"] = int(1.2 * x["duration_ms"])
        y["end_ms"] = y["start_ms"] + y["duration_ms"]
        self.assertTrue(compare_runs(a, b)["attribution"]["matched"])
        y["duration_ms"] += 1
        y["end_ms"] += 1
        y["profile"]["points"][3][2] += 0.01
        y["profile"]["length_m"] -= 0.01
        y["entry_kmh"] += 3
        y["entry_temp_c"] -= 10
        y["throttle_pct"] += 10
        outcome = compare_runs(a, b)
        self.assertTrue(outcome["comparable"])
        d = outcome["attribution"]
        self.assertCountEqual(d["flags"], ["entry", "entry_temp_c", "duration", "line"])
        self.assertEqual(d["checks"]["path_gap"]["station_pct"], 75)
        self.assertSetEqual(
            {k for k, v in d["checks"].items() if v["triggered"]},
            {"entry_kmh", "duration_ms", "length_m", "entry_temp_c", "path_gap", "throttle_pct"},
        )

    def test_restore_mismatch_holds_its_own_values(self):
        a, b, r = run("a"), run("b"), run("a2")
        b["corner"]["entry_kmh"] -= 2
        r["corner"]["entry_kmh"] += 2
        result = compare_experiment(a, b, "setup", r)
        self.assertEqual(result["attribution"]["checks"]["entry_kmh"]["delta"], -2)
        d = result["return_check"]
        self.assertEqual(d["mismatch"], "ba")
        self.assertEqual(d["checks"]["entry_kmh"]["delta"], 4)
        r["corner"]["profile"]["approach"] = None
        d = compare_experiment(a, b, "setup", r)["return_check"]
        self.assertEqual(d["missing"], {"b": ["approach"]})
        self.assertEqual(d["mismatch"], "aa")

    def test_ineligible_pair_explains_speed_and_route_without_outcome(self):
        a, b = run("a"), run("b")
        b["corner"]["entry_kmh"] /= 2
        b["corner"]["path"][0][2] += 40
        result = compare_runs(a, b)
        self.assertFalse(result["comparable"])
        self.assertNotIn("delta", result)
        self.assertTrue(result["checks"]["speed"]["triggered"])
        self.assertEqual(result["checks"]["path"]["gap_m"], 40)

    def test_adjacent_bin_changes_keep_both_inputs(self):
        a, b = run("a"), run("b")
        a["corner"]["profile"]["steer"][0:2] = [2, 3]
        b["corner"]["profile"]["steer"][0:2] = [17, 19]
        d = compare_runs(a, b)["attribution"]
        self.assertEqual(d["status"], "inputs")
        c = d["changes"][0]
        self.assertEqual((c["a"], c["b"], c["limit"]), ([2, 3], [17, 19], 15))
