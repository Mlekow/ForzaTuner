"""Two synthetic raw files through the A/B/A HTTP API. No real game data or permanent database."""

import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from src.api import recordings, server
from src.db import aa, baselines, database
from src.telemetry.recording import Recorder
from tests.aba_packets import aba_packet

ROOT = "/api/recordings"
PLAN = {"target": 0, "parameter": "arb_front", "before": 30, "after": 29, "confirmed": True}


class ValidationAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(database, "DB_PATH", folder / "test.db"))
        await database.init_db()
        local = Recorder(folder / "raw", queue_size=15000)
        self.raw = self.enterContext(patch.object(recordings, "recorder", local))
        self.addCleanup(self.raw.stop)
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test")
        )

    async def post(self, path, payload, status=200):
        response = await self.client.post(path, json=payload)
        self.assertEqual(response.status_code, status, response.text[:300])
        return response.json()

    def feed(self, lap, variant="a", *, start=0, end=15000, run="f" * 32):
        for t in range(start, end, 25):
            self.raw.receive(aba_packet(lap * 15000 + t, variant))
            self.raw.mark_run(run)

    async def baseline(self, count=12, *, noisy=False):
        recording_id = self.raw.start()["id"]
        self.base = f"{ROOT}/{recording_id}"
        for lap in range(count):
            await asyncio.to_thread(self.feed, lap, "noisy_a" if noisy and lap == 5 else "a")
        self.assertEqual(self.raw.stop()["dropped"], 0)

    async def start(self):
        trial = await self.post(self.base + "/aba/start", PLAN)
        self.key = trial["id"]
        self.trial = f"{ROOT}/{self.key}"
        self.url = self.trial + "/aba"
        return trial

    async def advance(self, i):
        return await self.post(self.url + "/next", {"expected": i, "value": 29 if i % 3 == 1 else 30})

    async def stop(self):
        result = await self.post(ROOT, {"action": "stop", "id": self.key})
        self.assertEqual(result["dropped"], 0)

    async def record_stages(self, variants, *, corrupt=False):
        await self.start()
        for i, variant in enumerate(variants):
            if i:
                await self.advance(i)
            await asyncio.to_thread(self.feed, 12 + i, variant)
        if corrupt:
            self.raw.receive(b"truncated")
        await self.stop()
        return await self.post(self.url, {"confirmed": True})

    async def collect(self, *variants):
        return await self.record_stages(variant for middle in variants for variant in ("a", middle, "a"))

    async def test_readiness_and_single_change_are_enforced_before_recording(self):
        await self.baseline(11)
        await self.post(self.base + "/aba/start", PLAN, 409)
        await self.baseline()
        for change in (
            {"before": 29},
            {"after": 29.001},
            {"after": False},
            {"parameter": "diff_accel_front"},
            {"confirmed": False},
            {"target": True},
            {"metrics": {"target_pp": -30}},
        ):
            await self.post(self.base + "/aba/start", {**PLAN, **change}, 422)
        self.assertFalse(self.raw.status()["active"])
        await self.post(self.base + "/aba", {"confirmed": True}, 422)

    async def test_stage_changes_require_fresh_state_and_actual_values(self):
        await self.baseline()
        state = await self.start()
        self.assertEqual(state["validation"]["markers"], [{"arm": "a", "ns": 0, "value": 30}])
        await self.post(self.base + "/aba/start", PLAN, 409)
        previous = baselines.status()
        await self.post("/api/learning", {"label": "changed", "enabled": False}, 409)
        self.assertEqual(previous, baselines.status())
        step = {"expected": 1, "value": 29}
        await self.post(self.url + "/next", step, 409)  # no packet in A
        self.feed(12)
        await self.post(self.base + "/aba/next", step, 409)
        await self.post(self.url + "/next", {**step, "value": 28}, 422)
        await self.post(self.url + "/next", {**step, "ns": 1}, 422)
        await self.advance(1)
        await self.post(self.url + "/next", step, 409)  # stale double-click
        self.feed(13, "b")
        await self.post(self.url + "/next", {"expected": 2, "value": 29}, 422)
        baselines.configure("alternate", True)
        await self.post(self.url + "/next", {"expected": 2, "value": 30}, 409)
        await self.stop()
        await self.post(self.url + "/next", {"expected": 2, "value": 30}, 409)
        r = await self.post(self.url, {"confirmed": True})
        self.assertEqual(r["decision"], "hold")
        self.assertIn("incomplete", r["blockers"])
        self.assertIsNone(r["setting"]["restored"])
        self.assertEqual(r["qualified"], 0)

    async def test_three_repeats_are_counted_once_and_replay_is_read_only(self):
        await self.baseline()
        report = await self.collect("b", "silent", "b")
        self.assertEqual(report["decision"], "keep_b", report["blockers"])
        self.assertEqual((report["qualified"], report["wins"]), (3, 3))
        self.assertEqual(report["metrics"]["target_pp"]["median"], -39.06)
        self.assertEqual(report["metrics"]["q_pct"]["n"], 3)
        self.assertEqual(report["noise"]["target_pp"]["n"], 6)
        self.assertEqual([s["arm"] for s in report["stages"]], ["a", "b", "restored"] * 3)
        self.assertEqual([s["count"] for s in report["stages"]], [1] * 9)
        self.assertTrue(all("grid" not in v and "run" not in v for v in report["visits"]))
        raw = self.raw.recording_path(self.key)
        original = raw.read_bytes()
        unconfirmed = await self.post(self.url, {})
        self.assertIn("unconfirmed", unconfirmed["blockers"])
        self.assertEqual(unconfirmed["qualified"], 0)
        await self.post(self.url, {"confirmed": True, "metrics": {}}, 422)
        await self.post(self.trial + "/aa", {"target": 0, "confirmed": True}, 422)
        await self.post(self.url + "/start", PLAN, 422)
        playback = await self.client.get(self.trial + "/review?offset_ms=15000")
        self.assertEqual(playback.status_code, 200)
        self.assertEqual(playback.json()["source"], "replay")
        self.assertEqual(report, await self.post(self.url, {"confirmed": True}))
        self.assertEqual(raw.read_bytes(), original)
        self.assertEqual(await database.list_trials(), [])
        self.assertEqual(aa.labels(self.key), {})
        with closing(sqlite3.connect(database.DB_PATH)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM response_bends").fetchone()[0], 0)

    async def test_cost_or_no_improvement_keeps_original_and_driver_mismatch_blocks(self):
        await self.baseline()
        cost = await self.collect("b", "cost", "b")
        self.assertEqual(cost["decision"], "restore_a")
        self.assertIn("other", cost["risks"])
        self.assertEqual(cost["groups"][1]["metrics"]["other_pp"], 12.5)
        self.assertEqual(cost["qualified"], 3)
        neutral = await self.collect("a", "a", "a")
        self.assertEqual(neutral["decision"], "restore_a")
        self.assertEqual(neutral["metrics"]["target_pp"]["median"], 0)
        shifted = await self.collect("b", "shifted", "b")
        self.assertEqual(shifted["decision"], "hold")
        self.assertIn("input_steer", shifted["groups"][1]["reasons"])
        self.assertEqual(shifted["metrics"]["target_pp"]["n"], 2)

    async def test_local_notes_preserve_slots_and_baseline_is_rechecked(self):
        await self.baseline()
        report = await self.collect("b", "b", "b")
        payload = {"confirmed": True, "visit_id": report["visits"][4]["visit_id"]}
        endpoint = self.url + "/label"
        await self.post(endpoint, {**payload, "visit_id": "unknown", "label": None}, 422)
        label = {"kind": "uncertain", "disturbed": True, "note": "driver error"}
        manual = await self.post(endpoint, {**payload, "label": label})
        self.assertEqual(manual["decision"], "hold")
        self.assertEqual(manual["visits"][4]["reasons"], ["manual"])
        self.assertEqual(manual["groups"][2]["first"], 7)
        self.assertEqual(manual["qualified"], 2)
        again = await self.post(self.url, {"confirmed": True})
        self.assertEqual(again["visits"][4]["label"]["note"], label["note"])
        cleared = await self.post(endpoint, {**payload, "label": None})
        self.assertEqual(cleared["decision"], "keep_b")
        before = await self.post(self.base + "/aa", {"target": 0})
        await self.post(
            self.base + "/aa/label",
            {"target": 0, "visit_id": before["visits"][0]["visit_id"], "label": {"kind": "loose"}},
        )
        stale = await self.post(self.url, {"confirmed": True})
        self.assertFalse(stale["baseline"]["ready"])
        self.assertIn("baseline", stale["blockers"])
        self.assertEqual(stale["qualified"], 0)
        # Removing an A/A outlier *after* seeing B may leave enough eligible
        # pairs but must never let that changed population approve the trial.
        await self.post(
            self.base + "/aa/label",
            {
                "target": 0,
                "visit_id": before["visits"][0]["visit_id"],
                "label": {"kind": "uncertain", "disturbed": True},
            },
        )
        changed = await self.post(self.url, {"confirmed": True})
        self.assertTrue(changed["baseline"]["ready"])
        self.assertEqual(changed["baseline"]["qualified"], 5)
        self.assertIn("baseline_changed", changed["blockers"])
        self.assertEqual(changed["decision"], "hold")
        self.assertEqual(changed["qualified"], 0)

    async def test_same_marginal_change_needs_to_clear_the_observed_aa_noise(self):
        await self.baseline()
        steady = await self.collect("marginal", "marginal", "marginal")
        self.assertEqual(steady["decision"], "keep_b")
        await self.baseline(noisy=True)
        noisy = await self.collect("marginal", "marginal", "marginal")
        for report in (steady, noisy):
            self.assertEqual(report["metrics"]["target_pp"]["median"], -6.25)
            self.assertEqual(report["qualified"], 3)
        self.assertEqual(noisy["noise"]["target_pp"]["max_abs"], 3.9)
        self.assertGreater(noisy["minimum_pp"], 6.25)
        self.assertEqual(noisy["wins"], 0)
        self.assertEqual(noisy["decision"], "restore_a")
        self.assertIn("no_effect", noisy["blockers"])

    async def test_extra_and_missing_visits_cannot_cancel_out(self):
        await self.baseline()
        await self.start()
        self.feed(12)
        self.feed(13)
        await self.advance(1)
        self.feed(14, "b", end=1500)  # no target passage
        await self.advance(2)
        self.feed(15)
        await self.stop()
        r = await self.post(self.url, {"confirmed": True})
        self.assertEqual(r["observed"], 3)
        self.assertEqual([s["count"] for s in r["stages"]], [2, 0, 1])
        self.assertEqual(len(r["stages"][0]["passages"]), 2)
        self.assertIsNone(r["visits"][1]["visit_id"])
        self.assertIn("counts", r["blockers"])
        self.assertEqual(r["qualified"], 0)

    async def test_mark_inside_bend_does_not_transfer_the_pass(self):
        await self.baseline()
        await self.start()
        self.feed(12, end=4000)
        await self.advance(1)
        self.feed(12, start=4000)
        self.feed(13, "b")
        await self.advance(2)
        self.feed(14)
        await self.stop()
        r = await self.post(self.url, {"confirmed": True})
        self.assertIn("marker", r["blockers"])
        self.assertEqual([s["count"] for s in r["stages"]], [1, 1, 1])
        self.assertEqual(r["visits"][0]["arm"], "a")
        self.assertEqual(r["qualified"], 0)

    async def test_reusing_a_baseline_pass_in_a_different_file_blocks_evidence(self):
        await self.baseline()
        for run in ("f" * 32, "e" * 32):
            await self.start()
            for i, variant in enumerate(("a", "b", "a")):
                if i:
                    await self.advance(i)
                self.feed(i, variant, run=run)
            await self.stop()
            result = await self.post(self.url, {"confirmed": True})
            self.assertIn("duplicate", result["blockers"])
            self.assertEqual("overlap" in result["blockers"], run == "f" * 32)
            self.assertEqual(result["qualified"], 0)

    async def test_bad_packet_blocks_otherwise_complete_validation(self):
        await self.baseline()
        result = await self.record_stages(("a", "b", "a") * 3, corrupt=True)
        self.assertEqual(result["capture"]["invalid"], 1)
        self.assertIn("integrity", result["blockers"])
        self.assertEqual(result["qualified"], 0)
        self.assertEqual(result["decision"], "hold")

    async def test_stopping_on_later_b_does_not_claim_previous_restore(self):
        await self.baseline()
        result = await self.record_stages(("a", "b", "a") * 3 + ("a", "b"))
        self.assertEqual(result["stages"][-1]["arm"], "b")
        self.assertIsNone(result["setting"]["restored"])
        self.assertIn("incomplete", result["blockers"])
        self.assertEqual(result["decision"], "hold")
