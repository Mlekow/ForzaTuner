"""Synthetic packet recording to local REST responses and SQLite notes."""

import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from src.api import recordings, server
from src.db import aa, database
from src.telemetry.recording import Recorder
from src.tuning.replay import open_replay
from tests.test_replay import lap_packet


class AAEndpoints(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(database, "DB_PATH", folder / "aa.db"))
        await database.init_db()
        self.raw = self.enterContext(
            patch.object(recordings, "recorder", Recorder(folder / "raw", queue_size=15000))
        )
        self.addCleanup(self.raw.stop)
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test")
        )

    def capture(self, count=12, change=None, invalid=False):
        self.key = self.raw.start()["id"]
        self.path = f"/api/recordings/{self.key}"
        for t in range(0, 15000 * count, 25):
            packet = bytearray(lap_packet(t))
            if change:
                change(packet, *divmod(t, 15000))
            self.raw.receive(bytes(packet))
            self.raw.mark_run("f" * 32)
        if invalid:
            self.raw.receive(b"bad")
        self.assertEqual(self.raw.stop()["dropped"], 0)

    async def query(self, target=0, confirmed=False, **edit):
        url = self.path + ("/aa/label" if edit else "/aa")
        response = await self.client.post(url, json={"target": target, "confirmed": confirmed, **edit})
        self.assertEqual(response.status_code, 200, response.text[:200])
        return response.json()

    async def test_file_to_report_labels_reopen_and_clear(self):
        self.capture()
        raw = self.raw.recording_path(self.key)
        before = raw.read_bytes()
        timeline = (await self.client.post(self.path + "/index", json={})).json()
        self.assertEqual(timeline["aa_targets"]["selected"], 0)
        r = await self.query()
        self.assertEqual(r["blockers"], ["unconfirmed"])
        self.assertEqual((r["qualified"], r["count"], r["diagnosis"]["dominant"]), (6, 12, 6))
        self.assertFalse(any("run" in v for v in r["visits"]))
        self.assertAlmostEqual(r["metrics"]["gate_ms"]["center"], 3200, delta=1)
        self.assertEqual(r["metrics"]["gate_ms"]["median_abs"], 0)
        self.assertEqual(aa.labels(self.key), {})
        visit_id = r["visits"][2]["visit_id"]
        with patch.object(recordings, "discover_visits", side_effect=AssertionError("cache miss")):
            self.assertTrue((await self.query(confirmed=True))["ready"])
            r = await self.query(
                confirmed=True,
                visit_id=visit_id,
                label={"kind": "loose", "note": "<driver>", "severity": 4},
            )
        self.assertFalse(r["ready"])
        self.assertIn("driver_conflict", r["blockers"])
        self.assertEqual(r["qualified"], 6)
        recordings._discover.cache_clear()
        r = await self.query(18)
        self.assertFalse(r["confirmed"])
        self.assertEqual(r["visits"][2]["label"]["note"], "<driver>")
        r = await self.query(18, True, visit_id=visit_id, label={"kind": "uncertain", "disturbed": True})
        self.assertEqual(r["qualified"], 5)
        self.assertEqual(r["visits"][2]["reasons"], ["manual"])
        self.assertEqual(r["visits"][3]["status"], "withheld")
        self.assertEqual(r["pairs"][2]["first"], 5)
        r = await self.query(0, True, visit_id=visit_id, label=None)
        self.assertTrue(r["ready"])
        self.assertEqual(aa.labels(self.key), {})
        self.assertEqual(raw.read_bytes(), before)
        self.assertEqual(await database.list_trials(), [])
        with sqlite3.connect(database.DB_PATH) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM response_bends").fetchone()[0], 0)
        db.close()

    async def test_reject_foreign_target_or_fabricated_data(self):
        self.capture(2)
        r = await self.query()
        key = r["visits"][0]["visit_id"]
        self.assertIn("short", r["blockers"])
        for fields in (
            {"target": True},
            {"target": 999},
            {"target": 0, "visits": []},
            {"target": 0, "confirmed": "false"},
        ):
            self.assertEqual((await self.client.post(self.path + "/aa", json=fields)).status_code, 422)
        for target, label in (
            (1, {"kind": "normal"}),
            (0, {"kind": "push", "severity": 6}),
            (0, {"kind": "normal", "ready": True}),
        ):
            fields = {"target": target, "visit_id": key, "label": label}
            self.assertEqual(
                (await self.client.post(self.path + "/aa/label", json=fields)).status_code, 422
            )
        self.assertEqual(aa.labels(self.key), {})
        replay = open_replay(self.raw, self.key)
        self.assertEqual(sum(1 for _ in replay.iter_frames(0, 0, 50000)), 1200)

    async def test_invalid_and_recovered_files_cannot_approve(self):
        self.capture(invalid=True)
        r = await self.query(confirmed=True)
        self.assertEqual(r["capture"]["invalid"], 1)
        self.assertIn("integrity", r["blockers"])
        self.raw.recording_path(self.key).with_suffix(".fh6raw.json").unlink()
        r = await self.query(confirmed=True)
        self.assertTrue(r["capture"]["recovered"])
        self.assertEqual(r["qualified"], 0)
        self.assertIn("integrity", r["blockers"])
        fields = {"target": 0, "visit_id": r["visits"][0]["visit_id"], "label": {"kind": "normal"}}
        self.assertEqual((await self.client.post(self.path + "/aa/label", json=fields)).status_code, 409)

    async def test_late_pin_missed_and_split_passages(self):
        def change(packet, lap, t):
            if lap == 1:
                struct.pack_into("<f", packet, 252, struct.unpack_from("<f", packet, 252)[0] + 2)
            if (lap == 2 and t == 3725) or (lap == 3 and t < 6000):
                struct.pack_into("<f", packet, 20, 0)

        self.capture(5, change)
        replay = open_replay(self.raw, self.key)
        s = replay.segments[0]
        ref = {"corner": replay.bends[-2][1], "car": s.car, "run_id": s.run_id, "demo": False}
        index = (await self.client.post(self.path + "/index", json={"reference": ref})).json()
        self.assertEqual(index["aa_targets"]["basis"], "pin")
        self.assertEqual(index["aa_targets"]["selected"], len(replay.bends) - 2)
        r = await self.query(index["aa_targets"]["selected"])
        self.assertEqual(r["count"], 5)
        self.assertEqual(r["pairs"][-1]["status"], "pending")
        split, missed = r["visits"][2:4]
        self.assertEqual(split["label_scope"], "passage")
        self.assertIn("split", split["reasons"])
        self.assertEqual(missed["label_scope"], "template")
        self.assertIn("missed", missed["reasons"])
        for v in (split, missed):
            await self.query(
                index["aa_targets"]["selected"],
                visit_id=v["visit_id"],
                label={"kind": "uncertain", "note": "check"},
            )
        alt = await self.query(2)
        self.assertEqual(alt["visits"][2]["label"]["note"], "check")
        self.assertIsNone(alt["visits"][3]["label"])

    async def test_live_verdict_refresh_without_learning(self):
        self.capture()
        self.assertTrue((await self.query(confirmed=True))["ready"])
        with patch.object(
            recordings.baselines, "lookup", return_value={(12400, 15600): {"status": "pending"}}
        ):
            r = await self.query(confirmed=True)
            self.assertIn("baseline", r["blockers"])
            self.assertTrue(r["visits"][0]["baseline_veto"])
        self.assertTrue((await self.query(confirmed=True))["ready"])
