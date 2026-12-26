"""Synthetic, already-matched records. No telemetry or database is needed."""

from copy import deepcopy
from unittest import TestCase

from src.tuning.effects import ARMS, demo_effects
from src.tuning.recommendations import rank
from src.tuning.track_score import score_track
from tests.test_recommendations import batch


def corner(no, rows=(), axis="front"):
    return {"no": no, "axis": axis, "effects": rank(rows, axis, "test")}


def lap(key, delta=0):
    return {
        "time_ms": 60_000 + delta,
        "identity": key,
        "start_kmh": 125,
        "start_temp_c": 85,
        "reasons": [],
    }


def monitor(no, gain=False, risks=()):
    gate = {"median": -900, "low": -1100, "high": -800, "n": 3}
    return {"no": no, "n": 3, "risks": list(risks), "gain": gain, "metrics": {"gate_ms": gate}}


def trial(key="one", changes=(-300, -300, -300), monitors=(), **setting):
    laps = []
    for i, change in enumerate(changes):
        for arm in ARMS:
            row = lap(f"{key}:{i}:{arm}", change if arm == "b" else 0)
            laps.append({**row, "arm": arm})
    return {
        "id": key,
        "setting": batch(1, **setting)[0]["setting"],
        "aa": [lap(f"baseline:{i}") for i in range(12)],
        "laps": laps,
        "monitors": list(monitors),
        "reasons": [],
    }


def timed(*trials):
    corners = [corner(1, batch(1)), corner(2, batch(2), "rear")]
    return score_track(corners, trials, timed=True)["plans"][0]


class CornerPolicy(TestCase):
    def test_no_demo_or_untested_dose_and_no_sum_of_gates(self):
        self.assertEqual(score_track([{"no": 1, "effects": demo_effects()}])["plans"], [])
        rows = batch(1) + batch(3, after=28) + batch(4, before=31) + batch(5, parameter="arb_rear")
        route = [corner(1, rows), corner(2, batch(2), "rear"), corner(3)]
        before = deepcopy(route)
        report = score_track(route, [trial()])
        self.assertEqual(route, before)
        self.assertEqual((report["selected"], len(report["plans"])), (0, 4))
        first = report["plans"][0]
        self.assertEqual((first["action"], first["next_no"]), ("corner", 3))
        self.assertEqual((first["coverage"], first["total"]), (2, 3))
        self.assertEqual((first["benefits"], first["unknown"]), ([1, 2], [3]))
        self.assertEqual(first["corners"][1]["groups"][0]["axis"], "rear")
        self.assertIsNone(first["lap"]["time_ms"])
        self.assertTrue(all(p["coverage"] == 1 for p in report["plans"][1:]))

    def test_ambiguous_evidence_is_never_two_independent_benefits(self):
        p = score_track([corner(1, batch(1)), corner(2, batch(1))])["plans"][0]
        self.assertEqual((p["unknown"], p["action"]), ([1, 2], "hold"))
        self.assertIn("ambiguous", p["blockers"])
        repeated = corner(1, [batch(1)[0]] * 3)
        self.assertIsNone(score_track([repeated, corner(2)])["selected"])
        with self.assertRaises(ValueError):
            score_track([corner(1), corner(1)])

    def test_no_signal_insufficient_and_unstable_are_distinct(self):
        route = [corner(1, batch(1, (0, 0, 0))), corner(2, batch(2)[:2])]
        report = score_track(route)
        self.assertIsNone(report["selected"])
        plan = report["plans"][0]
        self.assertEqual([c["status"] for c in plan["corners"]], ["neutral", "unknown"])
        stable = score_track(
            [corner(1, batch(1)), corner(2, batch(2, (0, 0, 0)))], [trial()], timed=True
        )
        self.assertEqual(stable["plans"][0]["action"], "confirm")
        route = [corner(1, batch(1)), corner(2, batch(2, (-11, -7, -4, -5)))]
        plan = score_track(route, [trial()], timed=True)["plans"][0]
        self.assertEqual((plan["action"], plan["next_no"]), ("corner", 2))
        self.assertIn("unstable", plan["blockers"])

    def test_history_or_passive_cost_vetoes_even_a_faster_whole_lap(self):
        for risks, observations in ((["exit"], []), ([], [monitor(2, risks=["exit"])])):
            route = [corner(1, batch(1)), corner(2, batch(2, risks=risks))]
            report = score_track(route, [trial(monitors=observations)], timed=True)
            self.assertIsNone(report["selected"])
            p = report["plans"][0]
            self.assertEqual((p["lap"]["status"], p["action"]), ("faster", "restore"))
            self.assertEqual((p["benefits"], p["costs"]), ([1], [2]))
            self.assertEqual(p["corners"][1]["risks"], ["exit"])
            self.assertIn("conflict", p["blockers"])

    def test_same_corner_opposite_axis_conflict(self):
        target = corner(1, batch(1))
        other = corner(1, batch(2, risks=["worse"]), "rear")["effects"]["groups"][0]
        target["effects"]["groups"].append({**other, "axis": "rear"})
        p = score_track([target, corner(2)])["plans"][0]
        self.assertEqual((p["action"], p["costs"]), ("restore", [1]))
        self.assertIn("conflict", p["blockers"])
        self.assertEqual([g["axis"] for g in p["corners"][0]["groups"]], ["front", "rear"])

    def test_calibrated_primary_gain_breaks_ties_without_time_projection(self):
        route = [corner(1, batch(1) + batch(2, (-8,) * 3, after=28)), corner(2)]
        preferred, fallback = score_track(route)["plans"]
        self.assertEqual([p["setting"]["after"] for p in (preferred, fallback)], [29, 28])
        self.assertIsNone(preferred["lap"]["time_ms"])

    def test_full_coverage_needs_one_primary_benefit_for_confirmation(self):
        obs = [monitor(1, True), monitor(2), monitor(3, True)]
        route = [corner(1), corner(2), corner(3)]
        p = score_track(route, [trial(monitors=obs)], timed=True)["plans"][0]
        self.assertEqual((p["action"], p["benefits"]), ("hold", [1, 3]))
        self.assertIn("no_primary", p["blockers"])
        route[0] = corner(1, batch(1))
        p = score_track(route, [trial(monitors=obs)], timed=True)["plans"][0]
        self.assertEqual([c["status"] for c in p["corners"]], ["gain", "observed", "observed_gain"])
        self.assertEqual((p["coverage"], p["action"], p["lap"]["n"]), (3, "confirm", 3))
        # An explicit negative decision wins over an attractive median gate time.
        self.assertEqual(p["corners"][1]["monitors"][0]["metrics"]["gate_ms"]["median"], -900)
        obs[1]["n"] = 2
        p = score_track(route, [trial(monitors=obs)], timed=True)["plans"][0]
        self.assertEqual((p["action"], p["unknown"], p["lap"]["status"]), ("corner", [2], "unclear"))
        self.assertNotIn("lap_noise", p["blockers"])

    def test_checked_section_covers_bends_without_counting_laps_or_adding_votes(self):
        route = [corner(1, batch(1)), corner(2)]
        section = {
            "id": "1",
            "setting": batch(1)[0]["setting"],
            "monitors": [monitor(1, True), monitor(2, True)],
        }
        p = score_track(route, [trial()], sections=[section, deepcopy(section)])["plans"][0]
        self.assertEqual((p["benefits"], p["coverage"], p["action"]), ([1, 2], 2, "lap"))
        self.assertEqual([c["status"] for c in p["corners"]], ["gain", "observed_gain"])
        self.assertEqual(len(p["corners"][1]["monitors"]), 1)
        self.assertEqual((p["lap"]["n"], p["lap"]["time_ms"], p["lap"]["batches"]), (0, None, []))
        passive = score_track([corner(1), corner(2)], sections=[section])
        self.assertIsNone(passive["selected"])
        section["monitors"][1] = monitor(2, risks=["slower"])
        self.assertEqual(score_track(route, sections=[section])["plans"][0]["action"], "restore")
        self.assertEqual(score_track(route, timed=True, sections=[section])["plans"][0]["unknown"], [2])

    def test_failed_section_can_warn_but_not_clear_other_corners(self):
        route = [corner(1, batch(1)), corner(2), corner(3)]
        section = {
            "id": "1",
            "setting": batch(1)[0]["setting"],
            "reasons": ["controls"],
            "monitors": [monitor(2, True), monitor(3, risks=["spin"])],
        }
        p = score_track(route, sections=[section])["plans"][0]
        self.assertEqual(p["action"], "restore")
        self.assertEqual((p["benefits"], p["unknown"], p["costs"]), ([1], [2, 3], [3]))
        self.assertFalse(p["corners"][2]["monitors"][0]["eligible"])
        self.assertEqual(p["corners"][2]["risks"], ["spin"])

    def test_ranking_uses_whole_lap_gain_then_requires_new_verification(self):
        route = [corner(1, batch(1) + batch(2, after=28)), corner(2, batch(3) + batch(4, after=28))]
        slow = trial("slow", after=28)
        fast = trial("fast", (-500, -500, -500))
        for trials in ([fast, slow], [slow, fast]):
            report = score_track(route, trials, timed=True)
            self.assertEqual(report["selected"], 0)
            first, second = report["plans"]
            self.assertEqual([p["setting"]["after"] for p in (first, second)], [29, 28])
            self.assertEqual(first["action"], "confirm")
        fast["monitors"] = [monitor(2, risks=["spin"])]
        first, second = score_track(route, [fast, slow], timed=True)["plans"]
        self.assertEqual((first["setting"]["after"], second["action"]), (28, "restore"))


class WholeLapPolicy(TestCase):
    def test_delta_is_b_minus_midpoint_but_must_beat_both_controls(self):
        record = trial(changes=(-300, -250, -350))
        record["laps"][2]["time_ms"] += 100
        first = timed(record)["lap"]
        self.assertEqual(first["time_ms"], {"n": 3, "low": -350, "median": -350, "high": -250})
        self.assertEqual((first["wins"], first["losses"], first["status"]), (3, 0, "faster"))
        record["laps"][1]["time_ms"] = 59_850
        lap_summary = timed(record)["lap"]
        self.assertEqual(lap_summary["batches"][0]["groups"][0]["delta_ms"], -200)
        self.assertEqual((lap_summary["wins"], lap_summary["status"]), (2, "unclear"))

    def test_noise_includes_extremes_and_across_pair_span(self):
        for indexes in ([1], [0, 1]):
            b = trial()
            for i in indexes:
                b["aa"][i]["time_ms"] += 200
            p = timed(b)
            limits = p["lap"]["batches"][0]
            self.assertEqual((limits["noise_ms"], limits["required_ms"]), (200, 400))
            self.assertEqual((p["action"], p["lap"]["status"]), ("lap", "unclear"))
        self.assertEqual(timed(trial(changes=(-200, -200, -200, 0)))["lap"]["status"], "faster")
        b = trial(changes=(-200.02,) * 3)
        b["aa"][1]["time_ms"] += 100.01
        self.assertEqual(timed(b)["lap"]["wins"], 3)
        b["laps"][1]["time_ms"] += 0.01
        self.assertEqual(timed(b)["lap"]["wins"], 2)

    def test_aa_keeps_consecutive_pairs_and_requires_twelve_and_eighty_percent(self):
        b = trial()
        b["aa"][1]["reasons"] = ["lap_route"]
        b["aa"][2]["start_temp_c"] = None
        result = timed(b)["lap"]["batches"][0]
        self.assertEqual([p["no"] for p in result["rejected_pairs"]], [1, 2])
        self.assertEqual((result["pairs"], result["n"]), (4, 0))
        b["aa"].extend([lap("13"), lap("14")])
        self.assertIn("lap_aa", timed(b)["lap"]["reasons"])  # five of seven
        b["aa"] = trial()["aa"][:11]
        self.assertIn("lap_aa", timed(b)["lap"]["reasons"])
        b["aa"].append(lap("12"))
        b["aa"][4]["start_kmh"] += 3
        self.assertEqual(timed(b)["lap"]["n"], 3)  # five of six
        b["aa"].append(lap("13"))
        pending = timed(b)["lap"]["batches"][0]
        self.assertEqual(pending["rejected_pairs"][-1], {"no": 7, "reasons": ["pending"]})
        self.assertEqual(pending["pairs"], 5)

    def test_any_invalid_triple_rejects_file_even_with_three_other_wins(self):
        for changes, reason in (
            ({"arm": "b"}, "lap_order"),
            ({"time_ms": 60_101}, "lap_drift"),
            ({"time_ms": float("nan")}, "lap_data"),
            ({"start_kmh": 128}, "lap_entry"),
            ({"start_temp_c": 90}, "lap_temp"),
            ({"start_temp_c": None}, "lap_data"),
            ({"reasons": ["lap_clock"]}, "lap_clock"),
        ):
            with self.subTest(reason=reason):
                b = trial(changes=(-300,) * 4)
                b["laps"][-1].update(changes)
                summary = timed(b)["lap"]
                self.assertIn(reason, summary["reasons"])
                self.assertEqual((summary["n"], summary["time_ms"]), (0, None))
        b = trial()
        b["laps"][0]["time_ms"] = b["laps"][2]["time_ms"] = 60_101
        self.assertIn("lap_context", timed(b)["lap"]["reasons"])
        b["laps"].pop()
        self.assertIn("lap_sample", timed(b)["lap"]["reasons"])

    def test_shared_aa_is_valid_but_no_trial_identity_can_be_reused(self):
        first, second = trial(), trial("two")
        self.assertEqual(timed(first, second, deepcopy(second))["lap"]["n"], 6)
        second["laps"][1]["identity"] = first["laps"][0]["identity"]
        result = timed(first, second)["lap"]
        self.assertIn("lap_reuse", result["reasons"])
        self.assertEqual(result["n"], 0)
        first["laps"][0]["identity"] = first["aa"][0]["identity"]
        self.assertIn("lap_reuse", timed(first)["lap"]["reasons"])

    def test_one_rejected_file_does_not_hide_other_times_or_its_own_warning(self):
        route = [corner(1, batch(1)), corner(2), corner(3)]
        bad = trial("bad", monitors=[monitor(2, True), monitor(3, risks=["other"])])
        bad["reasons"] = ["marker"]
        p = score_track(route, [trial(), bad], timed=True)["plans"][0]
        self.assertEqual((p["benefits"], p["unknown"], p["costs"]), ([1], [2, 3], [3]))
        self.assertEqual(p["coverage"], 1)
        self.assertFalse(p["corners"][2]["covered"])
        self.assertEqual((p["action"], p["lap"]["n"]), ("restore", 3))
        self.assertIn("marker", p["lap"]["reasons"])

    def test_failed_timed_file_limits_recommendation_even_with_other_clear_wins(self):
        for reason in ("lap_drift", "controls", "lap_temp"):
            with self.subTest(reason=reason):
                bad = trial("bad")
                if reason == "lap_drift":
                    bad["laps"][2]["time_ms"] += 150
                elif reason == "lap_temp":
                    bad["laps"][1]["start_temp_c"] += 5
                else:
                    bad["reasons"] = [reason]
                p = timed(bad, trial())
                self.assertEqual((p["action"], p["lap"]["n"]), ("lap", 3))
                self.assertIn(reason, p["lap"]["reasons"])
                self.assertIn("lap_invalid", p["blockers"])
        legacy = {**trial("legacy"), "laps": [], "aa": [], "reasons": ["counts"]}
        self.assertEqual(timed(legacy, trial())["action"], "confirm")

    def test_positive_history_cannot_hide_a_conflicting_file(self):
        faster = trial(changes=(-300,) * 9)
        slower = trial("two", (300, 300, 300))
        self.assertEqual(timed(slower)["lap"]["status"], "slower")
        result = timed(slower, faster)
        self.assertEqual((result["lap"]["status"], result["action"]), ("mixed", "restore"))
        self.assertIn("conflict", result["blockers"])
        uncertain = timed(faster, trial("three", (0, 0, 0)))
        self.assertEqual((uncertain["lap"]["status"], uncertain["action"]), ("mixed", "lap"))
