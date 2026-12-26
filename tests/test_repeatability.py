"""Synthetic A/A controls and counterexamples. No measured tuning effects."""

from copy import deepcopy
from unittest import TestCase

from src.tuning.repeatability import analyze_aa
from tests.test_review import run


def series(count=12, variant="a", index=0):
    template = run(variant, index)
    visits = []
    for i in range(count):
        arm = deepcopy(template)
        arm.update(run_id=f"{i:032x}", recorded_us=i + 1, demo=False)
        c = arm["corner"]
        visits.append(
            {
                "index": i,
                "offset_ms": c["start_ms"],
                "segment": i,
                "max_m": 0,
                "max_gap_ms": 25,
                "gate_ms": c["duration_ms"],
                "run": arm,
                "fragments": [i],
                "reasons": [],
            }
        )
    return visits


def corner(v):
    return v["run"]["corner"]


class Repeatability(TestCase):
    def test_confirmation_and_recording_integrity_do_not_change_the_sample(self):
        for index, axis, key in ((0, "front", "arb"), (1, "rear", "accel_up")):
            visits = series(index=index)
            snapshot = deepcopy(visits)
            ready = analyze_aa(visits, confirmed=True)
            self.assertEqual(ready["status"], "ready", ready["blockers"])
            self.assertEqual(ready["diagnosis"]["dominant"], 6)
            self.assertEqual(ready["diagnosis"]["labels"], 0)
            self.assertEqual(ready["diagnosis"]["axis"], axis)
            self.assertEqual(ready["parameter"]["key"], key)
            self.assertNotIn("step", ready["parameter"])
            self.assertEqual(visits, snapshot)
            held = analyze_aa(visits, integrity=False)
            self.assertEqual(held["blockers"], ["integrity", "unconfirmed"])
            self.assertEqual(held["metrics"], ready["metrics"])
            self.assertIsNone(held["parameter"])

    def test_validation_anchor_belongs_to_the_dominant_pattern(self):
        visits = series()
        for visit in visits[:2]:
            corner(visit)["test"] = "travel"
        report = analyze_aa(visits, confirmed=True)
        self.assertEqual(report["diagnosis"]["dominant"], 5)
        self.assertEqual(report["diagnosis"]["anchor_pass"], 3)

    def test_empty_and_unpaired(self):
        empty = analyze_aa([])
        self.assertFalse(empty["ready"])
        self.assertEqual(empty["pairs"], [])
        self.assertIsNone(empty["metrics"]["entry_kmh"]["median"])
        odd = analyze_aa(series(11), confirmed=True)
        self.assertEqual(odd["blockers"], ["short"])
        self.assertEqual(odd["qualified"], 5)
        self.assertIsNone(odd["pairs"][-1]["second"])
        self.assertEqual(odd["visits"][-1]["status"], "pending")
        self.assertEqual(odd["metrics"]["duration_ms"]["n"], 5)

    def test_original_pairing_survives_a_missed_visit_and_manual_disturbance(self):
        v = series(14)
        v[2].update(run=None, reasons=["missed"], fragments=[], index=None)
        v[12]["label"] = {"kind": "normal", "disturbed": True}
        first = analyze_aa(v[:12], confirmed=True)
        self.assertTrue(first["ready"])
        self.assertEqual(first["qualified"], 5)
        self.assertEqual(first["visits"][2]["status"], "rejected")
        self.assertEqual(first["visits"][3]["status"], "withheld")
        self.assertEqual(first["visits"][3]["reasons"], [])
        self.assertEqual(first["pairs"][1]["reasons"], ["missed"])
        self.assertEqual(first["pairs"][2]["first"], 5)
        self.assertEqual(first["pairs"][2]["second"], 6)
        longer = analyze_aa(v, confirmed=True)
        self.assertEqual(longer["required"], 6)
        self.assertEqual(longer["blockers"], ["quality"])
        self.assertEqual(longer["pairs"][-1]["reasons"], ["manual"])
        self.assertEqual(longer["diagnosis"]["labels"], 0)

    def test_duplicate_crossing_cannot_be_reused_across_pairs(self):
        v = series()
        v[2] = deepcopy(v[1])
        result = analyze_aa(v, confirmed=True)
        self.assertIn("integrity", result["blockers"])
        self.assertEqual(result["visits"][2]["reasons"], ["overlap"])
        self.assertEqual(result["pairs"][1]["reasons"], ["overlap"])
        self.assertEqual(result["qualified"], 5)
        self.assertIsNone(result["parameter"])

    def test_individual_missing_inputs_and_noncomparable_conditions(self):
        v = series()
        corner(v[1])["entry_temp_c"] = None
        corner(v[3])["profile"]["resolved"] = False
        corner(v[5])["event"]["gear"] = 11
        v[7]["max_gap_ms"] = 81
        v[9]["run"]["demo"] = True
        corner(v[11])["entry_kmh"] += 30
        result = analyze_aa(v)
        self.assertEqual(result["qualified"], 0)
        for pair, code in zip(
            result["pairs"],
            ("entry_temp_c", "profile", "event_gear", "gap", "source", "speed"),
            strict=True,
        ):
            self.assertEqual(pair["status"], "rejected")
            self.assertIn(code, pair["reasons"])
        self.assertEqual(result["pairs"][-1]["delta"], {})
        self.assertEqual(result["pairs"][-1]["checks"]["speed"]["delta"], 30)

    def test_approach_temperature_speed_and_distance_bin_limits(self):
        v = series()
        corner(v[1])["entry_kmh"] += 3
        corner(v[3])["entry_temp_c"] += 5
        corner(v[5])["profile"]["approach"]["brake"] -= 10.1
        corner(v[7])["profile"]["approach"]["steer"] += 10
        corner(v[9])["profile"]["brake"][5:7] = [55, 55]
        corner(v[11])["profile"]["gear"][5:7] = [11, 11]
        result = analyze_aa(v)
        pairs = result["pairs"]
        self.assertEqual(pairs[0]["reasons"], ["entry_kmh"])
        self.assertEqual(pairs[1]["reasons"], ["entry_temp_c"])
        self.assertEqual(pairs[1]["checks"]["entry_temp_c"]["limit"], 5)
        self.assertEqual(pairs[2]["reasons"], ["approach_brake"])
        self.assertEqual(pairs[2]["delta"]["approach_brake"], -10.1)
        self.assertEqual(pairs[3]["reasons"], [])
        self.assertEqual(pairs[3]["status"], "accepted")
        self.assertEqual(pairs[4]["reasons"], ["input_brake"])
        self.assertEqual(pairs[4]["changes"][0]["from_pct"], 25)
        self.assertEqual(pairs[5]["reasons"], ["input_gear"])
        self.assertTrue(pairs[5]["changes"][0]["unstable"])
        self.assertEqual(result["metrics"]["entry_temp_c"]["n"], 1)
        self.assertIsNone(result["metrics"]["entry_temp_c"]["drift"])

    def test_signed_deltas_dispersion_and_gate_timing(self):
        v = series()
        for row, d in zip(v[1::2], (-3, -1, 0, 1, 2, 3), strict=True):
            row["gate_ms"] += 10 * d
            corner(row)["min_kmh"] += d
        v[0]["gate_ms"] = None
        result = analyze_aa(v, confirmed=True)
        self.assertTrue(result["ready"])
        stats = result["metrics"]["min_kmh"]
        self.assertEqual(stats["n"], 6)
        self.assertEqual(stats["median"], 0.5)
        self.assertEqual(stats["median_abs"], 1.5)
        self.assertEqual(stats["mad"], 1.5)
        self.assertEqual(stats["max_abs"], 3)
        self.assertEqual(stats["drift"], 1.5)
        self.assertEqual(stats["span"], 3)
        self.assertEqual(result["metrics"]["gate_ms"]["n"], 5)
        self.assertEqual(result["metrics"]["gate_ms"]["median"], 10)
        self.assertEqual(result["metrics"]["duration_ms"]["max_abs"], 0)

    def test_effect_size_and_side_effects_cannot_filter_out_an_unfavorable_pair(self):
        v = series()
        corner(v[1])["loss_ms"]["front"] -= 160
        corner(v[3])["exit_kmh"] -= 2.1
        corner(v[5])["min_kmh"] -= 3.1
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["qualified"], 6)
        self.assertIn("noise", result["blockers"])
        self.assertEqual(set(result["noise_keys"]), {"front_pp", "exit_kmh", "min_kmh"})
        self.assertEqual(result["metrics"]["front_pp"]["max_abs"], 5)
        self.assertEqual(result["metrics"]["front_pp"]["guard"], {"limit": 5, "operator": ">="})
        self.assertEqual(result["pairs"][0]["variation_flags"], ["front_pp"])
        self.assertEqual(result["pairs"][1]["variation_flags"], ["exit_kmh"])
        self.assertEqual(result["pairs"][2]["variation_flags"], ["min_kmh"])
        self.assertFalse(result["pairs"][1]["repeated"])
        self.assertTrue(result["pairs"][1]["consistent"])
        self.assertIsNone(result["parameter"])

    def test_span_does_not_hide_pairwise_stable_but_alternating_driving(self):
        v = series()
        for i, row in enumerate(v):
            c = corner(row)
            if i // 2 in (1, 4):
                c["entry_kmh"] += 3
                c["entry_temp_c"] += 5
                c["event"]["distance_pct"] += 11
                c["loss_ms"]["front"] -= 160
            if i >= 6:
                c["profile"]["approach"]["brake"] -= 11
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["qualified"], 6)
        self.assertIn("noise", result["blockers"])
        self.assertIn("drift", result["blockers"])
        self.assertEqual(result["drift_keys"], ["approach_brake"])
        self.assertEqual(
            set(result["span_keys"]),
            {"entry_kmh", "entry_temp_c", "onset_pct", "front_pp", "approach_brake"},
        )
        self.assertEqual(result["metrics"]["entry_kmh"]["max_abs"], 0)
        self.assertEqual(result["metrics"]["onset_pct"]["drift"], 0)

    def test_absence_or_unsupported_motion_is_not_diagnostic_agreement(self):
        no_signal = analyze_aa(series(variant="b"), confirmed=True)
        self.assertEqual(no_signal["qualified"], 6)
        self.assertEqual(no_signal["diagnosis"]["absence"], 6)
        self.assertEqual(no_signal["diagnosis"]["agreement"], 0)
        self.assertEqual(no_signal["diagnosis"]["supported"], 0)
        self.assertEqual(no_signal["blockers"], ["no_signal"])
        self.assertIsNone(no_signal["metrics"]["onset_pct"]["median"])
        v = series()
        for row in v[1::2]:
            corner(row)["dynamics"]["motion"]["state"] = "conflict"
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["qualified"], 6)
        self.assertEqual(result["diagnosis"]["agreement"], 0)
        self.assertEqual(result["diagnosis"]["absence"], 0)
        self.assertEqual(result["blockers"], ["no_signal"])

    def test_gear_phase_and_cause_define_dominance(self):
        v = series()
        for row in v[:4]:
            corner(row)["event"]["gear"] = 4
        corner(v[4])["phase"] = "brake"
        corner(v[6])["dynamics"]["cause"] = "lift"
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["diagnosis"]["agreement"], 4)
        self.assertEqual(result["diagnosis"]["repeated"], 4)
        self.assertEqual(result["diagnosis"]["dominant"], 2)
        self.assertEqual(result["metrics"]["onset_pct"]["n"], 6)
        self.assertIn("inconsistent", result["blockers"])
        self.assertIn("unresolved", result["blockers"])
        self.assertIsNone(result["parameter"])

    def test_opposite_response_and_benchmark_veto_keep_all_controlled_pairs(self):
        v = series()
        c = corner(v[11])
        c["bias"] = c["event"]["axis"] = c["dynamics"]["motion"]["axis"] = "rear"
        c["loss_ms"].update(front=0, rear=1750)
        corner(v[1])["benchmark"] = {"status": "typical", "ranges": {"q": {}}}
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["qualified"], 6)
        self.assertEqual(result["pairs"][0]["reasons"], [])
        self.assertEqual(result["pairs"][0]["attribution"], "personal_hold")
        self.assertIn("opposite", result["blockers"])
        self.assertIn("baseline", result["blockers"])
        self.assertTrue(result["visits"][1]["baseline_veto"])

    def test_cross_pair_profile_switch_and_pending_baseline(self):
        v = series()
        for i, row in enumerate(v):
            corner(row)["benchmark"] = {"label": "cold" if i < 6 else "dry", "status": "learning"}
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["qualified"], 6)
        self.assertEqual(result["blockers"], ["profile_mismatch"])
        for row in v:
            corner(row)["benchmark"]["label"] = "dry"
        corner(v[0])["benchmark"]["status"] = "pending"
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["blockers"], ["baseline"])
        self.assertTrue(result["visits"][0]["baseline_veto"])

    def test_subjective_agreement_is_separate_from_physical_diagnosis(self):
        v = series()
        v[0]["label"] = {"kind": "push", "phase": "entry"}
        v[1]["label"] = {"kind": "push", "phase": "unknown"}
        v[2]["label"] = {"kind": "uncertain"}
        v[3]["label"] = {"kind": "push", "phase": "exit"}
        v[4]["label"] = {"kind": "normal"}
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["blockers"], ["driver_conflict"])
        self.assertEqual(result["diagnosis"]["labels"], 4)
        self.assertEqual(result["diagnosis"]["label_matches"], 2)
        self.assertEqual(result["diagnosis"]["agreement"], 6)
        self.assertIsNone(result["visits"][2]["label_match"])
        self.assertFalse(result["visits"][3]["label_match"])
        self.assertEqual(result["visits"][3]["where"], "entry")
        self.assertEqual(result["visits"][3]["phase"], "coast")

    def test_secondary_and_simultaneous_axle_loss_veto(self):
        v = series()
        for row in v[1::2]:
            corner(row)["loss_ms"].update(rear=350, both=160)
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["qualified"], 6)
        self.assertEqual(result["blockers"], ["noise"])
        self.assertEqual(result["noise_keys"], ["rear_pp", "both_pp"])
        self.assertEqual(result["metrics"]["rear_pp"]["median"], 10.9)

    def test_distance_profiles_shift_together_after_three_pairs(self):
        v = series()
        for row in v[6:]:
            profile = corner(row)["profile"]
            profile["steer"][11:13] = [x + 16 for x in profile["steer"][11:13]]
            profile["gear"][15:17] = [5, 5]
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["qualified"], 6)
        self.assertEqual(result["blockers"], ["input_shift"])
        shifts = result["input_shifts"]
        self.assertTrue(
            any(
                s["reference"] == 3 and s["pair"] == 4 and s["channel"] == "steer" and s["delta"] == 16
                for s in shifts
            )
        )
        self.assertTrue(
            any(s["pair"] is None and s["channel"] == "gear" and s["b"] == [5, 5] for s in shifts)
        )

    def test_alternating_profiles_and_cumulative_changes_with_nonconsecutive_accepted_ids(self):
        v = series()
        v[2]["reasons"] = ["partial"]
        for i, row in enumerate(v):
            profile = corner(row)["profile"]
            profile["brake"][13:15] = [3 * (i // 2)] * 2
            profile["throttle"][4:6] = [40 + (i // 2 % 2) * 16] * 2
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["qualified"], 5)
        self.assertEqual(result["blockers"], ["input_shift"])
        index = {(s["reference"], s["pair"], s["channel"]) for s in result["input_shifts"]}
        self.assertIn((1, 6, "brake"), index)
        self.assertIn((3, 4, "throttle"), index)

    def test_failed_onset_repeat_stays_in_target_axle_noise(self):
        v = series()
        corner(v[0])["event"]["distance_pct"] -= 12.8
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["qualified"], 6)
        self.assertEqual(result["diagnosis"]["dominant"], 5)
        self.assertFalse(result["pairs"][0]["repeated"])
        onset = result["metrics"]["onset_pct"]
        self.assertEqual(onset["n"], 6)
        self.assertEqual(onset["max_abs"], 12.8)
        self.assertEqual(result["blockers"], ["noise"])
        self.assertEqual(result["noise_keys"], ["onset_pct"])

        # A supported pattern is only needed to specify the target axle.
        # An event on that axle with weak dynamics still contributes noise.
        corner(v[0])["dynamics"]["motion"]["state"] = "conflict"
        corner(v[0])["bias"] = "none"
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["metrics"]["onset_pct"]["n"], 6)
        self.assertIn("noise", result["blockers"])
        corner(v[0])["event"]["axis"] = "rear"
        result = analyze_aa(v, confirmed=True)
        self.assertEqual(result["metrics"]["onset_pct"]["n"], 5)
        self.assertNotIn("onset_pct", result["pairs"][0]["delta"])
