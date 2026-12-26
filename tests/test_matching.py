"""Spatial selection tests. Synthetic coordinates only."""

from copy import deepcopy
from unittest import TestCase

from src.tuning.corners import compare_runs
from src.tuning.matching import geometry_match, match_bends
from tests.test_review import run


def visit(start=1000, *, run_id="session", offset=0.0):
    points = [[0, offset, 0], [1, offset, 10], [4, offset, 20], [10, offset, 28], [18, offset, 34]]
    return {
        "run_id": run_id,
        "demo": False,
        "car": {"ordinal": 100, "pi": 810, "class": "S1", "drivetrain": "RWD"},
        "corner": {
            "direction": "right",
            "clean": True,
            "complete": True,
            "start_ms": start,
            "end_ms": start + 2000,
            "profile": {"resolved": True, "length_m": 40.0, "points": points},
        },
    }


class SpatialMatchTests(TestCase):
    def test_newest_visit_preserves_original_index_and_ignores_performance(self):
        a, latest = visit(), visit(9000, offset=4)
        latest["corner"].update(entry_kmh=20, min_kmh=10, loss_ms={"front": 1000})
        candidates = [visit(12000, offset=12), latest, visit(5000), a]
        original = deepcopy(candidates)
        result = match_bends(a, candidates)
        self.assertEqual(candidates, original)
        self.assertEqual(result["reason"], "matched")
        self.assertEqual(result["selected"], 1)
        self.assertEqual([m["index"] for m in result["matches"]], [1, 2])
        self.assertEqual(result["matches"][0]["distances_m"], [4] * 5)
        self.assertEqual(result["matches"][0]["max_m"], 4)
        self.assertEqual(result["matches"][0]["length_ratio"], 1)
        self.assertEqual([m["reasons"] for m in result["rejected"]], [["line"], ["overlap"]])

    def test_distance_stations_include_height_and_use_unrounded_gates(self):
        a, b = visit(), visit(5000, offset=5)
        b["corner"]["profile"]["length_m"] = 36
        self.assertEqual(match_bends(a, [b])["selected"], 0)
        b["corner"]["profile"]["points"][3][0] += 0.1
        b["corner"]["profile"]["length_m"] -= 0.01
        result = match_bends(a, [b])
        self.assertIsNone(result["selected"])
        self.assertEqual(result["rejected"][0]["reasons"], ["line", "length"])

    def test_path_quality_and_incomplete_windows(self):
        a = visit()
        values = [
            ("clean", False, "disturbed"),
            ("complete", False, "partial"),
            ("direction", "left", "direction"),
            ("profile", None, "profile"),
        ]
        for name, value, code in values:
            with self.subTest(name=name):
                b = visit(5000)
                b["corner"][name] = value
                self.assertEqual(match_bends(a, [b])["rejected"][0]["reasons"], [code])
                expected = "none" if name == "direction" else "reference"
                self.assertEqual(match_bends(b, [a])["reason"], expected)

    def test_corrupt_or_degenerate_landmarks(self):
        for name, value, code in [
            ("resolved", False, "profile"),
            ("length_m", 0, "profile"),
            ("length_m", float("inf"), "profile"),
            ("points", [[1, 2]] * 5, "profile"),
            ("points", [[1, 2, float("nan")]] * 5, "profile"),
            ("points", [[1, 2, 3]] * 4, "profile"),
            ("points", [[0, 0, 0]] * 5, "path"),
        ]:
            with self.subTest(name=name, code=code):
                a = visit()["corner"]
                a["profile"][name] = value
                self.assertEqual(geometry_match(a, a)["reasons"], [code])

    def test_reverse_even_when_within_radius(self):
        a, b = visit(), visit(5000)
        points = [[0, 0, z] for z in (0, 1, 2, 3, 5)]
        a["corner"]["profile"].update(points=points, length_m=5)
        b["corner"]["profile"].update(points=points[::-1], length_m=5)
        self.assertEqual(match_bends(a, [b])["rejected"][0]["reasons"], ["path"])

    def test_separate_demo_recovered_files_and_car_identity(self):
        a = visit()
        for changes in ({"demo": True}, {"source": "sample"}, {"run_id": "replay-123"}):
            b = {**visit(5000), **changes}
            self.assertEqual(match_bends(a, [b])["rejected"][0]["reasons"], ["source"])
        for key in a["car"]:
            b = visit(5000)
            b["car"].pop(key)
            self.assertEqual(match_bends(a, [b])["rejected"][0]["reasons"], ["car"])
        b = visit(5000)
        b.update(source="replay")
        b["car"].update(name="Renamed")
        self.assertEqual(match_bends(a, [b])["selected"], 0)

    def test_same_session_order_and_new_session_clock(self):
        a = visit(10000)
        candidates = [visit(), visit(8000), visit(10000), visit(12000), visit(0, run_id="other")]
        result = match_bends(a, candidates)
        self.assertEqual(result["selected"], 4)
        self.assertEqual(
            [r["reasons"] for r in result["rejected"]],
            [["order"], ["overlap"], ["overlap"], ["overlap"]],
        )
        self.assertEqual(match_bends(a, [])["reason"], "none")
        self.assertEqual(match_bends(a, [a])["reason"], "none")

    def test_conflicting_detections_are_never_independent_visits(self):
        candidates = [visit(5000), visit(9000), visit(9500), visit(11499)]
        result = match_bends(visit(), candidates)
        self.assertEqual(result["reason"], "ambiguous")
        self.assertIsNone(result["selected"])
        self.assertEqual([r["index"] for r in result["matches"]], [0])
        self.assertTrue(all("ambiguous" in r["reasons"] for r in result["rejected"]))
        candidates.append(visit(14000))
        self.assertEqual(match_bends(visit(), candidates)["selected"], 4)

    def test_position_match_does_not_override_driver_or_speed_checks(self):
        a, b = run("a"), run("b")
        b["corner"]["profile"]["approach"]["brake"] = 0
        self.assertEqual(match_bends(a, [run("b", 1), b])["selected"], 1)
        self.assertIn("approach", compare_runs(a, b)["attribution"]["flags"])
        b["corner"]["entry_kmh"] /= 2
        self.assertEqual(match_bends(a, [b])["selected"], 0)
        self.assertIn("speed", compare_runs(a, b)["reasons"])
