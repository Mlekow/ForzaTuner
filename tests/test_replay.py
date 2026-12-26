"""Recording → spatial selection → replay. Synthetic bytes only, no live garage."""

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from src.api import recordings, server
from src.db import database
from src.telemetry.packet import parse_packet
from src.telemetry.recording import Recorder
from src.telemetry.store import TelemetryStore
from src.tuning.corners import compare_runs, find_corners
from src.tuning.matching import geometry_match
from src.tuning.replay import open_replay
from src.tuning.review import sample_packet
from tests.test_review import run


def lap_packet(ms):
    p = bytearray(sample_packet(ms % 15000))
    struct.pack_into("<I", p, 4, ms + 10000)
    struct.pack_into("<f", p, 308, ms / 1000)
    return bytes(p)


class Offline(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.recorder = Recorder(Path(folder), queue_size=10000)
        self.addCleanup(self.recorder.stop)

    def test_partial_start_and_duplicate_before_first_receipt(self):
        r = self.recorder
        key = r.start()["id"]
        r.receive(lap_packet(0))  # already seen by the UDP listener before Start
        r.receive(b"bad")
        for i in range(25, 15001, 25):
            r.receive(lap_packet(i))
            r.mark_run("visit")
        r.stop()
        view = open_replay(r, key)
        self.assertEqual((len(view.segments), view.invalid, view.ignored), (1, 1, 1))
        self.assertEqual(view.segments[0].run_id, "visit")
        clip = view.clip(0, 1, 15000)
        self.assertEqual(clip["replay"]["segment_start_ms"], 10025)
        self.assertEqual(clip["trace"][0]["timestamp_ms"], 10050)
        self.assertEqual(len(clip["trace"]), 599)
        self.assertEqual(len(view.bends), 2)
        self.assertFalse(view.clip(0, 3000, 5000)["corners"][0]["complete"])

    def test_index_and_anchors_preserve_live_boundaries_and_identity(self):
        r = self.recorder
        key = r.start()["id"]
        store = TelemetryStore()
        for t in range(0, 134001, 25):
            raw = lap_packet(t)
            r.receive(raw)
            rid = store.update(parse_packet(raw), payload=raw)
            r.mark_run(rid)
            if t == 66000:
                r.receive(raw)
        r.stop()
        stream = store.snapshot(180)
        indexed = open_replay(r, key)
        timeline = indexed.timeline()
        self.assertEqual(timeline["ignored"], 1)
        self.assertEqual(len(timeline["segments"]), 1)
        self.assertEqual(timeline["segments"][0]["run_id"], stream.run_id)
        turns = find_corners(stream.frames)
        self.assertGreater(len(turns), 10)
        for i, c in enumerate(turns):
            row = timeline["bends"][i]
            for k in ("direction", "start_ms", "end_ms", "clean", "complete"):
                self.assertEqual(c[k], row[k])
        self.assertEqual(len(timeline["bends"]), len(turns))
        view = indexed.clip(0, 61000, 60000)
        self.assertEqual(len(view["trace"]), 2401)
        f = view["trace"][0]
        self.assertEqual(f["timestamp_ms"], 71000)
        self.assertEqual(f["world_m"], list(struct.unpack_from("<3f", lap_packet(61000), 244)))
        self.assertEqual(f["input"]["gear"], lap_packet(61000)[319])
        self.assertGreater(view["trace"][-1]["arrival_ns"], f["arrival_ns"])
        ref = {"car": view["car"], "demo": False, "run_id": view["run_id"], "corner": turns[0]}
        m = indexed.timeline(ref)["matching"]
        self.assertEqual(m["excluded"]["overlap"], 1)
        self.assertEqual(len(m["matches"]), 8)
        self.assertEqual(m["matches"][0]["distances_m"], [0] * 5)
        self.assertEqual(m["selected"], 16)

    def test_split_and_recovery(self):
        r = self.recorder
        key = r.start()["id"]
        for name in ("one", "two"):
            for t in range(0, 15001, 25):
                r.receive(lap_packet(t))
                r.mark_run(name)
        r.stop()
        view = open_replay(r, key)
        self.assertEqual([s.run_id for s in view.segments], ["one", "two"])
        self.assertEqual(view.clip(1, 14000, 15000)["run_id"], "two")

        def first(i):
            data = view.clip(i, 0, 15000)
            return {
                "run_id": data["run_id"],
                "recorded_us": data["recorded_us"],
                "car": data["car"],
                "demo": False,
                "corner": data["corners"][0],
            }

        a, b = first(0), first(1)
        self.assertEqual(view.timeline(a)["matching"]["selected"], 2)
        self.assertIsNone(view.timeline(b)["matching"]["selected"])
        self.assertIn("order", compare_runs(b, a)["reasons"])
        b.pop("recorded_us")
        self.assertIsNone(view.timeline(b)["matching"]["selected"])
        path = r.recording_path(key)
        with path.open("ab") as dst:
            dst.write(b"torn")
        recovered = open_replay(r, key)
        self.assertTrue(recovered.info["incomplete"])
        self.assertEqual(len(recovered.segments), 2)
        self.assertTrue(recovered.segments[0].run_id.startswith("replay-"))
        self.assertEqual(len(recovered.clip(0, 0, 15000)["trace"]), 601)

    def test_exact_tenth_is_not_more_than_a_tenth(self):
        a, b = run("a"), run("a2")
        x, y = a["corner"], b["corner"]
        x["entry_kmh"], y["entry_kmh"] = 148, 133.2
        x["profile"]["length_m"], y["profile"]["length_m"] = 11.2, 10.08
        self.assertNotIn("length", geometry_match(x, y)["reasons"])
        result = compare_runs(a, b)
        self.assertTrue(result["comparable"])
        self.assertFalse(result["attribution"]["checks"]["length_m"]["triggered"])
        y["entry_kmh"] -= 0.1
        self.assertTrue(compare_runs(a, b)["checks"]["speed"]["triggered"])


class RecordingAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(database, "DB_PATH", folder / "test.db"))
        await database.init_db()
        self.rec = self.enterContext(patch.object(recordings, "recorder", Recorder(folder / "captures")))
        self.addCleanup(self.rec.stop)
        self.store = self.enterContext(patch.object(server, "store", TelemetryStore()))
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test")
        )

    async def test_controls_clips_and_match_read_only(self):
        root = "/api/recordings"
        self.assertFalse((await self.client.get(root + "/status")).json()["active"])
        key = (await self.client.post(root, json={"action": "start"})).json()["id"]
        self.assertEqual((await self.client.post(root, json={"action": "start"})).status_code, 409)
        self.assertEqual(
            (await self.client.post(root, json={"action": "stop", "id": "old"})).status_code, 409
        )
        load = root + "/" + key
        self.assertEqual((await self.client.get(load + "/review")).status_code, 409)
        self.assertEqual((await self.client.get(root + "/not-an-id/review")).status_code, 404)
        for ms in range(0, 30001, 25):
            self.rec.receive(lap_packet(ms))
            self.rec.mark_run("a" * 32)
        stopped = await self.client.post(root, json={"action": "stop", "id": key})
        self.assertFalse(stopped.json()["active"])
        self.assertEqual((await self.client.get(root)).json()[0]["packets"], 1201)
        a = (await self.client.get(load + "/review")).json()
        self.assertEqual(a["source"], "replay")
        self.assertFalse(a["connected"])
        self.assertEqual(a["corners"][0]["benchmark"]["status"], "unavailable")
        self.assertIsNone(self.store.get_latest())
        self.assertEqual((await self.client.get("/api/trials")).json(), [])
        ref = {"run_id": a["run_id"], "corner": a["corners"][0], "car": a["car"], "demo": False}
        timeline = (await self.client.post(load + "/index", json={"reference": ref})).json()
        self.assertEqual(timeline["matching"]["selected"], 2)
        b = (await self.client.get(load + "/review?offset_ms=15000")).json()
        candidates = [{**ref, "corner": c} for c in b["corners"]]
        m = await self.client.post(
            "/api/tune/match", json={"reference": ref, "candidates": [ref, *candidates]}
        )
        self.assertEqual(m.json()["selected"], 1)
        for query in ("segment=1", "duration_ms=60001", "offset_ms=50000", "offset_ms=-1"):
            self.assertEqual((await self.client.get(load + "/review?" + query)).status_code, 422)
        payload = {"a": ref, "b": ref, "intent": "repeat"}
        result = (await self.client.post("/api/tune/compare", json=payload)).json()
        self.assertIn("overlap", result["reasons"])
        payload["b"] = {**candidates[0], "run_id": "replay-recovered-0"}
        result = (await self.client.post("/api/tune/compare", json=payload)).json()
        self.assertFalse(result["comparable"])
        self.assertIn("recovered", result["reasons"])
        self.assertEqual(
            (await self.client.post("/api/trials", json={**payload, "change": "test"})).status_code, 422
        )

    async def test_extended_live_snapshot(self):
        for ms in range(0, 306001, 100):
            raw = lap_packet(ms)
            self.store.update(parse_packet(raw), payload=raw)
        for s in (60, 180, 300):
            data = (await self.client.get("/api/tune/review?seconds=" + str(s))).json()
            self.assertEqual(data["end_ms"] - data["start_ms"], s * 1000)
            self.assertLessEqual(len(data["trace"]), s * 6 + 1)
            self.assertGreater(len(data["trace"]), s * 5)
            self.assertEqual(len(data["corners"]), s // 15 * 2)
        self.assertEqual(len(self.store.snapshot(600).frames), 3001)
        self.assertIs(self.store.snapshot(0).frames[-1], self.store.get_latest())
