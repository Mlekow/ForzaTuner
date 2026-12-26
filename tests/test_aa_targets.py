"""Synthetic route templates only. No recorded telemetry or tuning outcomes."""

from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from src.tuning.aa_targets import MAX_SUGGESTIONS, suggest_targets
from src.tuning.matching import geometry_match
from tests.test_matching import visit


def replay(*rows):
    return SimpleNamespace(
        segments=[
            SimpleNamespace(run_id=r["run_id"], car=r["car"], start_ms=0, end_ms=2**32 - 1) for r in rows
        ],
        bends=[(i, r["corner"]) for i, r in enumerate(rows)],
    )


def route(*offsets):
    return [visit(1000 + i * 5000, offset=y) for i, y in enumerate(offsets)]


class AATargetTests(TestCase):
    def test_frequency_and_original_indices_ignore_results(self):
        rows = route(20, 0, 20, 10, 0, 10, 20, 20)
        rows[0]["corner"]["complete"] = False
        data = replay(*rows)
        before = deepcopy(data)
        result = suggest_targets(data)
        self.assertEqual(data, before)
        self.assertEqual(result["basis"], "frequency")
        self.assertEqual(result["selected"], 2)
        self.assertEqual(result["eligible"], list(range(1, 8)))
        self.assertEqual(
            result["targets"],
            [
                {"index": 2, "count": 3},
                {"index": 1, "count": 2},
                {"index": 3, "count": 2},
            ],
        )
        for i, row in enumerate(rows):
            row["corner"].update(entry_kmh=200 - i, loss_ms={"front": i * 50}, bias="oversteer")
        self.assertEqual(suggest_targets(data), result)

    def test_pin_preserves_index_and_counts_before_it(self):
        rows = route(*([0] * 13 + [20] * 12))
        pin = {**deepcopy(rows[-1]), "index": 0}
        result = suggest_targets(replay(*rows), pin)
        self.assertEqual((result["selected"], result["basis"]), (24, "pin"))
        self.assertEqual(result["targets"], [{"index": 0, "count": 13}, {"index": 24, "count": 12}])
        self.assertEqual(suggest_targets(replay(*rows), rows[0])["selected"], 0)

    def test_external_pin_selects_closest_actual_visit_without_adding_a_pass(self):
        rows = route(12, 12, 12, 0.004, 0.001)
        pin = dict(visit(90000, run_id="another"), recorded_us=99999)
        result = suggest_targets(replay(*rows), pin)
        self.assertEqual((result["selected"], result["basis"]), (4, "pin"))
        self.assertEqual(result["targets"], [{"index": 0, "count": 3}, {"index": 4, "count": 2}])
        for bad in (
            dict(pin, demo=True),
            dict(pin, source="sample"),
            dict(pin, run_id="replay-1"),
            dict(pin, car={**pin["car"], "ordinal": 101}),
            dict(pin, corner=None),
            visit(offset=30),
            {},
        ):
            with self.subTest(pin=bad):
                fallback = suggest_targets(replay(*rows), bad)
                self.assertEqual((fallback["selected"], fallback["basis"]), (0, "frequency"))

    def test_identity_and_direction_partitions(self):
        rows = route(*([0] * 8))
        for i, (k, v) in enumerate(
            [("ordinal", 101), ("pi", 800), ("class", "A"), ("drivetrain", "AWD")], 1
        ):
            rows[i]["car"][k] = v
        rows[5]["corner"]["direction"] = "left"
        rows[6]["run_id"] = "replay-recovered"
        rows[7].update(run_id="different-session", car={**rows[7]["car"], "name": "unknown"})
        result = suggest_targets(replay(*rows))
        self.assertEqual(result["targets"], [{"index": 0, "count": 2}])
        self.assertEqual(result["eligible"], list(range(8)))

    def test_strict_geometry_not_transitive_and_hash_boundary_is_inclusive(self):
        rows = route(-0.5, 4.5, 9.5)
        result = suggest_targets(replay(*rows))
        self.assertEqual(result["targets"], [{"index": 0, "count": 2}, {"index": 2, "count": 2}])
        self.assertEqual(suggest_targets(replay(*rows), rows[1])["targets"], [{"index": 1, "count": 3}])
        rows = route(0, 0, 0, 0)
        rows[1]["corner"]["profile"]["points"][4][0] += 5.001
        rows[2]["corner"]["profile"]["length_m"] = 35.99
        self.assertEqual(suggest_targets(replay(*rows))["targets"], [{"index": 0, "count": 2}])

    def test_unusable_rows_have_no_automatic_or_manual_target(self):
        rows = route(*([0] * 13))
        rows[0]["car"].pop("drivetrain")
        rows[1]["car"]["ordinal"] = 0
        rows[2]["car"]["pi"] = True
        rows[3]["car"]["class"] = "?"
        rows[4]["corner"]["clean"] = False
        rows[5]["corner"]["complete"] = False
        rows[6]["corner"]["profile"]["resolved"] = False
        rows[7]["corner"]["profile"]["points"].pop()
        rows[8]["corner"]["profile"]["points"][0][0] = float("nan")
        points = rows[9]["corner"]["profile"]["points"]
        points[2] = points[0]
        rows[10]["corner"]["end_ms"] = 1
        rows[11]["run_id"] = "sample-1"
        rows[12]["run_id"] = ""
        invalid = replay(*rows)
        invalid.bends.extend([(-1, visit()["corner"]), (len(rows), visit()["corner"])])
        for data in (invalid, replay()):
            self.assertEqual(
                suggest_targets(data), {"basis": "none", "selected": None, "targets": [], "eligible": []}
            )

    def test_bad_positions_or_times_cannot_select_a_template(self):
        for points in (None, "bad", [[1, 2]] * 5, [[1, 2, None]] * 5, [[1, 2, 2**129]] * 5):
            bad = visit()
            bad["corner"]["profile"]["points"] = points
            self.assertEqual(suggest_targets(replay(bad))["eligible"], [])
            self.assertEqual(suggest_targets(replay(visit()), bad)["basis"], "frequency")
        for start, end in ((True, 300), (1, 1), (-1, 0), (1, 60002), (2**32 - 1, 2**32)):
            bad = visit()
            bad["corner"].update(start_ms=start, end_ms=end)
            self.assertEqual(suggest_targets(replay(bad))["eligible"], [])
        data = replay(visit(0), visit(0), visit(0))
        data.segments[0].start_ms = 1
        data.segments[1].end_ms = 1999
        self.assertEqual(suggest_targets(data)["eligible"], [2])

    def test_shortlist_is_bounded_without_losing_manual_choices_or_pin(self):
        locations = [10 * i for i in range(MAX_SUGGESTIONS + 1)]
        rows = route(*locations, *locations, -20)
        data = replay(*rows)
        result = suggest_targets(data, rows[-1])
        self.assertEqual(len(result["targets"]), MAX_SUGGESTIONS)
        self.assertEqual(result["targets"][-1], {"index": len(rows) - 1, "count": 1})
        self.assertEqual(result["eligible"], list(range(len(rows))))
        self.assertEqual(
            suggest_targets(replay(*route(*locations)))["targets"], [{"index": 0, "count": 1}]
        )

    def test_long_route_does_not_compare_all_pairs(self):
        rows = route(*range(0, 5000, 10), *([0] * 500))
        # Distinct routes through the same middle landmark should stay cheap.
        for row in rows:
            row["corner"]["profile"]["points"][2][1] = 0
        with patch("src.tuning.aa_targets.geometry_match", wraps=geometry_match) as compare:
            result = suggest_targets(replay(*rows))
        self.assertEqual(result["targets"], [{"index": 0, "count": 501}])
        self.assertLess(compare.call_count, 4 * len(rows))
