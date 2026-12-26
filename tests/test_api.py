"""Exercise the actual routes and an isolated SQLite file, without a game or fixed port."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

import httpx

from src.api import server
from src.db import database
from src.mcp import server as mcp
from src.telemetry import packet
from src.telemetry.store import TelemetryStore
from src.tuning.review import sample_window
from tests.test_review import run


class ApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(folder) / "test.db"))
        self.store = self.enterContext(patch.object(server, "store", TelemetryStore()))
        await database.init_db()
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test")
        )

    async def test_offline_assets(self):
        page = (await self.client.get("/")).text
        self.assertNotIn('src="https://', page)
        for file in (
            "charts",
            "websocket",
            "i18n",
            "dashboard",
            "calculator",
            "review",
            "experiment",
            "input-chart",
            "motion",
        ):
            path = "/static/js/" + file + ".js"
            self.assertIn(path, page)
            self.assertEqual((await self.client.get(path)).status_code, 200)
        css = (await self.client.get("/static/css/style.css")).text
        self.assertIn(".hud {", css)
        self.assertIn("/static/css/motion.css", page)
        self.assertIn(".motion-panel", (await self.client.get("/static/css/motion.css")).text)
        self.assertNotIn("<!doctype", css.lower())

    async def test_car_name_write_on_temp_file(self):
        path = database.DB_PATH.parent / "cars.json"
        with patch.object(packet, "CAR_DB_PATH", str(path)), patch.object(packet, "CAR_DB", {}):
            for name in ("Test Car", ""):
                r = await self.client.post("/api/cars", json={"ordinal": "42", "name": name})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(packet.CAR_DB.get("42", ""), name)
                self.assertEqual("Test Car" in path.read_text(), bool(name))

    async def test_service_waiting_and_demo_isolation(self):
        for variant in ("a", "b", "c", "a2"):
            data = (await self.client.get("/api/tune/review?sample=" + variant)).json()
            self.assertFalse(data["connected"])
            self.assertEqual(data["source"], "sample")
            self.assertEqual(len(data["corners"]), 2)
            self.assertLessEqual(len(data["trace"]), 361)
        for url in ("/api/tune/analyze", "/api/tune/diagnose", "/api/tune/review"):
            r = (await self.client.get(url)).json()
            self.assertEqual(r["source"], "empty")
            self.assertIsNone(r["overall_score"])
        self.assertEqual((await self.client.get("/api/trials")).json(), [])
        self.assertEqual((await self.client.get("/api/telemetry/summary")).json()["sample_count"], 0)

    async def test_snapshot_labels_and_summary(self):
        for f in sample_window("a").frames:
            self.store.update(f)
        result = (await self.client.get("/api/telemetry/summary")).json()
        self.assertEqual(result["sample_count"], 601)
        self.assertEqual(result["duration_seconds"], 15)
        self.assertTrue(result["connected"])
        self.assertIn("slip_normalized", result)
        self.store.update(type(f)())
        current = (await self.client.get("/api/telemetry")).json()
        self.assertIsNone(current["data"])
        report = (await self.client.get("/api/tune/diagnose")).json()
        self.assertFalse(report["connected"])
        self.assertEqual(report["source"], "last_run")
        self.assertEqual(report["run_id"], result["run_id"])
        self.assertEqual(report["corners"][0]["loss_ms"]["front"], 1750)

    async def test_input_validation(self):
        for seconds in ("-1", "nan", "inf", "301"):
            r = await self.client.get("/api/tune/review?seconds=" + seconds)
            self.assertEqual(r.status_code, 422)
        pair = {"a": run("a"), "b": run("b")}
        pair["a"]["corner"]["duration_ms"] = 0
        self.assertEqual((await self.client.post("/api/tune/compare", json=pair)).status_code, 422)
        spec = {"weight_lbs": 3000, "weight_dist_front": 56, "power_hp": 500, "drivetrain": "AWD"}
        self.assertEqual((await self.client.post("/api/tune/calculate", json=spec)).status_code, 422)
        self.assertIn("error", mcp.calculate_baseline_tune(**spec))

    async def test_drive_specific_calculator_and_backwards_compatibility(self):
        for drive in ("FWD", "RWD", "AWD"):
            spec = {"weight_lbs": 3000, "weight_dist_front": 0.56, "power_hp": 500, "drivetrain": drive}
            data = (await self.client.post("/api/tune/calculate", json=spec)).json()
            self.assertEqual(data, mcp.calculate_baseline_tune(**spec))
            self.assertEqual(data["alignment"]["toe_rear"], 0)
            diff = data["differential"]
            self.assertIn("accel_lock_pct", diff)
            if drive == "AWD":
                self.assertEqual(diff["center_rear_pct"], 65)
                self.assertNotEqual(diff["front_accel_pct"], diff["rear_accel_pct"])
                self.assertEqual(diff["rear_accel_pct"], diff["accel_lock_pct"])
            else:
                self.assertNotIn("center_rear_pct", diff)
            row = await self.client.post(
                "/api/tunes",
                json={"name": "Baseline", "car_name": "Test car", "tune_data": data, "specs_data": spec},
            )
            detail = await mcp.get_tune_detail(row.json()["id"])
            self.assertEqual(detail["tune_data"], data)

    async def test_trials_checked_and_read_by_mcp(self):
        pair = {"a": run("a"), "b": run("b")}
        resp = await self.client.post("/api/tune/compare", json=pair)
        self.assertTrue(resp.json()["comparable"])
        pair["change"] = "ARB 30 → 29"
        self.assertEqual((await self.client.post("/api/trials", json=pair)).status_code, 422)
        for key in ("a", "b"):
            pair[key].update(demo=False, run_id="test-" + key)
        pair["b"]["car"]["pi"] -= 1
        self.assertEqual((await self.client.post("/api/trials", json=pair)).status_code, 422)
        pair["b"]["car"]["pi"] += 1
        self.assertEqual((await self.client.post("/api/trials", json=pair)).status_code, 201)
        (trial,) = (await self.client.get("/api/trials")).json()
        self.assertEqual(trial["change_note"], pair["change"])
        self.assertEqual(trial["evidence"]["delta"]["front_pp"], -39.1)
        self.assertEqual((await mcp.get_tuning_trials(3482))["trials"], [trial])
        self.assertEqual((await mcp.get_tuning_trials(15))["trials"], [])
        self.assertEqual(await database.list_tunes(), [])

    async def test_mcp_connection_errors_are_not_perfect_scores(self):
        with patch("urllib.request.urlopen", side_effect=URLError("offline")):
            self.assertEqual(mcp.get_live_telemetry()["source"], "unavailable")
            self.assertIsNone(mcp.get_handling_diagnosis()["overall_score"])
            self.assertIsNone(mcp.analyze_handling()["overall_score"])
            self.assertFalse(mcp.telemetry_summary()["connected"])
