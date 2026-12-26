"""Controlled passes, driver confounders and the optional return to baseline."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import httpx

from src.api import server
from src.db import database
from src.mcp import server as mcp
from src.tuning.corners import compare_experiment, compare_runs
from tests.test_review import run


def experiment():
    return {"a": run("a"), "b": run("b"), "restored": run("a2"), "intent": "setup"}


class AttributionTest(unittest.TestCase):
    def test_same_pedal_means_do_not_clear_a_shifted_brake_point(self):
        a, c = run("a"), run("c")
        pair = compare_runs(a, c, "setup")
        self.assertEqual(pair["delta"]["brake_pct"], 0)
        self.assertEqual(pair["delta"]["throttle_pct"], 0)
        self.assertLess(pair["delta"]["front_pp"], 0)
        assessment = pair["attribution"]
        self.assertFalse(assessment["matched"])
        self.assertEqual(assessment["status"], "inputs")
        brake = assessment["changes"][0]
        self.assertEqual((brake["channel"], brake["order"]), ("brake", "before"))
        self.assertEqual(compare_runs(a, c, "driver")["attribution"]["status"], "driver")

    def test_signed_steering_at_onset_and_later_gear_change(self):
        a, b = run("a"), run("a2")
        profile = b["corner"]["profile"]
        profile["steer"][5] = -profile["steer"][5]
        profile["gear"][-2:] = [2, 2]
        evidence = compare_runs(a, b, "repeat")["attribution"]
        self.assertEqual(evidence["status"], "inputs")
        self.assertEqual(
            [(c["channel"], c["order"]) for c in evidence["changes"]],
            [("steer", "overlap"), ("gear", "after")],
        )

    def test_change_between_two_onsets_is_not_called_a_correction(self):
        a, b = run("a"), run("a2")
        b["corner"]["event"]["distance_pct"] = 70
        b["corner"]["profile"]["steer"][8] = -50
        check = compare_runs(a, b, "setup")["attribution"]
        self.assertEqual(check["changes"][0]["order"], "between")
        self.assertFalse(check["matched"])

    def test_small_entry_or_line_change_keeps_deltas_but_blocks_setup(self):
        a, b = run("a"), run("a2")
        b["corner"]["entry_kmh"] += 3
        b["corner"]["profile"]["points"][1][0] += 6
        pair = compare_runs(a, b, "repeat")
        self.assertTrue(pair["comparable"])
        self.assertEqual(pair["attribution"]["status"], "conditions")
        self.assertCountEqual(pair["attribution"]["flags"], ["entry", "line"])

    def test_close_landmarks_in_reverse_order_do_not_match(self):
        a, b = run("a"), run("b")
        path = [[0, 0, 0], [8, 0, 0], [16, 0, 0]]
        a["corner"]["path"], b["corner"]["path"] = path, path[::-1]
        self.assertIn("path", compare_runs(a, b)["reasons"])

    def test_only_an_unchanged_repeat_with_similar_onset_unlocks_arb(self):
        a, b = run("a"), run("a2")
        for intent, expected in [
            ("unknown", "unknown"),
            ("setup", "revert"),
            ("driver", "variable"),
            ("repeat", "front_arb"),
        ]:
            self.assertEqual(compare_runs(a, b, intent)["attribution"]["status"], expected)
        for item in (a, b):
            corner = item["corner"]
            corner["event"]["axis"] = "rear"
            corner["loss_ms"]["rear"], corner["loss_ms"]["front"] = corner["loss_ms"]["front"], 0
        # A renamed axle must not reuse the original front response to unlock a rear bar.
        self.assertEqual(compare_runs(a, b, "repeat")["attribution"]["status"], "variable")
        b["corner"]["event"]["distance_pct"] += 15
        self.assertEqual(compare_runs(a, b, "repeat")["attribution"]["status"], "variable")

    def test_pre_corner_action_and_missing_approach(self):
        a, b = run("a"), run("a2")
        profile = b["corner"]["profile"]
        profile["approach"]["brake"] = 0.0
        decision = compare_runs(a, b, "repeat")["attribution"]
        self.assertFalse(decision["matched"])
        self.assertEqual(decision["flags"], ["approach"])
        profile.pop("approach")
        self.assertEqual(compare_runs(a, b, "repeat")["attribution"]["status"], "missing")

    def test_aba_late_slide_or_slower_baseline_is_drift(self):
        for change in ("late", "braking", "exit"):
            data = experiment()
            c = data["restored"]["corner"]
            if change == "late":
                c["event"]["distance_pct"] += 20
            elif change == "braking":
                c["test"] = "entry"
            else:
                c["exit_kmh"] -= 3
            self.assertEqual(compare_experiment(**data)["return_check"]["status"], "drift")

    def test_same_session_rejects_out_of_order_passes(self):
        data = experiment()
        restored = data["restored"]
        restored["run_id"] = data["b"]["run_id"]
        for key in ("start_ms", "end_ms"):
            restored["corner"][key] -= 5000
        self.assertEqual(compare_experiment(**data)["reasons"], ["order"])

    def test_aba_compares_b_to_both_baselines(self):
        data = experiment()
        check = compare_experiment(**data)["return_check"]
        self.assertEqual(check["status"], "candidate")
        self.assertEqual(check["shares_pct"], [54.7, 15.6, 53.1])
        self.assertEqual(check["change_pp"], -38.3)
        self.assertEqual(check["baseline_spread_pp"], 1.6)
        for arm, axis, ms, expected in [
            ("b", "front", 1725, "no_signal"),
            ("b", "front", 2200, "worse"),
            ("b", "rear", 250, "tradeoff"),
            ("b", "both", 250, "tradeoff"),
            ("restored", "front", 1100, "drift"),
        ]:
            with self.subTest(arm=arm, axis=axis, ms=ms):
                altered = deepcopy(data)
                altered[arm]["corner"]["loss_ms"][axis] = ms
                self.assertEqual(compare_experiment(**altered)["return_check"]["status"], expected)
        data["b"]["corner"]["exit_kmh"] -= 3
        self.assertEqual(compare_experiment(**data)["return_check"]["status"], "tradeoff")

    def test_aba_checks_both_pairs_with_restored_pass(self):
        data = experiment()
        data["restored"] = run("c")
        check = compare_experiment(**data)["return_check"]
        self.assertEqual((check["status"], check["mismatch"]), ("inputs", "aa"))
        data = experiment()
        data["b"]["corner"]["entry_kmh"] -= 2
        data["restored"]["corner"]["entry_kmh"] += 2
        check = compare_experiment(**data)["return_check"]
        self.assertEqual((check["status"], check["mismatch"]), ("conditions", "ba"))
        for key in ("a", "b"):
            data["restored"] = data[key]
            mismatch = compare_experiment(**data)
            self.assertFalse(mismatch["comparable"])
            self.assertTrue(mismatch["restored_mismatch"])
            self.assertIn("overlap", mismatch["reasons"])


class AttributionApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(folder) / "trials.db"))
        await database.init_db()
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test")
        )

    async def test_legacy_pin_returns_raw_deltas_only(self):
        a = run("a")
        for key in ("profile", "event", "test"):
            del a["corner"][key]
        pair = {"a": a, "b": run("a2"), "intent": "repeat"}
        result = (await self.client.post("/api/tune/compare", json=pair)).json()
        self.assertEqual(result["delta"]["front_pp"], -1.6)
        self.assertEqual(result["attribution"]["status"], "missing")
        self.assertFalse(result["attribution"]["matched"])

    async def test_restored_pass_and_input_schema(self):
        data = experiment()
        for path, value in [
            (("intent",), "repeat"),
            (("a", "corner", "profile", "brake"), [0] * 19),
            (("b", "corner", "profile", "steer", 0), -101),
            (("restored", "corner", "event", "offset_ms"), data["restored"]["corner"]["duration_ms"]),
            (("restored", "corner", "profile", "gear", 0), -1),
        ]:
            with self.subTest(path=path):
                payload = deepcopy(data)
                obj = payload
                for key in path[:-1]:
                    obj = obj[key]
                obj[path[-1]] = value
                response = await self.client.post("/api/tune/compare", json=payload)
                self.assertEqual(response.status_code, 422)

    async def test_journal_preserves_aba_profiles_and_recomputes_outcome_for_mcp(self):
        data = experiment()
        data.update(change="Front ARB 30 → 29 → 30", return_check={"status": "worse"})
        for key in ("a", "b"):
            data[key].update(demo=False, run_id="test-" + key)
        for demo in (True, False):
            data["restored"]["demo"] = demo
            self.assertEqual((await self.client.post("/api/trials", json=data)).status_code, 422)
        self.assertEqual(await database.list_trials(), [])
        data["restored"]["run_id"] = "test-a2"
        response = await self.client.post("/api/trials", json=data)
        self.assertEqual(response.status_code, 201)
        (trial,) = (await self.client.get("/api/trials")).json()
        self.assertEqual((await mcp.get_tuning_trials(data["a"]["car"]["ordinal"]))["trials"], [trial])
        evidence = trial["evidence"]
        self.assertEqual(evidence["return_check"]["status"], "candidate")
        self.assertEqual(evidence["intent"], "setup")
        for key in ("profile", "event"):
            self.assertEqual(evidence["restored"]["corner"][key], data["restored"]["corner"][key])
