"""Prospective local search through the real HTTP/recorder stack, synthetic packets only."""

import asyncio
import json
import unittest
from unittest.mock import patch

from src.db import aa
from tests import test_combo_api as p5
from tests import test_track_api as p4
from tests.test_validation_api import ROOT

BOUNDS = {**p5.PLAN, "budget": 36, "target_ms": 0}


class AdaptiveAPI(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = p4.TrackAPI.asyncSetUp
    post = p4.TrackAPI.post
    reference = p4.TrackAPI.reference
    feed = p4.TrackAPI.feed
    stop = p4.TrackAPI.stop
    report = p5.ComboAPI.report

    async def propose(self, **options):
        self.spec = {**BOUNDS, **options}
        return await self.post(self.base + "/adaptive/plan", self.spec)

    def request(self, session):
        if not session["id"]:
            return {**self.spec, "token": session["token"]}
        return {"confirmed": True, "session_id": session["id"], "token": session["token"]}

    async def start(self, session):
        r = await self.post(self.base + "/adaptive/start", self.request(session))
        self.key = r["id"]
        self.url = ROOT + "/" + self.key + "/adaptive"
        plan = r["validation"]
        self.assertEqual(plan["kind"], "adaptive")
        self.assertEqual(plan["schedule"], session["plan"]["order"])
        self.assertEqual(plan["incumbent"], session["plan"]["best"])
        self.assertEqual(plan["candidate"], session["plan"]["candidate"])
        return plan

    async def drive(self, session, delta=-400, inc=-400, *, cost=False, first=None, cut=None):
        plan = await self.start(session)
        if first is None:
            first = 20 + 12 * (plan["round"] - 1)
        for i, arm in enumerate(plan["schedule"][:cut]):
            if i:
                value = [[s["before"] for s in plan["settings"]], plan["incumbent"], plan["candidate"]][
                    arm
                ]
                await self.post(self.url + "/next", {"expected": i, "value": value})
            duration = 15000 + [0, inc, delta][arm]
            variant = "remote_cost" if cost and arm == 2 else ("two" if arm else "a")
            await asyncio.to_thread(self.feed, (first + 2 * i) * 15000, variant, duration, True)
        await self.stop()

    async def result(self, expected="active"):
        r = await self.post(self.url, {"confirmed": True})
        self.assertEqual(r["state"], expected, (r["result"]["reasons"], r["session"]["plan"]))
        return r["session"]

    async def test_promote_then_duel_against_best_and_stop_at_budget(self):
        await self.reference()
        s = await self.propose(budget=21)
        self.assertEqual(s["plan"]["min_laps"], 9)
        self.assertEqual(s["plan"]["best"], [30, 24])
        self.assertEqual(s["plan"]["candidate"], [29, 25])
        for i in range(3):
            await self.drive(s)
            s = await self.result()
            self.assertEqual(s["plan"]["spent"], 3 * (i + 1))
        self.assertEqual(s["plan"]["last"], "promote")
        self.assertEqual(s["plan"]["best_delta_ms"], -400)
        self.assertEqual(s["plan"]["best"], [29, 25])
        candidate = s["plan"]["candidate"]
        self.assertNotEqual(candidate, s["plan"]["best"])
        self.assertEqual(s["plan"]["min_laps"], 12)
        for order in ([0, 1, 2, 0], [0, 2, 1, 0], [0, 1, 2, 0]):
            self.assertEqual(s["plan"]["order"], order)
            await self.drive(s, delta=-650)
            s = await self.result()
        p = s["plan"]
        self.assertEqual((p["spent"], p["remaining"]), (21, 0))
        self.assertEqual((p["status"], p["reason"]), ("stop", "budget"))
        self.assertEqual(p["best"], candidate)
        self.assertEqual(p["best_delta_ms"], -650)
        self.assertEqual(p["best_groups"], 3)
        self.assertEqual(await self.result(), s)
        report = await self.report()
        self.assertEqual(report["adaptive"], [s])
        self.assertEqual(report["history"], [])
        self.assertEqual(report["plans"], [])
        await self.post(self.base + "/adaptive/start", self.request(s), 409)

    async def test_preview_pending_reopen_and_immutable_tokens(self):
        await self.reference()
        s = await self.propose()
        await self.drive(s)
        await self.post(self.base + "/adaptive/start", self.request(s), 409)
        preview = await self.post(self.url, {})
        self.assertEqual(preview["state"], "preview")
        held = preview["session"]
        self.assertEqual(held["pending_id"], self.key)
        self.assertEqual(held["plan"]["reason"], "pending")
        self.assertFalse(held["rounds"])
        await self.post(self.base + "/adaptive/start", self.request(held), 409)
        active = await self.result()
        self.assertEqual(active["plan"]["wins"], 1)
        self.assertEqual(active["plan"]["min_laps"], 6)
        self.assertEqual((await self.report())["adaptive"], [active])
        self.assertEqual(await self.result(), active)
        await self.post(self.url + "/discard", {"confirmed": True}, 409)
        await self.post(self.url.replace("/adaptive", "/combo"), {}, 422)
        await self.post("/api/combo/" + self.key, {"enabled": False}, 404)
        await self.post(self.url, {"confirmed": True, "delta_ms": -500}, 422)
        await self.drive(active, delta=0)
        next_session = await self.result()
        self.assertEqual(next_session["plan"]["reason"], "tiebreak")
        await self.post(self.base + "/adaptive/start", self.request(active), 409)

    async def test_interference_rejection_and_missing_lap_cost_without_evidence(self):
        await self.reference()
        s = await self.propose(budget=12)
        await self.drive(s)
        first = self.url
        await self.post(first + "/discard", {}, 422)
        s = await self.post(first + "/discard", {"confirmed": True})
        self.assertEqual(s["rounds"], [])
        self.assertEqual(s["plan"]["remaining"], 9)
        self.assertEqual(s["extra_laps"], 3)
        self.assertEqual(await self.result("discarded"), s)
        await self.drive(s, cut=2)
        r = await self.post(self.url, {})
        self.assertEqual(r["state"], "invalid")
        self.assertIn("counts", r["result"]["reasons"])
        s = r["session"]
        self.assertEqual(s["plan"]["remaining"], 7)
        self.assertEqual(s["plan"]["reason"], "budget")
        self.assertEqual(s["plan"]["needed_laps"], 9)
        self.assertEqual(await self.result("invalid"), s)
        self.assertFalse(s["rounds"])

    async def test_replay_duplicate_cannot_promote_or_reuse_p5_recordings(self):
        await self.reference()
        s = await self.propose()
        await self.drive(s)
        s = await self.result()
        await self.drive(s, first=20)
        s = await self.result("duplicate")
        self.assertEqual(s["plan"]["wins"], 1)
        self.assertEqual(s["plan"]["spent"], 6)
        self.assertEqual(len(s["rounds"]), 1)
        self.assertEqual(await self.result("duplicate"), s)

    async def test_proposal_clamped_to_car_valid_grid_and_real_inputs(self):
        await self.reference()
        for change in (
            {"budget": 8},
            {"budget": 121},
            {"budget": 9.5},
            {"target_ms": True},
            {"confirmed": False},
            {"target_ms": -1},
            {"lap": -1},
            {"settings": [p5.X, p5.X]},
            {"settings": [{**p5.Y, "after": 24.001}, p5.X]},
            {"settings": [{"parameter": "gear_10", "before": 1, "after": 1.1}, p5.X]},
            {"settings": [{**p5.Y, "parameter": "diff_accel_front"}, p5.X]},
            {"settings": [p5.X]},
            {"candidate": [30, 25]},
        ):
            await self.post(self.base + "/adaptive/plan", {**BOUNDS, **change}, 422)
        s = await self.propose(settings=[p5.Z, p5.Y, p5.X], target_ms=350)
        self.assertEqual(s["plan"]["required_ms"], 350)
        self.assertEqual(len(s["plan"]["candidate"]), 3)
        for change in ({"budget": 50}, {"settings": [p5.X, p5.Y]}, {"target_ms": 0}, {"lap": 1}):
            await self.post(self.base + "/adaptive/start", {**self.request(s), **change}, 409)
        await self.post(self.base + "/adaptive/start", {**self.request(s), "order": [0, 1, 2]}, 422)
        self.assertFalse(self.raw.status()["active"])
        await self.drive(s, delta=-250)
        s = await self.result()
        self.assertEqual(s["plan"]["last"], "unclear")
        self.assertEqual(s["plan"]["wins"], 0)

    async def test_order_wrong_readings_and_mid_trial_refresh(self):
        await self.reference()
        s = await self.propose()
        v = await self.start(s)
        self.assertEqual(v["markers"][0]["value"], [30, 24])
        await self.post(self.url + "/next", {"expected": 1, "value": [29, 25]}, 409)
        await asyncio.to_thread(self.feed, 300000, "a", 15000, True)
        for value in ([30, 25], [25, 29], [29], [29, True]):
            await self.post(self.url + "/next", {"expected": 1, "value": value}, 422)
        await self.post(self.url + "/next", {"expected": 2, "value": [30, 24]}, 409)
        step = {"expected": 1, "value": [29, 25]}
        await self.post(self.url.replace("adaptive", "combo") + "/next", step, 409)
        await self.post(self.url + "/next", step)
        await self.post(self.url + "/next", step, 409)
        await self.post("/api/learning", {"label": "other", "enabled": False}, 409)
        state = (await self.client.get(ROOT + "/status")).json()
        self.assertEqual(state["validation"]["markers"][-1]["value"], step["value"])
        await self.stop()
        self.assertEqual((await self.result("invalid"))["extra_laps"], 1)

    async def test_prior_p5_history_and_changed_source_pause_a_search(self):
        await self.reference()
        # Use the P5 helper with its independent HTTP driver.
        with patch.object(self, "start", p5.ComboAPI.start.__get__(self)):
            await p5.ComboAPI.drive(self)
        self.assertEqual((await self.post(self.url, {"confirmed": True}))["state"], "active")
        key = self.key
        s = await self.propose(settings=[{**p5.X, "after": 28}, p5.Y])
        self.assertEqual(s["plan"]["candidate"], [29, 25])
        self.assertEqual(s["plan"]["reason"], "history_seed")
        await self.drive(s, first=80)
        s = await self.result()
        self.assertEqual(s["plan"]["wins"], 1)
        await self.post("/api/combo/" + key, {"enabled": False})
        stale = (await self.report())["adaptive"][0]
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["plan"]["reason"], "stale")
        await self.post(self.base + "/adaptive/start", self.request(s), 409)

    async def test_edited_receipts_and_aa_annotations_retract_prior_rounds(self):
        await self.reference()
        await self.drive(await self.propose())
        s = await self.result()
        sidecar = self.raw.recording_path(self.key).with_suffix(".fh6raw.json")
        original = sidecar.read_bytes()
        edited = json.loads(original)
        edited["validation"]["candidate"][0] = 30
        sidecar.write_text(json.dumps(edited))
        self.assertTrue((await self.report())["adaptive"][0]["stale"])
        await self.post(self.base + "/adaptive/start", self.request(s), 409)
        await self.post(self.url, {}, 409)
        sidecar.write_bytes(original)
        self.assertFalse((await self.result())["stale"])
        visits = (await self.post(self.base + "/aa", {"target": 1}))["visits"]
        aa.annotate(self.rid, visits[3]["visit_id"], {"kind": "uncertain", "disturbed": True})
        stale = await self.result("stale")
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["plan"]["best"], [30, 24])
        await self.post(self.base + "/adaptive/start", self.request(s), 409)

    async def test_no_packets_cannot_strand_a_pending_trial(self):
        await self.reference()
        await self.start(await self.propose())
        await self.stop()
        r = await self.post(self.url, {})
        self.assertEqual(r["state"], "invalid")
        self.assertIsNone(r["session"]["pending_id"])
        self.assertEqual(r["session"]["plan"]["spent"], 0)
        self.assertEqual(r["session"]["plan"]["status"], "run")
