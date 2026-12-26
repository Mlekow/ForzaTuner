"""Counterexamples for A/A-calibrated validation. All telemetry is synthetic."""

from copy import deepcopy
from unittest import TestCase

from src.tuning.measurement import motion_grid
from src.tuning.repeatability import analyze_aa
from src.tuning.review import sample_window
from src.tuning.validation import analyze_aba
from tests.test_repeatability import corner, series
from tests.test_review import run

SETTING = {"parameter": "arb_front", "before": 30, "after": 29, "restored": 30}


def baseline(source=None):
    controls = source or series()
    return dict(analyze_aa(controls, confirmed=True), anchor=controls[0]["run"])


def analyze(controls, visits, **kw):
    return analyze_aba(controls, visits, **{"setting": SETTING, "confirmed": True, **kw})


class Validation(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = baseline()
        cls.template = series(15)
        for i, v in enumerate(cls.template):
            arm = ("a", "b", "restored")[i % 3]
            variant = "a" if arm == "restored" else arm
            v.update(phase=arm, visit_id=f"p{i + 1}")
            v["run"].update(run_id=f"{i + 99:032x}", recorded_us=i + 200)
            if arm == "b":
                v["run"]["corner"] = run("b")["corner"]
            v["grid"] = motion_grid(sample_window(variant).frames, corner(v))

    def setUp(self):
        self.a = deepcopy(self.original)
        self.v = deepcopy(self.template[:9])

    def test_keeps_repeatable_contrast_even_when_b_loses_its_slip_event(self):
        for v in self.v[1::3]:
            corner(v).update(event=None, loss_ms={"front": 0, "rear": 0, "both": 0})
        saved = deepcopy((self.a, self.v))
        result = analyze(self.a, self.v)
        self.assertEqual(result["decision"], "keep_b")
        self.assertEqual(result["blockers"], [])
        self.assertEqual((result["qualified"], result["wins"]), (3, 3))
        self.assertEqual(
            result["metrics"]["target_pp"], {"n": 3, "median": -54.69, "low": -54.69, "high": -54.69}
        )
        self.assertEqual(result["metrics"]["q_pct"]["median"], 0)
        self.assertEqual((self.a, self.v), saved)

    def test_two_sided_contrast_and_observed_gate_time(self):
        for v in self.v[2::3]:
            corner(v)["loss_ms"]["front"] -= 50
            v["gate_ms"] += 20
        first = analyze(self.a, self.v)["groups"][0]
        self.assertEqual(first["metrics"]["target_pp"], -38.28)
        self.assertEqual(first["vs_a_pp"], -39.06)
        self.assertEqual(first["vs_restored_pp"], -37.5)
        self.assertEqual(first["drift_pp"], 1.56)
        self.assertEqual(first["metrics"]["gate_ms"], -10)
        self.assertTrue(first["win"])

    def test_empirical_aa_noise_reverses_decision_for_same_recorded_effect(self):
        for v in self.v[1::3]:
            corner(v)["loss_ms"]["front"] = 1750 - 192
        quiet = analyze(self.a, self.v)
        self.assertEqual(quiet["decision"], "keep_b")
        self.assertEqual(quiet["minimum_pp"], 5)
        aa = series()
        for v in aa[1::2]:
            corner(v)["loss_ms"]["front"] -= 125
        noisy = baseline(aa)
        self.assertTrue(noisy["ready"])
        outcome = analyze(noisy, self.v)
        self.assertEqual(outcome["decision"], "restore_a")
        self.assertEqual(outcome["noise"]["target_pp"]["max_abs"], 3.9)
        self.assertEqual(outcome["minimum_pp"], 7.8)
        self.assertEqual(outcome["wins"], 0)
        self.assertEqual(outcome["metrics"], quiet["metrics"])

    def test_one_beneficial_average_is_not_enough_to_beat_both_controls(self):
        for v in self.v[1::3]:
            corner(v)["loss_ms"]["front"] = 1750 - 176
        for v in self.v[2::3]:
            corner(v)["loss_ms"]["front"] -= 50
        outcome = analyze(self.a, self.v)
        self.assertEqual(outcome["decision"], "restore_a")
        self.assertEqual(outcome["qualified"], 3)
        self.assertEqual(outcome["wins"], 0)

    def test_cross_file_and_within_triplet_drift(self):
        for i, v in enumerate(self.v):
            if i % 3 != 1:
                corner(v)["loss_ms"]["front"] += 250
        shifted = analyze(self.a, self.v)
        self.assertEqual(shifted["decision"], "hold")
        self.assertEqual(shifted["groups"][0]["context_keys"], ["target_pp"])
        self.assertIsNone(shifted["metrics"]["target_pp"]["median"])
        for v in self.v[::3]:
            corner(v)["loss_ms"]["front"] -= 250
        restored = analyze(self.a, self.v)
        self.assertEqual(restored["groups"][0]["drift_keys"], ["target_pp"])
        self.assertEqual(restored["qualified"], 0)

    def test_new_control_strategy_no_longer_matches_aa(self):
        for v in self.v:
            corner(v)["profile"]["steer"][9:11] = [10, 10]
        outcome = analyze(self.a, self.v)
        self.assertEqual(outcome["decision"], "hold")
        self.assertIn("context", outcome["groups"][0]["reasons"])

    def test_tighter_aa_temperature_threshold_on_new_and_prior_controls(self):
        corner(self.v[1])["entry_temp_c"] += 5
        outcome = analyze(self.a, self.v)
        group = outcome["groups"][0]
        self.assertIn("entry_temp_c", group["pairs"]["ab"]["reasons"])
        self.assertIn("entry_temp_c", group["pairs"]["ba"]["reasons"])
        self.assertEqual(outcome["qualified"], 2)
        self.assertEqual(outcome["groups"][1]["first"], 4)
        for v in (self.v[0], self.v[2]):
            corner(v)["entry_temp_c"] += 5
        self.assertIn("context", analyze(self.a, self.v)["groups"][0]["reasons"])

    def test_counts_null_and_adverse_trials_in_denominator(self):
        v = deepcopy(self.template)
        corner(v[1])["loss_ms"]["front"] = 1750
        self.assertEqual(analyze(self.a, v[:9])["decision"], "restore_a")
        enough = analyze(self.a, v[:12])
        self.assertEqual((enough["decision"], enough["qualified"], enough["wins"]), ("keep_b", 4, 3))
        corner(v[4])["loss_ms"]["front"] = 1750
        self.assertEqual(analyze(self.a, v)["decision"], "restore_a")
        corner(v[1])["loss_ms"]["front"] += 200
        adverse = analyze(self.a, v)
        self.assertEqual(adverse["qualified"], 5)
        self.assertIn("worse", adverse["risks"])

    def test_any_observed_adverse_cost_vetoes_retention(self):
        v = deepcopy(self.template)
        b = corner(v[1])
        b["loss_ms"]["rear"] = 160
        b["loss_ms"]["both"] = 96
        b["exit_kmh"] -= 0.7
        b["min_kmh"] -= 3.1
        b["dynamics"]["power_slip_ms"]["rear_inner"] = 130
        b["travel_limit_ms"] = 200
        v[1]["grid"][5]["q"] *= 0.85
        v[1]["gate_ms"] += 31
        result = analyze(self.a, v)
        self.assertCountEqual(
            result["risks"], ["other", "both", "exit", "min_speed", "spin", "travel", "push", "slower"]
        )
        self.assertEqual(result["decision"], "restore_a")
        self.assertEqual(result["wins"], 4)
        self.assertEqual(result["required_wins"], 4)
        self.assertEqual(result["metrics"]["other_pp"]["median"], 0)
        self.assertEqual(result["metrics"]["other_pp"]["high"], 5)

    def test_missing_motion_or_return_drift_preserves_unverified_warnings(self):
        corner(self.v[1])["loss_ms"]["rear"] = 160
        self.v[1]["grid"][5] = None
        self.v[5]["gate_ms"] += 60
        corner(self.v[4])["travel_limit_ms"] = 220
        self.v[8]["gate_ms"] = None
        result = analyze(self.a, self.v)
        self.assertEqual(result["risks"], [])
        self.assertEqual(result["groups"][0]["warnings"], ["other"])
        self.assertIn("motion", result["groups"][0]["reasons"])
        self.assertEqual(result["groups"][1]["warnings"], ["travel"])
        self.assertIn("drift", result["groups"][1]["reasons"])
        self.assertIn("missing", result["groups"][2]["reasons"])
        self.assertEqual(result["qualified"], 0)
        self.assertEqual(result["decision"], "hold")

    def test_partial_manual_and_missing_passes_stay_in_their_slots(self):
        self.v[1].update(run=None, reasons=["missed"], index=None)
        self.v[3]["label"] = {"kind": "uncertain", "disturbed": True}
        self.v.extend(self.template[9:11])
        result = analyze(self.a, self.v)
        self.assertEqual([g["first"] for g in result["groups"]], [1, 4, 7, 10])
        self.assertIn("manual", result["groups"][1]["reasons"])
        self.assertEqual(result["visits"][2]["status"], "withheld")
        self.assertEqual(result["groups"][3]["status"], "pending")
        self.assertIn("incomplete", result["blockers"])
        self.assertEqual(result["qualified"], 1)
        self.assertEqual(result["decision"], "hold")

    def test_rejected_b_cannot_be_cherry_picked_away(self):
        visits = deepcopy(self.template[:12])
        corner(visits[4])["profile"]["steer"][6:8] = [0, 0]
        result = analyze(self.a, visits)
        self.assertIn("input_steer", result["groups"][1]["reasons"])
        self.assertEqual(result["qualified"], 3)
        self.assertEqual(result["wins"], 3)
        self.assertEqual(result["decision"], "hold")

    def test_unconfirmed_and_invalid_sources_suppress_setup_estimates(self):
        for kw in [
            {"confirmed": False},
            {"integrity": False},
            {"issues": ["marker"]},
            {"issues": ["chronology"]},
        ]:
            with self.subTest(kw=kw):
                result = analyze(self.a, self.v, **kw)
                self.assertEqual(result["decision"], "hold")
                self.assertIsNone(result["groups"][0]["metrics"])
                self.assertEqual(result["wins"], 0)
        self.a["metrics"]["gate_ms"]["n"] = 4
        self.assertIn("baseline", analyze(self.a, self.v)["blockers"])
        self.assertIn("baseline", analyze({}, self.v)["blockers"])

    def test_duplicate_or_unlogged_arms_fail_closed(self):
        self.v[4]["phase"] = "unknown"
        self.assertIn("phase", analyze(self.a, self.v)["blockers"])
        self.v[4]["phase"] = "b"
        self.v[4]["visit_id"] = self.v[1]["visit_id"]
        self.assertIn("integrity", analyze(self.a, self.v)["blockers"])

    def test_same_live_drive_different_files_in_order(self):
        for i, v in enumerate(self.v):
            v["run"]["run_id"] = self.a["anchor"]["run_id"]
            for field in ("start_ms", "end_ms"):
                corner(v)[field] += (i + 1) * 15000
        self.assertEqual(analyze(self.a, self.v)["decision"], "keep_b")

    def test_mismatched_diagnosis_base_prior_and_feedback(self):
        corner(self.v[0])["benchmark"] = {"status": "pending"}
        corner(self.v[3])["phase"] = "power"
        self.v[8]["label"] = {"kind": "loose"}
        result = analyze(self.a, self.v)
        self.assertIn("baseline", result["groups"][0]["reasons"])
        self.assertIn("diagnosis", result["groups"][1]["reasons"])
        self.assertIn("driver_conflict", result["groups"][2]["reasons"])

    def test_parameter_requires_exposure_and_exact_restoration(self):
        result = analyze(
            self.a,
            self.v,
            setting={**SETTING, "parameter": "gear_10", "before": 3, "after": 2, "restored": 3},
        )
        self.assertIn("unengaged", result["groups"][0]["reasons"])
        with self.assertRaises(ValueError):
            analyze(self.a, self.v, setting={**SETTING, "restored": 29.99})

    def test_rear_target_uses_rear_noise_and_front_costs(self):
        controls = baseline(series(index=1))
        visits = series(9, index=1)
        for i, v in enumerate(visits):
            v["run"].update(run_id=f"{200 + i:032x}", recorded_us=200 + i)
            c = corner(v)
            v.update(phase=("a", "b", "restored")[i % 3], grid=motion_grid(sample_window("a").frames, c))
            if i % 3 == 1:
                c["loss_ms"]["rear"] = 0
                c.update(bias="none", event=None, phase=None, test="repeat")
                c["dynamics"]["cause"] = "unclear"
        setting = {"parameter": "diff_accel_rear", "before": 40, "after": 41, "restored": 40}
        r = analyze(controls, visits, setting=setting)
        self.assertEqual((r["decision"], r["axis"]), ("keep_b", "rear"))
        self.assertEqual(r["noise"]["target_pp"]["center"], controls["metrics"]["rear_pp"]["center"])
        corner(visits[1])["loss_ms"]["front"] = 240
        self.assertIn("other", analyze(controls, visits, setting=setting)["risks"])

    def test_unavailable_signals_never_promote_a_contrast(self):
        del corner(self.v[1])["dynamics"]
        result = analyze(self.a, self.v)
        self.assertIn("missing", result["visits"][1]["reasons"])
        self.assertEqual((result["decision"], result["qualified"]), ("hold", 2))

    def test_driver_feedback_counts_as_a_cost_without_removing_trial(self):
        self.v[4]["label"] = {"kind": "loose", "severity": 3}
        result = analyze(self.a, self.v)
        self.assertEqual(result["decision"], "restore_a")
        self.assertEqual((result["qualified"], result["wins"]), (3, 2))
        self.assertIn("driver", result["groups"][1]["risks"])

    def test_not_enough_independent_evidence_for_retention(self):
        for count in [0, 1, 3, 6, 8, 10]:
            with self.subTest(count=count):
                r = analyze(self.a, self.template[:count])
                self.assertEqual(r["decision"], "hold")
                self.assertEqual(r["qualified"], count // 3)
                self.assertEqual(r["metrics"]["target_pp"]["n"], count // 3)
