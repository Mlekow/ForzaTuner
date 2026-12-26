"""Synthetic summaries of independent, pre-screened P4 and factorial trials."""

import json
from copy import deepcopy
from unittest import TestCase

from src.tuning.combinations import MAX_PROBES, check, freeze, recommend
from src.tuning.factorial import schedule
from src.tuning.track_score import score_track
from tests.test_recommendations import batch
from tests.test_track_score import corner, monitor, trial


def setting(parameter="arb_front", before=30, after=29):
    return {"parameter": parameter, "before": before, "after": after}


X = setting()
Y = setting("arb_rear")
Z = setting("pressure_rear")


def course(*plans):
    return {"plans": list(plans), "corners": [{"no": 1}, {"no": 2}]}


def single(i, change, no=1, timed=True, cost=False):
    other = 3 - no
    corners = [corner(no, batch(i, **change)), corner(other)]
    source = trial(str(i), monitors=[monitor(other, risks=["exit"] if cost else [])], **change)
    return score_track(corners, [source], timed=timed)["plans"][0]


def stat(v, n=3):
    return {"n": n, "low": v - 20, "median": v, "high": v + 20}


def record(i, changes=(X, Y), *, delta=-900, relative=-300, blocks=3, forecast=None):
    arms = []
    interactions = []
    for mask in range(1, 1 << len(changes)):
        arm = {
            "mask": mask,
            "losses": 0,
            "worse": 0,
            "costs": [],
            "risks": [],
            "corners": [monitor(1, gain=True), monitor(2)],
        }
        arms.append(arm)
        if mask.bit_count() >= 2:
            metric = {**stat(-12, blocks), "status": "synergy", "required": 10}
            interactions.append(
                {
                    "mask": mask,
                    "status": "unclear",
                    "delta_ms": stat(-20 * mask, blocks),
                    "required_ms": 400 if mask.bit_count() == 2 else 800,
                    "corners": [{"no": 1, "metrics": {"rear_pp": metric}}],
                }
            )
    result = {
        "n": blocks,
        "eligible": True,
        "delta_ms": stat(delta, blocks),
        "vs_best_ms": stat(relative, blocks),
        "required_ms": 200,
        "wins": blocks if delta <= -200 else 0,
        "losses": blocks if delta >= 200 else 0,
        "better": blocks if relative <= -200 else 0,
        "worse": blocks if relative >= 200 else 0,
        "benefits": [1],
        "costs": [],
        "risks": [],
        "arms": arms,
        "interactions": interactions,
    }
    return {
        "id": str(i),
        "settings": list(changes),
        "completed": i,
        "result": result,
        "forecast": forecast,
    }


def sliders(p):
    return [s["parameter"] for s in p["settings"]]


def first(*records):
    return recommend(course(), records)["plans"][0]


class Proposals(TestCase):
    def test_no_cold_forecast_or_two_doses_of_one_slider(self):
        for route in (
            course(),
            course(single(1, X)),
            course(single(1, X), single(2, setting(after=28))),
        ):
            self.assertEqual(recommend(route, []), {"selected": None, "plans": []})
        route = course(single(1, X), single(2, Y), single(3, Z, 2))
        before = deepcopy(route)
        r = recommend(route, [])
        self.assertEqual(route, before)
        self.assertEqual((r["selected"], len(r["plans"])), (0, 4))
        p = r["plans"][0]
        self.assertEqual(p["action"], "probe")
        self.assertEqual(sliders(p), ["arb_front", "pressure_rear"])
        self.assertEqual(p["overlap"], [])
        self.assertEqual(p["unknown"], [1, 2])
        self.assertTrue(all(s["delta_ms"]["median"] == -300 for s in p["singles"]))
        self.assertTrue(all(x["forecast"] is None and x["delta_ms"] is None for x in r["plans"]))
        self.assertIsNone(freeze(r, [X, Y]))
        self.assertEqual(recommend({**route, "demo": True}, [])["plans"], [])

    def test_incomplete_timing_can_nominate_but_never_outrank_two_timed_singles(self):
        route = course(single(1, X), single(2, Y), single(3, Z, 2, timed=False))
        r = recommend(route, [])
        self.assertEqual(sliders(r["plans"][0]), ["arb_front", "arb_rear"])
        self.assertEqual(r["plans"][0]["overlap"], [1])
        self.assertEqual(r["plans"][1]["action"], "probe")
        self.assertIsNone(r["plans"][1]["singles"][-1]["delta_ms"])
        self.assertIsNone(r["plans"][1]["forecast"])

    def test_known_cost_stays_visible_and_vetoes_retesting(self):
        route = course(single(1, X), single(2, Y, cost=True))
        self.assertIsNone(recommend(route, [])["selected"])
        r = recommend(route, [record(1)])
        self.assertIsNone(r["selected"])
        p = r["plans"][0]
        self.assertEqual(p["subset_costs"], [2])
        self.assertEqual(p["costs"], [])
        self.assertEqual(p["risks"], ["exit"])
        self.assertIsNone(p["forecast"])
        self.assertIn("subset_risk", p["blockers"])

    def test_third_complementary_corner_justifies_a_third_slider(self):
        route = course(single(1, X), single(2, Y, 2), single(3, Z))
        route["corners"].append({"no": 3})
        route["plans"][2]["benefits"] = [3]
        plan = recommend(route, [], noise_ms=100)["plans"][0]
        self.assertEqual(len(plan["settings"]), 3)
        self.assertIsNone(plan["forecast"])
        self.assertTrue(all(s["status"] == "faster" for s in plan["singles"]))
        noisy = recommend(route, [], noise_ms=151)["plans"][0]
        self.assertTrue(all(s["status"] == "unclear" for s in noisy["singles"]))
        self.assertTrue(all(s["delta_ms"]["median"] == -300 for s in noisy["singles"]))

    def test_limit_generation_without_discarding_measured_combinations(self):
        singles = [single(i, setting("slider" + str(i))) for i in range(1, 18)]
        measured = record(1, relative=0)
        r = recommend(course(*singles), [measured])
        self.assertEqual(len(r["plans"]), MAX_PROBES + 1)
        self.assertEqual(r["plans"][-1]["ids"], ["1"])
        self.assertEqual(r, recommend(course(*reversed(singles)), [measured]))


class JointHistory(TestCase):
    def test_louder_current_controls_only_downgrade(self):
        row = record(1, delta=-650, relative=-550)
        result = row["result"]
        result["groups"] = [
            {
                "arms": [0, 1, 3, 2, 0],
                "times_ms": [15000, 14900, 14350, 14900, 15000],
                "vs_best_ms": -550,
            }
            for _ in range(3)
        ]
        result["interactions"][0].update(status="synergy", delta_ms=stat(-450))
        original = deepcopy(row)

        def joint(noise):
            return recommend(course(), [row], noise_ms=noise)["plans"][0]

        self.assertEqual(joint(100)["interactions"][0]["status"], "synergy")
        self.assertEqual(joint(150)["interactions"][0]["status"], "unclear")
        self.assertEqual(joint(275)["action"], "confirm")
        self.assertIn("subset_noise", joint(276)["blockers"])
        self.assertIn("lap_noise", joint(326)["blockers"])
        self.assertIsNone(joint(326)["forecast"])
        self.assertEqual(row, original)
        result["arms"][0]["risks"] = ["other"]
        result["interactions"][0]["status"] = "antagonism"
        self.assertIn("antagonism", joint(500)["blockers"])
        self.assertIn("subset_risk", joint(500)["blockers"])

    def test_original_order_dose_and_independent_recording_identity(self):
        one, two = record(1), record(2, (Y, X), delta=-1000)
        other = record(3, (X, setting("arb_rear", 31, 29)))
        rows = [one, two, two, other]
        original = deepcopy(rows)
        r = recommend(course(), rows)
        self.assertEqual(r, recommend(course(), reversed(rows)))
        self.assertEqual(original, rows)
        self.assertEqual(len(r["plans"]), 2)
        p = r["plans"][0]
        self.assertEqual((p["n"], p["batches"], p["ids"]), (6, 2, ["2", "1"]))
        self.assertEqual(p["action"], "confirm")
        self.assertEqual(p["delta_ms"], {"n": 6, "median": -950, "low": -1020, "high": -880})
        self.assertEqual(p["forecast"], freeze(r, [Y, X]))
        self.assertIsNone(freeze(r, [X, setting("arb_rear", 30, 28)]))
        self.assertEqual(r, json.loads(json.dumps(r)))

    def test_three_way_contrast_uses_each_rotated_block_and_eight_times_live_noise(self):
        row = record(1, (X, Y, Z), delta=-1100, relative=-900)
        result = row["result"]
        order = schedule(3)
        result["groups"] = []
        for start in range(0, len(order), 9):
            arms = order[start : start + 9]
            result["groups"].append(
                {
                    "arms": arms,
                    "times_ms": [15000 - 100 * mask.bit_count() - 800 * (mask == 7) for mask in arms],
                    "vs_best_ms": -900,
                }
            )
        result["interactions"][-1].update(status="synergy", delta_ms=stat(-800))
        plan = recommend(course(), [row], noise_ms=101)["plans"][0]
        self.assertEqual(plan["action"], "confirm")
        contrast = plan["interactions"][-1]
        self.assertEqual(
            (contrast["mask"], contrast["required_ms"], contrast["status"]), (7, 808, "unclear")
        )
        result["groups"].pop()
        self.assertIsNone(recommend(course(), [row], noise_ms=101)["selected"])

    def test_previously_slower_single_is_not_ignored_in_a_different_proposal(self):
        past = record(1, (X, Z))
        past["result"]["arms"][0]["losses"] = 1
        pair = course(single(1, X), single(2, Y))
        r = recommend(pair, [past])
        self.assertIsNone(r["selected"])
        self.assertEqual(len(r["plans"]), 2)
        self.assertTrue(all("component_loss" in p["blockers"] for p in r["plans"]))
        past["enabled"] = False
        self.assertEqual(recommend(pair, [past]), recommend(pair, []))

    def test_rejected_and_underpowered_records_cannot_seed_a_forecast(self):
        bad = record(1)
        bad["result"]["eligible"] = False
        self.assertIsNone(check({"n": 1}, bad["result"]))
        records = [bad, record(2, blocks=2), record(3, (X, X))]
        self.assertEqual(recommend(course(), records)["plans"], [])

    def test_best_simpler_setting_and_unstable_or_worse_batches(self):
        p = first(record(1, relative=-100))
        self.assertEqual(p["action"], "hold")
        self.assertIn("subset_noise", p["blockers"])
        self.assertEqual(p["vs_best_ms"]["median"], -100)
        self.assertIsNone(p["forecast"])
        p = first(record(1), record(2, delta=250, relative=550))
        self.assertEqual(p["action"], "restore")
        self.assertIn("inconsistent", p["blockers"])
        self.assertIn("lap_loss", p["blockers"])
        self.assertIn("subset_loss", p["blockers"])
        self.assertEqual(p["n"], 6)
        self.assertIsNone(p["forecast"])

    def test_threshold_is_inclusive_but_cannot_hide_a_loss_or_missing_turn(self):
        one = record(1, blocks=4)
        one["result"].update(wins=3, better=3)
        self.assertEqual(first(one)["action"], "confirm")
        one["result"]["wins"] = 2
        self.assertIn("lap_noise", first(one)["blockers"])
        one["result"].update(wins=3, worse=1)
        self.assertEqual(first(one)["action"], "restore")
        one["result"]["worse"] = 0
        one["result"]["arms"][-1]["corners"].pop()
        p = first(one)
        self.assertEqual(p["unknown"], [2])
        self.assertIn("coverage", p["blockers"])
        self.assertIsNone(p["forecast"])

    def test_three_slider_masks_remap_without_turning_an_arm_into_a_batch(self):
        triple = record(1, (Y, Z, X))
        # Local mask 3 was YZ. Canonical order XYZ uses 6 for this pair.
        interaction = triple["result"]["interactions"][0]
        interaction.update(status="synergy", delta_ms=stat(-600))
        p = first(triple)
        self.assertEqual(p["action"], "confirm")
        pair = next(x for x in p["interactions"] if x["mask"] == 6)
        self.assertEqual(pair["status"], "synergy")
        self.assertEqual(pair["delta_ms"]["median"], -600)
        self.assertEqual(pair["corners"][0]["metrics"]["rear_pp"]["status"], "synergy")
        self.assertEqual(p["n"], 3)
        pair_plan = recommend(course(single(1, Y), single(2, Z)), [triple])["plans"][1]
        self.assertEqual(pair_plan["action"], "probe")
        self.assertIsNone(pair_plan["forecast"])
        self.assertEqual(pair_plan["interactions"][0]["mask"], 3)
        self.assertEqual(pair_plan["interactions"][0]["status"], "synergy")

    def test_antagonism_even_when_overall_faster_and_prior_risk_in_larger_experiment(self):
        one, two = record(1), record(2)
        one["result"]["interactions"][0].update(status="antagonism", delta_ms=stat(500))
        two["result"]["interactions"][0].update(status="synergy", delta_ms=stat(-500), required_ms=450)
        p = first(one, two)
        self.assertEqual(p["interactions"][0]["status"], "mixed")
        self.assertIsNone(p["interactions"][0]["required_ms"])
        self.assertIn("antagonism", p["blockers"])
        self.assertIsNone(p["forecast"])
        larger = record(3, (Z, X, Y))
        larger["result"]["arms"][5].update(costs=[2], risks=["travel"])
        r = recommend(course(), [larger, record(4)])
        self.assertIsNone(r["selected"])
        self.assertEqual(len(r["plans"]), 2)
        for q in r["plans"]:
            self.assertEqual((q["subset_costs"] if len(q["settings"]) == 3 else q["costs"]), [2])
            self.assertEqual(q["risks"], ["travel"])
            self.assertIsNone(q["forecast"])

    def test_calibration_uses_only_frozen_forecasts_once_per_batch(self):
        one = record(1)
        r = recommend(course(), [one])
        prior = freeze(r, [X, Y])
        r["plans"][0]["forecast"]["delta_ms"]["median"] = 0
        self.assertEqual(prior["delta_ms"]["median"], -900)
        two = record(2, delta=-750, blocks=5, forecast=prior)
        check2 = check(prior, two["result"])
        self.assertEqual(check2["error_ms"], 150)
        self.assertFalse(check2["in_range"])
        self.assertIsNone(check(None, one["result"]))
        p = first(one, two, two)
        self.assertEqual(p["n"], 8)
        self.assertEqual(p["calibration"]["n"], 1)
        self.assertEqual(p["calibration"]["mae_ms"], 150)
        self.assertEqual(p["calibration"]["last"], check2)
        self.assertEqual(p["delta_ms"]["median"], -825)
        self.assertEqual(p["forecast"]["delta_ms"], {"n": 8, "low": -975, "high": -675, "median": -825})
        # A more consistent competitor can outrank a larger apparent gain.
        competitor = record(3, (X, Z), delta=-780)
        self.assertEqual(first(one, two, competitor)["ids"], ["3"])

    def test_optimistic_forecast_stops_and_recalibrates_after_clean_repeat(self):
        one = record(1)
        prior = freeze(recommend(course(), [one]), [X, Y])
        two = record(2, delta=-500, forecast=prior)
        p = first(one, two)
        self.assertIn("calibration", p["blockers"])
        self.assertIsNone(p["forecast"])
        self.assertEqual(p["delta_ms"]["median"], -700)
        three = record(3, delta=-850)
        p = first(one, two, three)
        self.assertEqual(p["action"], "confirm")
        self.assertEqual(p["calibration"]["n"], 1)
        self.assertEqual(p["forecast"]["delta_ms"]["median"], -850)
