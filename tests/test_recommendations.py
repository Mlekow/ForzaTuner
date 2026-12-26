"""Synthetic effect records for dose ranking and out-of-sample calibration."""

import json
from copy import deepcopy
from unittest import TestCase

from src.tuning.effects import demo_effects
from src.tuning.recommendations import check_batch, freeze, rank
from tests.test_effects import row, setting


def batch(i, changes=(-10, -10, -10), *, forecast=None, speeds=None, **kwargs):
    rows = []
    for j, value in enumerate(changes):
        r = row(f"{i}:{j}", value, **kwargs)
        r.update(batch=str(i), completed=i * 100 + j, forecast=forecast)
        obs = r["observation"]
        obs.update(vs_a_pp=value, vs_restored_pp=value)
        obs["metrics"].update(gate_ms=-10 * j, exit_kmh=speeds[j] if speeds else 0)
        rows.append(r)
    return rows


def estimate(rows, minimum=5):
    return rank(rows, "front", "wet", minimum)


class Recommendations(TestCase):
    def test_exact_endpoints_no_demo_no_extrapolation(self):
        self.assertIsNone(estimate([]))
        self.assertIsNone(freeze(demo_effects(), setting()))
        rows = batch(1) + batch(2, after=28) + batch(3, before=31) + batch(4, parameter="arb_rear")
        history = estimate(rows)
        self.assertEqual(len(history["groups"]), 4)
        self.assertTrue(all(g["n"] == 3 for g in history["groups"]))
        self.assertIsNone(freeze(history, setting(before=31, after=28)))
        self.assertIsNone(freeze(history, setting(parameter="arb_rear", after=28)))
        self.assertIsNone(freeze(history, setting(after=29.01)))
        prediction = freeze(history, setting())
        self.assertEqual(prediction["n"], 3)
        history["groups"][0]["metrics"]["target_pp"]["median"] = -70
        self.assertEqual(prediction["target_pp"], -10)
        self.assertEqual(json.loads(json.dumps(prediction)), prediction)

    def test_noise_must_be_beaten_against_both_controls_without_promoting_any_prior_loss(self):
        rows = batch(1, (-8, -8, -8))
        obs = rows[0]["observation"]
        obs.update(vs_a_pp=-7.5, vs_restored_pp=-8.5)
        before = deepcopy(rows)
        self.assertEqual(estimate(rows, 7.5)["status"], "recommend")
        g = estimate(rows, 7.6)["groups"][0]
        self.assertEqual(g["wins"], 2)
        self.assertIn("noise", g["blockers"])
        self.assertEqual(g["status"], "hold")
        self.assertEqual(rows, before)
        obs["win"] = False
        self.assertEqual(estimate(rows, 4)["status"], "hold")

    def test_rounded_display_cannot_turn_subthreshold_gain_into_a_win(self):
        rows = batch(1, (-8, -8, -8))
        rows[0]["observation"].update(min_gain_pp=7.4999, vs_a_pp=-7.50, vs_restored_pp=-8.5)
        self.assertEqual(estimate(rows, 7.5)["groups"][0]["wins"], 2)
        self.assertEqual(estimate(rows, 7.5)["status"], "hold")

    def test_manual_midpoint_drift_and_missing_values(self):
        rows = [row(i, -8) for i in range(3)]
        self.assertEqual(estimate(rows)["status"], "recommend")
        self.assertIsNone(estimate(rows)["groups"][0]["metrics"]["gate_ms"])
        self.assertEqual(estimate(rows, 6)["status"], "hold")
        for r in rows:
            r["observation"]["drift_pp"] = 4
        self.assertEqual(estimate(rows, 6)["status"], "recommend")
        self.assertEqual(estimate(rows, 6.1)["status"], "hold")
        rows[1]["observation"]["metrics"]["beta_deg"] = None
        self.assertEqual(estimate(rows)["status"], "learning")
        rows += batch(1)
        g = estimate(rows)["groups"][0]
        self.assertEqual((g["n"], g["guided"], g["wins"]), (6, 3, 5))
        self.assertEqual(g["metrics"]["gate_ms"], {"n": 3, "low": -20, "high": 0, "median": -10})

    def test_latest_failed_batch_cannot_hide_among_earlier_wins(self):
        rows = batch(1) + batch(2) + batch(3)
        failed = batch(4, (0, 0, 0))
        result = estimate(failed + rows)
        g = result["groups"][0]
        self.assertEqual((g["n"], g["wins"]), (12, 9))
        self.assertIn("batch", g["blockers"])
        self.assertEqual(result["status"], "hold")
        self.assertIsNone(freeze(result, setting()))
        self.assertEqual(estimate(rows + failed + batch(5))["status"], "recommend")
        self.assertEqual(estimate(batch(1)[:2] + batch(2))["status"], "learning")

    def test_any_cost_vetoes_one_dose_even_after_successful_retests(self):
        rows = batch(1, (-19, -19, -19), risks=["slower", "driver"]) + batch(2, (-21, -21, -21))
        result = estimate(rows + batch(3, after=28))
        first, held = result["groups"]
        self.assertEqual(first["after"], 28)
        self.assertEqual(held["status"], "hold")
        self.assertIn("risk", held["blockers"])
        self.assertEqual(held["risks"], {"slower": 3, "driver": 3})
        self.assertIsNone(freeze(result, setting()))

    def test_ranking_discounts_unstable_gain_and_is_order_independent(self):
        rows = batch(1, (-17, -13, -9)) + batch(2, (-11, -11, -11), parameter="pressure_front")
        result = estimate(rows)
        self.assertEqual(result, estimate(reversed(rows)))
        best, next_best = result["groups"]
        self.assertEqual((best["parameter"], best["score"]), ("pressure_front", 11))
        self.assertEqual((next_best["spread_pp"], next_best["score"]), (4, 9))
        self.assertEqual(next_best["status"], "recommend")
        very_noisy = estimate(batch(1, (-11, -7, -4, -5)))
        self.assertIn("calibration", very_noisy["groups"][0]["blockers"])

    def test_prediction_checked_once_per_guided_recording_not_per_triplet(self):
        rows = batch(1, (-10, -12, -14), speeds=[1, 2, 3])
        prior = freeze(estimate(rows), setting())
        self.assertIsNone(check_batch(None, {}))
        self.assertIsNone(check_batch(prior, {"target_pp": {"median": None}}))
        rows += batch(2, (-8, -8, -9, -8), forecast=prior, speeds=[1, 2, 0, 1])
        g = estimate(rows)["groups"][0]
        self.assertEqual(g["calibration"]["n"], 1)
        self.assertEqual(g["calibration"]["last"]["error_pp"], 4)
        self.assertEqual(g["calibration"]["last"]["error_kmh"], -1)
        self.assertFalse(g["calibration"]["last"]["in_range"])
        self.assertEqual(g["score"], 5.538)
        prior2 = freeze(estimate(rows), setting())
        self.assertEqual(prior2["n"], 7)
        rows += batch(3, (-12, -11, -10), forecast=prior2, speeds=[2, 1, 2])
        g = estimate(rows)["groups"][0]
        cal = g["calibration"]
        self.assertEqual((g["batches"], cal["n"], cal["in_range"]), (3, 2, 1))
        self.assertEqual((cal["mae_pp"], cal["bias_pp"], cal["mae_kmh"]), (3, 1, 1))
        self.assertEqual(cal["last"]["n"], 7)
        g = estimate(rows + batch(4, after=28))["groups"][0]
        self.assertEqual((g["after"], g["calibration"]["n"]), (28, 0))
        self.assertIsNone(g["calibration"]["mae_pp"])

    def test_new_gain_can_pass_noise_but_still_fail_the_forecast(self):
        rows = batch(1, (-25, -25, -25))
        prior = freeze(estimate(rows), setting())
        rows += batch(2, (-8, -8, -8), forecast=prior)
        g = estimate(rows)["groups"][0]
        self.assertEqual((g["n"], g["wins"]), (6, 6))
        self.assertEqual(g["status"], "hold")
        self.assertIn("calibration", g["blockers"])
        self.assertEqual(g["calibration"]["bias_pp"], 17)

    def test_large_error_discount_recovers_without_rewriting_history(self):
        rows = batch(1, (-25, -25, -25))
        prior = freeze(estimate(rows), setting())
        rows += batch(2, (-8, -8, -8), forecast=prior)
        self.assertEqual(estimate(rows)["status"], "hold")
        rows += batch(3, (-8, -8, -8))
        g = estimate(rows)["groups"][0]
        self.assertEqual(g["status"], "recommend")
        self.assertEqual(g["calibration"]["mae_pp"], 17)
        self.assertEqual(g["score"], 2.56)
        self.assertEqual(estimate(batch(4, (0, 0, 0)))["groups"][0]["score"], 0)
        self.assertEqual(estimate(batch(5, (4, 5, 6)))["groups"][0]["score"], 0)

    def test_missing_mismatched_or_inconsistent_prior_never_counts_as_a_forecast(self):
        old = batch(1)
        prior = freeze(estimate(old), setting())
        fresh = batch(2, forecast=prior)
        fresh[0]["forecast"] = None
        rows = old + fresh + batch(3, forecast=prior, after=28)
        for g in estimate(rows)["groups"]:
            self.assertEqual(g["calibration"]["n"], 0)
            self.assertIsNone(g["calibration"]["last"])
