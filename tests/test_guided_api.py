"""Local A/B/A history integration using synthetic packets and disposable SQLite only."""

import asyncio
import struct
import unittest
from unittest.mock import patch

from src.db import baselines, database
from src.mcp import server as mcp
from src.telemetry.packet import parse_packet
from src.telemetry.store import Window
from src.tuning.review import review
from tests import test_validation_api as p2
from tests.aba_packets import aba_packet


class GuidedAPI(unittest.IsolatedAsyncioTestCase):
    # Share the synthetic recorder and request helpers without inheriting P2 test methods.
    asyncSetUp = p2.ValidationAPI.asyncSetUp
    post = p2.ValidationAPI.post
    feed = p2.ValidationAPI.feed
    baseline = p2.ValidationAPI.baseline
    stop = p2.ValidationAPI.stop

    async def get(self, path):
        response = await self.client.get(path)
        self.assertEqual(response.status_code, 200, response.text[:300])
        return response.json()

    async def aa(self, confirmed=True):
        return await self.post(self.base + "/aa", {"target": 0, "confirmed": confirmed})

    async def batch(self, first=12, middle="b", *, confirmed=True, **change):
        # Every new lap has a distinct game clock. Pass the same first lap to test copied evidence.
        plan = {**p2.PLAN, **change}
        trial = await self.post(self.base + "/aba/start", plan)
        self.key = trial["id"]
        self.url = f"{p2.ROOT}/{self.key}/aba"
        self.item = f"/api/guided/{self.key}"
        variants = (middle,) * 3 if isinstance(middle, str) else middle
        for i in range(3 * len(variants)):
            test = i % 3 == 1
            if i:
                value = plan["after" if test else "before"]
                await self.post(self.url + "/next", {"expected": i, "value": value})
            await asyncio.to_thread(self.feed, first + i, variants[i // 3] if test else "a")
        await self.stop()
        return await self.post(self.url, {"confirmed": confirmed})

    async def manual(self, first):
        # Reproduce the original three receiver measurements through the existing manual API.
        settings = {
            "parameter": "arb_front",
            "before": 30,
            "after": 29,
            "restored": 30,
            "confirmed": True,
        }
        payload = {"intent": "setup", "setting": settings}
        revision = baselines.status()["revision"]
        for i, arm in enumerate(("a", "b", "restored")):
            lap = first + i
            run_id = f"{lap:032x}"
            variant = "b" if arm == "b" else "a"
            frames = [parse_packet(aba_packet(lap * 15000 + t, variant)) for t in range(0, 7000, 25)]
            clip = review(Window(frames, run_id, False, 0.0))
            c = clip["corners"][0]
            self.assertTrue(baselines.record(run_id, frames, c["start_ms"], revision, freeze=True))
            payload[arm] = {"run_id": run_id, "car": clip["car"], "demo": False, "corner": c}
        return await self.post("/api/trials", payload, 201)

    async def test_cold_start_is_a_probe_and_keeps_the_original_profile(self):
        base = await self.post(p2.ROOT, {"action": "start"})
        self.base = f"{p2.ROOT}/{base['id']}"
        for i in range(12):
            await asyncio.to_thread(self.feed, i)
        await self.post(p2.ROOT, {"action": "stop", "id": base["id"]})
        self.assertIsNone((await self.aa(False))["probe"])
        eligible = await self.aa()
        self.assertIsNone(eligible["effects"])
        self.assertEqual((eligible["probe"]["key"], eligible["probe"]["step"]), ("arb", -1))
        baselines.configure("other", True)
        mismatched = await self.aa()
        self.assertTrue(mismatched["profile_mismatch"])
        self.assertIsNone(mismatched["probe"])
        self.assertIsNone(mismatched["effects"])
        await self.post(self.base + "/aba/start", p2.PLAN, 409)

    async def test_current_decision_and_mcp_do_not_ignore_an_overprediction(self):
        await self.baseline()
        first = await self.batch()
        self.assertEqual(first["library"]["combined_decision"], "keep_b")
        retry = await self.batch(21, "marginal", require_recommendation=True)
        self.assertEqual(retry["decision"], "keep_b")
        self.assertEqual(retry["library"]["combined_decision"], "hold")
        self.assertEqual(retry["library"]["check"]["error_pp"], 32.81)
        self.assertEqual((await mcp.get_guided_effects())["count"], 2)
        item = await mcp.get_guided_effects(recording_id=self.key)
        self.assertEqual(item, await self.get(self.item))
        self.assertEqual(item["combined_decision"], "hold")
        self.assertEqual(item["effects"]["groups"][0]["calibration"]["n"], 1)
        self.assertEqual(
            (await self.client.get("/api/guided?car_ordinal=999999999999999999999999")).status_code, 422
        )
        await self.post(self.item, {"enabled": True, "check": {}}, 422)

    async def test_confirm_once_and_reload_does_not_change_prior_or_double_enroll(self):
        await self.baseline()
        preview = await self.batch(confirmed=False)
        self.assertEqual(preview["library"]["state"], "pending")
        self.assertIsNone((await self.aa())["effects"])
        await self.post(self.url, {"confirmed": True, "forecast": {"target_pp": -42}}, 422)
        first, second = await asyncio.gather(
            self.post(self.url, {"confirmed": True}), self.post(self.url, {"confirmed": True})
        )
        self.assertEqual(first, second)
        library = first["library"]
        self.assertEqual((library["state"], library["count"], library["enabled"]), ("active", 3, True))
        self.assertIsNone(library["forecast"])
        self.assertIsNone(library["check"])
        await database.init_db()
        await self.post(self.url, {})
        self.assertEqual(first, await self.post(self.url, {"confirmed": True}))
        aa = await self.aa()
        self.assertIsNone((await self.aa(False))["effects"])
        self.assertEqual(aa["effects"]["status"], "recommend")
        group = aa["effects"]["groups"][0]
        self.assertEqual((group["n"], group["guided"], group["batches"]), (3, 3, 1))
        self.assertEqual(group["calibration"]["n"], 0)
        self.assertEqual((group["parameter"], group["before"], group["after"]), ("arb_front", 30, 29))
        self.assertEqual(group["metrics"]["target_pp"]["median"], -39.06)
        self.assertEqual(group["metrics"]["gate_ms"]["n"], 3)
        history = await self.get("/api/guided?limit=50&car_ordinal=" + str(aa["car"]["ordinal"]))
        self.assertEqual([row["id"] for row in history], [self.key])
        self.assertEqual(await self.get("/api/guided?car_ordinal=77"), [])
        self.assertEqual(await database.list_trials(), [])

    async def test_future_batch_checks_one_prior_forecast_and_keeps_null_and_adverse_outcomes(self):
        await self.baseline()
        await self.batch()
        neutral = await self.batch(21, "a", require_recommendation=True)
        lib = neutral["library"]
        self.assertEqual((neutral["decision"], lib["state"]), ("restore_a", "active"))
        prior = lib["check"]
        self.assertEqual((prior["n"], prior["target_pp"]), (3, -39.06))
        self.assertEqual((prior["actual_pp"], prior["error_pp"]), (0, 39.06))
        group = lib["effects"]["groups"][0]
        self.assertEqual((group["n"], group["wins"], group["status"]), (6, 3, "hold"))
        self.assertEqual(group["calibration"]["n"], 1)
        neutral_url = self.url
        adverse = await self.batch(30, "cost")
        self.assertEqual(adverse["library"]["state"], "active")
        group = (await self.aa())["effects"]["groups"][0]
        self.assertEqual((group["n"], group["harms"], group["risks"]["other"]), (9, 3, 3))
        self.assertEqual(group["status"], "hold")
        recheck = await self.post(neutral_url, {"confirmed": True})
        self.assertEqual(recheck["library"]["check"], prior)
        self.assertEqual(recheck["library"]["effects"]["groups"][0]["n"], 9)

    async def test_frozen_prediction_survives_disabling_prior_history_before_confirmation(self):
        await self.baseline()
        await self.batch()
        source = self.item
        await self.batch(21, "marginal", confirmed=False)
        await self.post(source, {"enabled": False})
        rerun = await self.post(self.url, {"confirmed": True})
        lib = rerun["library"]
        self.assertEqual((lib["forecast"]["n"], lib["forecast"]["target_pp"]), (3, -39.06))
        self.assertEqual((lib["check"]["actual_pp"], lib["check"]["error_pp"]), (-6.25, 32.81))
        group = lib["effects"]["groups"][0]
        self.assertEqual((group["n"], group["batches"], group["calibration"]["n"]), (3, 1, 1))
        self.assertEqual(group["status"], "hold")
        self.assertIn("calibration", group["blockers"])

    async def test_late_enrollment_never_becomes_a_pretrial_forecast(self):
        await self.baseline()
        await self.batch(confirmed=False)
        unreviewed = self.url
        await self.batch(21, confirmed=False)
        later = self.url
        await self.post(unreviewed, {"confirmed": True})
        enrolled = (await self.post(later, {"confirmed": True}))["library"]
        self.assertIsNone(enrolled["forecast"])
        self.assertIsNone(enrolled["check"])
        self.assertEqual(enrolled["effects"]["groups"][0]["n"], 6)
        self.assertEqual(enrolled["effects"]["groups"][0]["calibration"]["n"], 0)

    async def test_exact_values_and_slider_are_distinct_even_on_the_same_car_and_corner(self):
        await self.baseline()
        await self.batch()
        for lap, change in ((21, {"before": 31}), (30, {"after": 28}), (39, {"parameter": "arb_rear"})):
            next_trial = await self.batch(lap, **change)
            self.assertIsNone(next_trial["library"]["forecast"])
        groups = (await self.aa())["effects"]["groups"]
        self.assertEqual(len(groups), 4)
        self.assertTrue(all(g["n"] == 3 and g["calibration"]["n"] == 0 for g in groups))

    async def test_noisy_current_aa_downgrades_a_previously_qualified_change(self):
        await self.baseline()
        await self.batch(middle="marginal")
        steady = await self.aa()
        self.assertEqual(steady["effects"]["status"], "recommend")
        await self.baseline(noisy=True)
        noisy = await self.aa()
        self.assertTrue(noisy["ready"])
        current = noisy["effects"]
        self.assertEqual((current["status"], current["minimum_pp"]), ("hold", 7.8))
        group = current["groups"][0]
        self.assertEqual((group["wins"], group["metrics"]["target_pp"]["median"]), (0, -6.25))
        self.assertIn("noise", group["blockers"])

    async def test_profile_car_build_and_physical_bend_isolation(self):
        await self.baseline()
        await self.batch()
        baselines.configure("snow", False)
        await self.baseline()
        self.assertIsNone((await self.aa())["effects"])
        baselines.configure("default", True)
        for offset, fmt, value in ((212, "<i", 111), (220, "<i", 899), (248, "<f", 35.0)):

            def variant(ms, kind, fmt=fmt, offset=offset, value=value):
                packet = bytearray(aba_packet(ms, kind))
                struct.pack_into(fmt, packet, offset, value)
                return bytes(packet)

            with patch.object(p2, "aba_packet", variant):
                await self.baseline()
                reference = await self.aa()
                self.assertTrue(reference["ready"])
                self.assertIsNone(reference["effects"])

    async def test_manual_exclusion_survives_reconfirm_and_duplicate_recording_never_votes(self):
        await self.baseline()
        await self.batch()
        original, original_url = self.item, self.url
        recommendation = {**p2.PLAN, "require_recommendation": True}
        await self.post(self.base + "/aba/start", {**recommendation, "before": 31}, 409)
        duplicate = await self.batch()
        self.assertEqual(duplicate["library"]["state"], "duplicate")
        self.assertIsNone(duplicate["library"]["check"])
        await self.post(self.item, {"enabled": True}, 409)
        self.assertEqual((await self.aa())["effects"]["groups"][0]["n"], 3)
        await self.post(original, {"enabled": False})
        await self.post(self.base + "/aba/start", recommendation, 409)
        self.assertFalse(self.raw.status()["active"])
        muted = await self.post(original_url, {"confirmed": True})
        self.assertEqual(muted["library"]["state"], "disabled")
        self.assertIsNone((await self.aa())["effects"])
        same = await self.post(
            original_url + "/label",
            {
                "visit_id": muted["visits"][0]["visit_id"],
                "label": {"kind": "uncertain"},
                "confirmed": True,
            },
        )
        self.assertEqual(same["library"]["state"], "disabled")
        restored = await self.post(original, {"enabled": True})
        self.assertEqual(restored["state"], "active")
        self.assertEqual((await self.aa())["effects"]["groups"][0]["n"], 3)

    async def test_editing_either_annotation_retracts_prior_evidence_immediately(self):
        await self.baseline()
        result = await self.batch()
        visit = result["visits"][1]["visit_id"]
        label = {"kind": "uncertain", "disturbed": True}
        await self.post(self.url + "/label", {"visit_id": visit, "label": label})
        self.assertIsNone((await self.aa())["effects"])
        self.assertEqual((await self.get(self.item))["state"], "stale")
        await self.post(self.item, {"enabled": True}, 409)
        held = await self.post(self.url, {"confirmed": True})
        self.assertEqual(held["decision"], "hold")
        self.assertFalse(held["library"]["enabled"])
        clean = await self.post(
            self.url + "/label", {"visit_id": visit, "label": None, "confirmed": True}
        )
        self.assertEqual(clean["library"]["state"], "active")
        source = await self.aa()
        edit = {
            "target": 0,
            "visit_id": source["visits"][0]["visit_id"],
            "label": label,
            "confirmed": True,
        }
        changed = await self.post(self.base + "/aa/label", edit)
        self.assertTrue(changed["ready"])
        self.assertIsNone(changed["effects"])
        self.assertEqual((await self.get(self.item))["state"], "stale")
        await self.post(self.item, {"enabled": True}, 409)
        stale = await self.post(self.url, {"confirmed": True})
        self.assertIn("baseline_changed", stale["blockers"])
        self.assertFalse(stale["library"]["enabled"])

    async def test_manual_and_guided_history_compete_for_the_same_passes_in_both_directions(self):
        await self.baseline()
        await self.batch()
        duplicate = await self.manual(12)
        self.assertEqual(duplicate["observation"]["code"], "reuse")
        extra = await self.manual(21)
        self.assertTrue(extra["observation"]["eligible"])
        self.assertEqual(extra["effects"]["groups"][0]["n"], 4)
        clash = await self.batch(21)
        self.assertEqual(clash["library"]["state"], "duplicate")
        group = (await self.aa())["effects"]["groups"][0]
        self.assertEqual((group["n"], group["guided"]), (4, 3))

    async def test_failed_driving_review_does_not_cherry_pick_individual_groups(self):
        await self.baseline()
        invalid = await self.batch(middle=("b", "shifted", "b", "b"))
        self.assertEqual(invalid["qualified"], 3)
        self.assertEqual(invalid["library"]["state"], "ineligible")
        self.assertIsNone((await self.aa())["effects"])
        self.assertFalse(invalid["library"]["enabled"])
