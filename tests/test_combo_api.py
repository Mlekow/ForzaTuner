"""Synthetic bytes only. Exercise the local P4 → combination → later forecast path."""

import asyncio
import json
import unittest
from unittest.mock import patch

from src.db import aa, baselines
from tests import test_track_api as p4
from tests.test_validation_api import ROOT

X = {"parameter": "arb_front", "before": 30, "after": 29}
Y = {"parameter": "arb_rear", "before": 24, "after": 25}
Z = {"parameter": "caster", "before": 5.5, "after": 5.6}
PLAN = {**p4.LAP, "settings": [Y, X]}


class ComboAPI(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = p4.TrackAPI.asyncSetUp
    post = p4.TrackAPI.post
    reference = p4.TrackAPI.reference
    feed = p4.TrackAPI.feed
    stop = p4.TrackAPI.stop

    async def report(self, **options):
        return (await self.post(self.base + "/track", {**p4.LAP, **options}))["combo"]

    async def start(self, **changes):
        s = await self.post(self.base + "/combo/start", {**PLAN, **changes})
        self.key = s["id"]
        self.url = f"{ROOT}/{self.key}/combo"
        self.assertTrue(s["active"])
        return s["validation"]

    async def drive(self, first=20, delta=-550, cost=False, **changes):
        plan = await self.start(**changes)
        full = (1 << len(plan["settings"])) - 1
        for i, mask in enumerate(plan["schedule"]):
            if i:
                values = [
                    s["after" if mask & (1 << j) else "before"] for j, s in enumerate(plan["settings"])
                ]
                await self.post(self.url + "/next", {"expected": i, "value": values})
            duration = 15000 + (delta if mask == full else -75 if mask else 0)
            variant = ("remote_cost" if cost else "two") if mask == full else "a"
            await asyncio.to_thread(self.feed, (first + i * 2) * 15000, variant, duration, True)
        await self.stop()

    async def result(self):
        return await self.post(self.url, {"confirmed": True})

    async def test_verified_history_forecast_is_prospective_and_counted_once(self):
        await self.reference()
        initial = await self.report()
        self.assertTrue(initial["baseline"]["ready"], initial)
        self.assertIsNone(initial["selected"])
        await self.drive()
        preview = await self.post(self.url, {})
        self.assertEqual(preview["state"], "preview")
        self.assertIsNone(preview["check"])
        self.assertFalse((await self.report())["history"])
        verified = await self.result()
        self.assertEqual(verified["state"], "active", verified["result"]["reasons"])
        self.assertEqual(verified, await self.result())
        self.assertEqual(verified["settings"][0]["parameter"], "arb_front")
        self.assertIsNone(verified["forecast"])
        self.assertEqual(verified["result"]["delta_ms"]["median"], -550)
        self.assertEqual(verified["result"]["vs_best_ms"]["median"], -475)
        report = await self.report(lap=3)
        self.assertEqual(
            report["selected"],
            0,
            report.get("plans", [{}])[0].get("blockers") if report["plans"] else "no history",
        )
        self.assertEqual(len(report["history"]), 1)
        first = self.key
        prior = report["plans"][0]["forecast"]
        await self.drive(first=60, delta=-500, require_recommendation=True)
        await self.post("/api/combo/" + first, {"enabled": False})
        second = await self.result()
        self.assertEqual(second["forecast"], prior)
        self.assertEqual(second["check"]["error_ms"], 50)
        self.assertEqual(second, await self.result())
        await self.post("/api/combo/" + first, {"enabled": True})
        updated = (await self.report())["plans"][0]
        self.assertEqual((updated["n"], updated["batches"]), (6, 2))
        self.assertEqual(updated["calibration"]["n"], 1)
        self.assertEqual(updated["calibration"]["mae_ms"], 50)
        self.assertEqual(updated["forecast"]["delta_ms"]["median"], -525)

    async def test_off_target_loss_persists_but_exclusion_is_reversible(self):
        await self.reference()
        await self.drive(cost=True)
        r = await self.result()
        self.assertEqual(r["state"], "active")
        self.assertEqual(r["result"]["costs"], [2])
        report = await self.report()
        self.assertIsNone(report["selected"])
        self.assertEqual(report["plans"][0]["action"], "restore")
        self.assertIsNone(report["plans"][0]["forecast"])
        toggle = "/api/combo/" + self.key
        await self.post(toggle, {"enabled": False})
        self.assertEqual((await self.result())["state"], "excluded")
        self.assertEqual((await self.report())["plans"], [])
        await self.post(toggle, {"enabled": True})
        self.assertEqual((await self.report())["plans"][0]["costs"], [2])

    async def test_three_sliders_each_subset_and_three_way_interaction(self):
        await self.reference()
        await self.drive(settings=[Z, X, Y])
        r = await self.result()
        self.assertEqual(r["state"], "active", r["result"]["reasons"])
        self.assertEqual(len(r["markers"]), 27)
        self.assertEqual([a["mask"] for a in r["result"]["arms"]], list(range(1, 8)))
        self.assertEqual([a["mask"] for a in r["result"]["interactions"]], [3, 5, 6, 7])
        self.assertEqual(len((await self.report())["plans"][0]["settings"]), 3)

    async def test_stage_readings_order_resume_and_incomplete_file(self):
        await self.reference()
        v = await self.start()
        self.assertEqual(v["markers"], [{"arm": 0, "ns": 0, "value": [30, 24]}])
        self.assertEqual(v["schedule"][:5], [0, 1, 3, 2, 0])
        step = {"expected": 1, "value": [29, 24]}
        await self.post(self.url + "/next", step, 409)
        await asyncio.to_thread(self.feed, 300000, "a", 15000, True)
        for value in ([29, 25], [24, 29], [29, False], [29], [29, 24, 5]):
            await self.post(self.url + "/next", {**step, "value": value}, 422)
        await self.post(self.url + "/next", step)
        await self.post(self.url + "/next", step, 409)
        await self.post("/api/learning", {"label": "other", "enabled": False}, 409)
        status = (await self.client.get(ROOT + "/status")).json()
        self.assertEqual(status["validation"]["markers"][-1]["value"], [29, 24])
        self.assertEqual(status["validation"]["markers"][-1]["arm"], 1)
        await self.stop()
        r = await self.result()
        self.assertIn("counts", r["result"]["reasons"])
        self.assertEqual(r["state"], "invalid")
        self.assertFalse((await self.report())["history"])
        await self.post(self.url, {"confirmed": True, "forecast": {"n": 200}}, 422)
        await self.post(f"{ROOT}/{self.key}/aba", {}, 422)
        await self.post(f"{ROOT}/{self.key}/track", p4.LAP, 422)

    async def test_bad_changes_profile_and_no_unearned_recommendation(self):
        await self.reference()
        for options in (
            {"settings": [X]},
            {"settings": [X, Y, Z, X]},
            {"settings": [X, X]},
            {"settings": [Y, {**X, "after": 30}]},
            {"settings": [Y, {**X, "after": 28.005}]},
            {"settings": [Y, {**X, "parameter": "gear_10", "after": 1, "before": 1.1}]},
            {"settings": [Y, {**X, "parameter": "diff_accel_front"}]},
            {"blocks": 2},
            {"blocks": 7},
            {"lap": True},
            {"confirmed": False},
            {"metrics": []},
            {"settings": [{**X, "before": True}, Y]},
        ):
            await self.post(self.base + "/combo/start", {**PLAN, **options}, 422)
        await self.post(self.base + "/combo/start", {**PLAN, "require_recommendation": True}, 409)
        self.assertFalse(self.raw.status()["active"])
        await self.post(self.base + "/combo", {}, 422)
        baselines.configure("alternate", True)
        await self.post(self.base + "/combo/start", PLAN, 409)

    async def test_p4_history_can_nominate_but_cannot_forecast_an_untried_pair(self):
        await self.reference()
        await p4.TrackAPI.trial(self, "b")
        await p4.TrackAPI.trial(self, "two", origin=40, target=1, **Y)
        partial = await self.post(self.base + "/track", p4.RANGE)
        self.assertFalse(partial["combo"]["plans"])
        p = (await self.report())["plans"][0]
        self.assertEqual(p["action"], "probe")
        self.assertIsNone(p["forecast"])
        self.assertIsNone(p["delta_ms"])
        self.assertEqual([s["parameter"] for s in p["settings"]], ["arb_front", "arb_rear"])
        await self.post("/api/guided/" + self.key, {"enabled": False})
        await self.post(self.base + "/combo/start", {**PLAN, "require_recommendation": True}, 409)

    async def test_copied_passages_and_previously_excluded_recordings_never_retrain(self):
        await self.reference()
        await self.drive()
        await self.result()
        first = self.key
        await self.drive()
        await self.post("/api/combo/" + first, {"enabled": False})
        r = await self.result()
        self.assertEqual(r["state"], "duplicate")
        self.assertIsNone(r["check"])
        self.assertEqual(len((await self.report())["history"]), 1)

    async def test_retract_after_source_or_label_change(self):
        await self.reference()
        await self.drive()
        await self.result()
        toggle = "/api/combo/" + self.key
        path = self.raw.recording_path(self.key).with_suffix(".fh6raw.json")
        original = path.read_bytes()
        obj = json.loads(original)
        obj["validation"]["markers"][1]["value"][0] = 30
        path.write_text(json.dumps(obj))
        self.assertIsNone((await self.report())["selected"])
        await self.post(self.url, {}, 409)
        await self.post(toggle, {"enabled": True}, 409)
        path.write_bytes(original)
        self.assertEqual((await self.result())["state"], "active")
        obj = json.loads(original)
        obj["dropped"] = 1
        path.write_text(json.dumps(obj))
        self.assertEqual((await self.post(self.url, {}))["state"], "stale")
        self.assertTrue((await self.report())["history"][0]["stale"])
        path.write_bytes(original)
        self.assertEqual((await self.result())["state"], "active")
        a = await self.post(self.base + "/aa", {"target": 1})
        visit = a["visits"][3]["visit_id"]
        aa.annotate(self.rid, visit, {"kind": "uncertain", "disturbed": True})
        r = await self.result()
        self.assertEqual(r["state"], "stale")
        self.assertIn("baseline_changed", r["result"]["reasons"])
        await self.post(toggle, {"enabled": True}, 409)
        await self.post(toggle, {"enabled": False})
        aa.annotate(self.rid, visit, None)
        self.assertEqual((await self.result())["state"], "excluded")
        await self.post(toggle, {"enabled": True})
        self.assertEqual((await self.report())["selected"], 0)

    async def test_missing_gear_or_pedal_opportunity_stops_both_ranking_and_capture(self):
        await self.reference()
        await self.drive()
        await self.result()
        with patch("src.tuning.combo_context.exposed", return_value=False):
            r = await self.report()
            self.assertIsNone(r["selected"])
            self.assertEqual(r["plans"][0]["blockers"], ["unengaged"])
            self.assertIsNone(r["plans"][0]["forecast"])
            await self.post(self.base + "/combo/start", PLAN, 422)

    async def test_short_and_unlabelled_baselines_show_no_prediction(self):
        await self.reference()
        await self.drive()
        await self.result()
        for count, label, reason in ((3, "default", "lap_aa"), (12, None, "profile_mismatch")):
            self.rid = self.raw.start(profile=label)["id"]
            self.base = f"{ROOT}/{self.rid}"
            for i in range(count):
                await asyncio.to_thread(self.feed, (120 + i * 2) * 15000, "a", 15000, True)
            self.raw.stop()
            r = await self.report()
            self.assertFalse(r["baseline"]["ready"])
            self.assertIn(reason, r["baseline"]["reasons"])
            self.assertIsNone(r["selected"])
            self.assertTrue(all(p["forecast"] is None for p in r["plans"]))
            await self.post(self.base + "/combo/start", PLAN, 409)
