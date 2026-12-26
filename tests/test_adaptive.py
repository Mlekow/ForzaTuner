"""Synthetic, controlled decisions only. No synthetic prior counts as a duel."""

from copy import deepcopy
from unittest import TestCase

from src.tuning.adaptive import plan

X = {"parameter": "arb_front", "before": 30.0, "after": 29.0}
Y = {"parameter": "arb_rear", "before": 24.0, "after": 25.0}
Z = {"parameter": "caster", "before": 5.5, "after": 5.8}


def origin(settings):
    return [s["before"] for s in settings]


class Search:
    def __init__(self, settings=(X, Y), prior=(), budget=100, noise_ms=100, target_ms=100):
        self.settings = settings
        self.prior = prior
        self.rounds = []
        self.options = {"budget": budget, "noise_ms": noise_ms, "target_ms": target_ms}

    def next(self, **kwargs):
        return plan(self.settings, self.prior, self.rounds, **{**self.options, **kwargs})

    def run(self, delta, *, drift=0, incumbent=None, **kwargs):
        p = self.next()
        assert p["status"] == "run", p
        inc = p["best_delta_ms"] if incumbent is None else incumbent
        times = [15000 + {0: 0, 1: inc, 2: delta}[m] for m in p["order"]]
        times[0] -= drift
        times[-1] += drift
        result = {
            "eligible": True,
            "times_ms": times,
            "delta_ms": delta,
            "incumbent_ms": inc,
            "margin_ms": delta - inc,
            "costs": [],
            "risks": [],
            "incumbent_costs": [],
            "incumbent_risks": [],
        }
        self.rounds.append(
            {
                "id": str(len(self.rounds)),
                "order": p["order"],
                "candidate": p["candidate"],
                "incumbent": p["best"],
                "result": {**result, **kwargs},
            }
        )
        return self.next()

    def promote(self, delta=-400):
        for _ in range(3):
            p = self.run(delta)
        return p


class DuelDecisions(TestCase):
    def test_new_point_requires_three_independent_wins(self):
        s = Search()
        initial = s.next()
        self.assertEqual(initial["order"], [0, 2, 0])
        self.assertEqual(initial["candidate"], [29, 25])
        self.assertEqual((initial["laps"], initial["min_laps"], initial["max_laps"]), (3, 9, 12))
        for i, n in enumerate((-600, -450), 1):
            p = s.run(n)
            self.assertEqual(p["best"], origin(s.settings))
            self.assertEqual(p["candidate"], initial["candidate"])
            self.assertEqual(p["reason"], "repeat")
            self.assertEqual((p["groups"], p["wins"], p["min_laps"]), (i, i, 9 - 3 * i))
        p = s.run(-500)
        self.assertEqual(
            (p["best"], p["best_delta_ms"], p["best_range_ms"]), ([29, 25], -500, [-600, -450])
        )
        self.assertEqual((p["last"], p["best_wins"], p["best_groups"]), ("promote", 3, 3))
        self.assertEqual(
            (p["order"], p["spent"], p["min_laps"], p["max_laps"]), ([0, 1, 2, 0], 9, 12, 16)
        )
        self.assertEqual(p["candidate"], [29.5, 25])
        p = s.run(-700)
        self.assertEqual((p["order"], p["wins"]), ([0, 2, 1, 0], 1))
        p = s.run(-700)
        self.assertEqual(p["order"], [0, 1, 2, 0])
        p = s.run(-700)
        self.assertEqual((p["best_delta_ms"], p["best"], p["spent"]), (-700, [29.5, 25], 21))

    def test_one_miss_requires_four_groups_two_end_early(self):
        s = Search()
        # Beats the mean by 200, but only the slower A lap by the required amount.
        p = s.run(-200, drift=10)
        self.assertEqual((p["last"], p["reason"], p["wins"]), ("unclear", "tiebreak", 0))
        self.assertEqual((p["min_laps"], p["max_laps"]), (9, 9))
        for _ in range(2):
            p = s.run(-200)
        self.assertEqual((p["wins"], p["groups"], p["min_laps"]), (2, 3, 3))
        p = s.run(-201)
        self.assertEqual((p["best_groups"], p["best_wins"], p["spent"]), (4, 3, 12))
        s = Search()
        s.run(-195)
        p = s.run(-199)
        self.assertEqual((p["last"], p["groups"], p["reason"]), ("futile", 0, "refine"))
        self.assertEqual(p["candidate"], [29.5, 24.5])

    def test_clear_losses_or_incident_retire_even_after_wins(self):
        for kwargs in ({"costs": [1]}, {"risks": ["travel"]}):
            s = Search()
            s.run(-900)
            s.run(-900)
            p = s.run(-1000, **kwargs)
            self.assertEqual((p["best"], p["last"], p["wins"]), ([30, 24], "cost", 0))
            self.assertNotEqual(p["candidate"], [29, 25])
        s = Search(target_ms=1000)
        p = s.run(200)
        self.assertEqual((p["required_ms"], p["last"], p["spent"]), (1000, "loss", 3))
        self.assertEqual(p["candidate"], [29, 24])
        p = s.run(-200, risks=["travel"])
        self.assertEqual(p["candidate"], [30, 25])

    def test_noise_target_and_incumbent_are_independent_limits(self):
        for noise, target in ((110, 20), (80, 220)):
            s = Search(noise_ms=noise, target_ms=target)
            self.assertEqual(s.run(-219.99)["wins"], 0)
            self.assertEqual(s.run(-220)["wins"], 1)
        s = Search()
        s.promote()
        self.assertEqual(s.run(-599.99)["wins"], 0)
        p = s.run(-200)
        self.assertEqual(p["last"], "loss")
        self.assertEqual(p["best"], [29, 25])

    def test_incumbent_drift_or_cost_pauses_and_retracts_recommendation(self):
        for kwargs in (
            {"incumbent": -199},
            {"incumbent": 10},
            {"incumbent_costs": [2]},
            {"incumbent_risks": ["exit"]},
        ):
            s = Search()
            s.promote()
            p = s.run(-1000, **kwargs)
            self.assertEqual((p["status"], p["reason"]), ("pause", "incumbent"))
            self.assertEqual((p["best"], p["candidate"], p["laps"]), ([30, 24], None, 0))
            self.assertEqual(p["best_groups"], 0)

    def test_budget_excludes_abandoned_laps_from_votes_but_not_cost(self):
        s = Search(budget=11)
        preview = s.next()
        self.assertEqual((preview["min_laps"], preview["max_laps"], preview["full_laps"]), (9, 9, 12))
        p = s.next(spent_extra=3)
        self.assertEqual((p["reason"], p["needed_laps"], p["spent"]), ("budget", 9, 3))
        self.assertEqual((p["candidate"], p["order"], p["laps"]), (None, [], 0))
        p = s.run(-20)
        self.assertEqual((p["reason"], p["remaining"], p["needed_laps"]), ("budget", 8, 9))
        s = Search(budget=22)
        s.promote()
        p = s.next(spent_extra=2)
        self.assertEqual((p["reason"], p["best"], p["needed_laps"]), ("budget", [29, 25], 12))
        self.assertEqual((p["spent"], p["remaining"]), (11, 11))
        self.assertEqual(s.next(spent_extra=30)["remaining"], 0)

    def test_bad_readings_reuse_wrong_order_or_rejected_result_cannot_promote(self):
        for k, v in (
            ("candidate", [29, 24]),
            ("incumbent", [30, 25]),
            ("order", [2, 0, 0]),
            ("id", "0"),
            ("result", {"eligible": False}),
        ):
            s = Search()
            s.promote()
            s.rounds[-1][k] = v
            p = s.next()
            self.assertEqual((p["reason"], p["status"]), ("history", "pause"))
            self.assertEqual(p["best"], [30, 24])


class Selection(TestCase):
    def test_exact_prior_nomination_keeps_current_doses_and_has_no_vote(self):
        seed = {"action": "confirm", "settings": [Y, {**X, "after": 29.25}], "forecast": {"n": 50}}
        prior = [
            {"action": "confirm", "settings": [{**X, "before": 31}, Y]},
            {"action": "confirm", "settings": [{**X, "after": 28.99}, Y]},
            {"action": "confirm", "settings": [X, Y, Z]},
            {"action": "probe", "settings": [Y]},
            seed,
        ]
        snapshot = deepcopy(prior)
        s = Search(prior=prior)
        p = s.next()
        self.assertEqual((p["reason"], p["candidate"]), ("history_seed", [29.25, 25]))
        self.assertEqual((p["best"], p["wins"], p["spent"]), ([30, 24], 0, 0))
        s.promote()
        old = deepcopy(s.rounds)
        self.assertEqual(s.next(), s.next())
        self.assertEqual((s.rounds, prior), (old, snapshot))

    def test_blocked_joint_does_not_resurface_and_risky_single_vetoes_supersets(self):
        for pair in (
            {"action": "restore"},
            {"action": "hold"},
            {"action": "probe", "blockers": ["stale"]},
            {"action": "confirm", "risks": ["other"]},
        ):
            prior = [dict(settings=[X, Y], **pair), {"settings": [Y], "action": "probe"}]
            p = Search(prior=prior).next()
            self.assertEqual(p["candidate"], [30, 25])
        for source in (
            {"settings": [X], "action": "hold"},
            {"settings": [X, Y], "action": "probe", "singles": [{"setting": X, "blocked": True}]},
        ):
            s = Search(prior=[{"action": "probe", "settings": [X, Y]}, source])
            for _ in range(3):
                p = s.next()
                if p["status"] == "run":
                    self.assertNotEqual(p["candidate"][0], 29)
                    s.run(1000)
        s = Search(settings=[{**X, "after": 29.99}, {**Y, "after": 24.01}])
        s.prior = [{"settings": [a], "action": "restore"} for a in s.settings]
        self.assertEqual(s.next()["reason"], "blocked")

    def test_harmful_joint_with_known_safe_single_switches_to_it(self):
        prior = [{"action": "probe", "settings": [X, Y], "singles": [{"setting": Y, "benefits": [2]}]}]
        p = Search(prior=prior).run(-700, costs=[1])
        self.assertEqual((p["reason"], p["candidate"]), ("history_seed", [30, 25]))

    def test_three_axis_quantization_crosses_zero_in_both_directions(self):
        s = Search(
            settings=[
                {"parameter": "camber_front", "before": 0.1, "after": -0.2},
                {"parameter": "diff_accel_rear", "before": 41, "after": 46},
                Z,
            ]
        )
        self.assertEqual(s.next()["candidate"], [-0.2, 46, 5.8])
        s.run(-100)
        p = s.run(-90)
        self.assertEqual(p["candidate"], [0, 43, 5.6])
        self.assertEqual(s.promote()["best"], [0, 43, 5.6])

    def test_finite_plateau_and_small_grid_exhaustion(self):
        s = Search()
        for i in range(3):
            p = s.run(400)
        self.assertEqual((p["status"], p["reason"], p["spent"]), ("stop", "plateau", 9))
        s = Search(settings=[{**X, "after": 29.99}, {**Y, "after": 24.01}])
        s.promote()
        s.run(400)
        p = s.run(400)
        self.assertEqual((p["status"], p["reason"], p["best"]), ("stop", "exhausted", [29.99, 24.01]))

    def test_a_flat_diagonal_frees_the_budget_to_test_both_axes(self):
        s = Search()
        tried = []
        for _ in range(3):
            tried.append(s.next()["candidate"])
            s.run(0)
            p = s.run(0)
        self.assertEqual(tried, [[29, 25], [29, 24], [30, 25]])
        self.assertEqual((p["reason"], p["best"]), ("plateau", [30, 24]))

    def test_promising_but_weak_improvement_only_halves_once(self):
        s = Search()
        s.run(-100)
        self.assertEqual(s.run(-100)["candidate"], [29.5, 24.5])
        s.run(-50)
        self.assertEqual(s.run(-50)["candidate"], [29, 24])

    def test_invalid_ranges_or_targets_fail_closed(self):
        for changes in (
            [X],
            [X, X],
            [X, {**Y, "after": 24}],
            [X, {**Y, "after": 24.005}],
            [X, {**Y, "after": 100}],
        ):
            with self.assertRaises(ValueError):
                Search(settings=changes).next()
        for kwargs in (
            {"noise_ms": 0},
            {"target_ms": float("nan")},
            {"budget": -1},
            {"spent_extra": True},
        ):
            with self.assertRaises(ValueError):
                Search().next(**kwargs)
