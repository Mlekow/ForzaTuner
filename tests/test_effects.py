"""Single-slider inference. Every drive below is synthetic and all writes are isolated."""

import asyncio
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import httpx

from src.api import server
from src.db import baselines, database
from src.telemetry.packet import WheelData
from src.telemetry.store import Window
from src.tuning.effects import (
    METRICS,
    comparable_reference,
    demo_effects,
    engaged,
    risks_for,
    summarize,
)
from src.tuning.review import review, sample_window


def setting(parameter="arb_front", before=30, after=29):
    return {
        "parameter": parameter,
        "before": before,
        "after": after,
        "restored": before,
        "confirmed": True,
    }


def row(i, change=-10, *, risks=(), missing=False, **kwargs):
    values = dict.fromkeys(METRICS, 0)
    values["target_pp"] = change
    if missing:
        values.update(q_pct=None, beta_deg=None)
    return {
        "id": i,
        "setting": {**setting(**kwargs), "unit": "game", "name": "Test", "name_zh": "试验"},
        "observation": {
            "win": change <= -5 and not risks and not missing,
            "risks": risks,
            "metrics": values,
        },
    }


class EffectPolicyTest(unittest.TestCase):
    def test_exact_doses_and_starts_only_and_a_harm_cannot_be_averaged_away(self):
        trials = [
            row(1, -9),
            row(2, -7),
            row(3, -12),
            row(4, 0),
            row(5, before=31, after=30),
            row(6, parameter="arb_rear"),
            row(7, -25, after=28, risks=["exit"]),
            row(8, -25, after=28),
            row(9, -25, after=28),
        ]
        result = summarize(trials, "front", "test")
        self.assertEqual(len(result["groups"]), 4)
        best, rejected, *others = result["groups"]
        self.assertEqual(
            (best["n"], best["wins"], best["delta"], best["status"]), (4, 3, -1, "recommend")
        )
        self.assertEqual(best["metrics"]["target_pp"], {"median": -8, "n": 4, "low": -12, "high": 0})
        self.assertEqual((rejected["status"], rejected["risks"]), ("hold", {"exit": 1}))
        self.assertTrue(all(g["status"] == "learning" and g["n"] == 1 for g in others))
        self.assertEqual(summarize(trials[:4] + [row(10, 0)], "front", "test")["status"], "hold")

    def test_missing_response_is_not_zero(self):
        controls = [row(i, missing=True) for i in range(4)]
        g = summarize(controls, "front", "test")["groups"][0]
        self.assertIsNone(g["metrics"]["q_pct"])
        self.assertEqual(g["status"], "learning")

    def test_synthetic_tradeoff(self):
        demo = demo_effects()
        self.assertTrue(demo["demo"])
        good, bad = demo["groups"]
        self.assertEqual((good["after"], good["metrics"]["target_pp"]["median"]), (29, -10))
        self.assertEqual((bad["status"], bad["risks"]), ("hold", {"other": 3, "exit": 3}))

    def test_vetoes_are_independent_of_the_target(self):
        a = review(sample_window("a"))["corners"][0]
        b = deepcopy(a)
        b["min_kmh"] -= 4
        b["travel_limit_ms"] = 200
        b["dynamics"]["power_slip_ms"]["rear_inner"] = 125
        self.assertCountEqual(
            risks_for([a, b, a], "front", 13, 1.1), ["min_speed", "travel", "spin", "rotation"]
        )
        self.assertIn("push", risks_for([a, b, a], "front", -13, 0))

    def test_triggering_control_must_be_used_by_slip_onset(self):
        a, rear = review(sample_window("a"))["corners"]
        self.assertFalse(engaged("diff_accel_rear", [a]))
        self.assertTrue(engaged("diff_accel_rear", [rear]))
        self.assertTrue(engaged("brake_front", [a]))
        self.assertTrue(engaged("gear_3", [a]))
        self.assertFalse(engaged("gear_10", [a]))

    def test_same_ordinal_alone_does_not_define_a_reference(self):
        report = review(sample_window("a"))
        c = report["corners"][0]
        c["benchmark"] = {"label": "road"}
        a = {"car": report["car"], "demo": False, "corner": c}
        self.assertTrue(comparable_reference(a, a))
        for field, value in [("ordinal", 7), ("class", "D"), ("pi", 800), ("drivetrain", "FWD")]:
            self.assertFalse(comparable_reference(a, {**a, "car": {**a["car"], field: value}}))
        for field, value in [
            ("benchmark", {"label": "wet"}),
            ("direction", "left"),
            ("entry_kmh", c["entry_kmh"] + 4),
            ("entry_temp_c", c["entry_temp_c"] + 15),
        ]:
            self.assertFalse(comparable_reference(a, {**a, "corner": {**c, field: value}}))


class MeasuredTrialsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(database, "DB_PATH", Path(tmp.name) / "local.db"))
        await database.init_db()
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test")
        )
        self.revision = baselines.configure("road", False)
        self.i = 0

    def drive(self, variant="a", *, swap=False, replay=None, left=False):
        self.i += 1
        lap = self.i if replay is None else replay
        frames = sample_window(variant).frames[:280] if not left else sample_window(variant).frames
        for frame in frames:
            frame.timestamp_ms += lap * 16000
            frame.current_race_time += lap * 16
            if swap:
                w = frame.tire_slip_angle
                frame.tire_slip_angle = WheelData(w.rl, w.rr, w.fl, w.fr)
        run = f"{self.i:032x}"
        report = review(Window(frames, run, False, 0.0))
        c = report["corners"][int(left)]
        self.assertTrue(baselines.record(run, frames, c["start_ms"], self.revision))
        return {"run_id": run, "car": report["car"], "demo": False, "corner": c}

    def trial(self, variant="b", **opts):
        return {
            "a": self.drive(),
            "b": self.drive(variant, **opts),
            "restored": self.drive("a2"),
            "intent": "setup",
            "setting": setting(),
        }

    async def post(self, data, endpoint="/api/trials", status=201):
        response = await self.client.post(endpoint, json=data)
        self.assertEqual(response.status_code, status, response.text[:600])
        return response.json()

    async def test_replay_clock_does_not_hide_newer_costs_in_current_estimate(self):
        for i in range(4):
            trial = self.trial("a", swap=True) if i == 3 else self.trial()
            for j, key in enumerate(("a", "b", "restored")):
                trial[key]["recorded_us"] = 1000 + i * 100 + j
            await self.post(trial)
        for trial_id in range(1, 5):
            current = (await self.client.get(f"/api/trials/{trial_id}/effects")).json()
            self.assertEqual(current["effects"]["groups"][0]["n"], 4)
            self.assertEqual(current["effects"]["status"], "hold")

    async def test_prior_prediction_and_real_cost_veto(self):
        saved = []
        for i in range(3):
            trial = self.trial()
            result = await self.post(trial)
            self.assertNotIn("forecast", result["observation"])
            self.assertEqual(result["effects"]["status"], "recommend" if i == 2 else "learning")
            saved.append(result)
        repeat = {"a": self.drive(), "b": self.drive("a2"), "intent": "repeat"}
        forecast = await self.post(repeat, "/api/tune/compare", 200)
        self.assertEqual(forecast["attribution"]["status"], "effect_test")
        self.assertIsNone(forecast["attribution"]["adjustment"])
        self.assertEqual(forecast["effects"]["groups"][0]["metrics"]["target_pp"]["median"], -38.28)
        # Transferring the symptom to the other axle is adverse, even if it conflicts with yaw.
        harm = await self.post(self.trial("a", swap=True))
        o = harm["observation"]
        self.assertTrue(o["eligible"])
        self.assertIn("other", o["risks"])
        self.assertIn("motion", o["risks"])
        self.assertEqual(o["forecast"]["n"], 3)
        self.assertEqual(o["forecast"]["target_pp"], -38.28)
        self.assertEqual(o["forecast"]["error_pp"], -15.63)
        self.assertFalse(o["forecast"]["in_range"])
        self.assertEqual(harm["effects"]["status"], "hold")
        old = await self.post(repeat, "/api/tune/compare", 200)
        self.assertEqual(old["effects"], forecast["effects"])
        new = await self.post(
            {"a": self.drive(), "b": self.drive("a2"), "intent": "repeat"}, "/api/tune/compare", 200
        )
        self.assertEqual(new["attribution"]["status"], "effect_hold")
        await database.init_db()
        current = (await self.client.get("/api/trials/1/effects")).json()
        self.assertEqual(current["effects"]["groups"][0]["n"], 4)
        self.assertEqual(current["effects"]["status"], "hold")
        journal = (await self.client.get("/api/trials")).json()
        self.assertEqual(journal[1]["evidence"]["effects"], saved[-1]["effects"])
        self.assertNotIn("_trial", str(journal))

    async def test_late_entry_cannot_improve_a_prior_prediction(self):
        for _ in range(2):
            await self.post(self.trial())
        pending = self.trial()
        later = self.trial()
        await self.post(pending)
        checked = await self.post(later)
        self.assertNotIn("forecast", checked["observation"])
        self.assertEqual(checked["effects"]["groups"][0]["n"], 4)

    async def test_reuse_including_receiver_replay_is_atomic_and_reversible(self):
        trial = self.trial()
        results = await asyncio.gather(self.post(trial), self.post(trial))
        self.assertCountEqual([r["observation"]["code"] for r in results], ["used", "reuse"])
        tid = next(r["id"] for r in results if r["observation"]["eligible"])
        dup = {
            **trial,
            "a": self.drive(replay=1),
            "b": self.drive("b", replay=2),
            "restored": self.drive("a2", replay=3),
        }
        self.assertEqual((await self.post(dup))["observation"]["code"], "reuse")
        url = f"/api/trials/{tid}/use"
        disabled = await self.post({"enabled": False}, url, 200)
        self.assertIsNone(disabled["effects"])
        self.assertTrue((await self.post(dup))["observation"]["eligible"])
        await self.post({"enabled": True}, url, 409)
        self.assertEqual((await self.client.get("/api/trials/999/effects")).status_code, 404)

    async def test_measurements_and_derived_labels_cannot_be_supplied_by_client(self):
        trial = self.trial()
        for key in ("loss_ms", "motion"):
            changed = deepcopy(trial)
            c = changed["a" if key == "motion" else "b"]["corner"]
            if key == "motion":
                c["dynamics"]["motion"]["reason"] = "quality"
            else:
                c["loss_ms"]["front"] = 0
            self.assertEqual((await self.post(changed))["observation"]["code"], "mismatch")
        trial["b"]["corner"]["benchmark"] = {"label": "bad"}
        trial["observation"] = {"metrics": {"target_pp": -80}, "win": False}
        saved = await self.post(trial)
        self.assertEqual(saved["observation"]["metrics"]["target_pp"], -38.28)
        self.assertEqual(saved["effects"]["label"], "road")

    async def test_unknown_changed_profile_and_wrong_order_are_journal_only(self):
        trial = self.trial()
        unknown = deepcopy(trial)
        unknown["b"]["run_id"] = "f" * 32
        self.assertEqual((await self.post(unknown))["observation"]["code"], "unknown")
        rev = {**trial, "a": trial["restored"], "restored": trial["a"]}
        self.assertEqual((await self.post(rev))["observation"]["code"], "order")
        a = self.drive()
        self.revision = baselines.configure("wet", False)
        b = self.drive("b")
        self.revision = baselines.configure("road", False)
        wrong = {**trial, "a": a, "b": b, "restored": self.drive("a2")}
        self.assertEqual((await self.post(wrong))["observation"]["code"], "profile")

    async def test_missing_change_value_unsafe_type_or_invalid_drive_cannot_vote(self):
        trial = self.trial()
        for change in (
            {"after": 30},
            {"after": True},
            {"restored": 29},
            {"confirmed": "yes"},
            {"parameter": "diff_accel_front"},
            {"after": 28.001},
            {"name_zh": "fake"},
        ):
            await self.post({**trial, "setting": {**setting(), **change}}, status=422)
        await self.post({**trial, "restored": None}, status=422)
        for config, reason in [
            ({**setting(), "confirmed": False}, "unverified"),
            (setting("gear_10", 3, 2.9), "inactive"),
        ]:
            obs = (await self.post({**trial, "setting": config}))["observation"]
            self.assertEqual(obs["code"], reason)
            self.assertFalse(obs["eligible"])
        trial.pop("setting")
        note = await self.post({**trial, "change": "arb_front 30 -> 29"})
        self.assertEqual(set(note), {"id"})
        self.assertEqual((await self.client.get(f"/api/trials/{note['id']}/effects")).status_code, 404)

    async def test_costly_body_response_blocks_even_a_clean_looking_reduction(self):
        # Simulate a matched window with extra rotation and outward beta.
        trial = self.trial()
        with patch("src.tuning.effects.response_delta", return_value=(17.0, 1.1)):
            preview = await self.post(trial, "/api/tune/compare", 200)
            self.assertEqual(preview["return_check"]["status"], "tradeoff")
            self.assertIn("rotation", preview["observation"]["risks"])
            saved = await self.post(trial)
            self.assertEqual(saved["effects"]["status"], "hold")

    async def test_no_signal_cannot_be_promoted_from_a_large_delta_alone(self):
        trial = self.trial()
        compare = server.compare_experiment

        def no_signal(**runs):
            result = compare(**runs)
            result["return_check"] = {"status": "no_signal"}
            return result

        with patch.object(server, "compare_experiment", side_effect=no_signal):
            obs = (await self.post(trial))["observation"]
        self.assertTrue(obs["eligible"])
        self.assertLess(obs["metrics"]["target_pp"], -30)
        self.assertFalse(obs["win"])

    async def test_no_effect_counts_and_inputs_do_not(self):
        none = await self.post(self.trial("a"))
        self.assertTrue(none["observation"]["eligible"])
        self.assertFalse(none["observation"]["win"])
        self.assertEqual((await self.post(self.trial("c")))["observation"]["code"], "conditions")
        self.assertEqual(
            (await self.client.get("/api/trials/1/effects")).json()["effects"]["groups"][0]["n"], 1
        )

    async def test_rear_axis_and_driven_differential(self):
        trial = {
            "a": self.drive(left=True),
            "b": self.drive("b", left=True),
            "restored": self.drive("a2", left=True),
            "intent": "setup",
            "setting": setting("diff_accel_rear", 60, 63),
        }
        result = await self.post(trial)
        self.assertEqual(result["observation"]["axis"], "rear")
        self.assertEqual(result["effects"]["groups"][0]["unit"], "%")
        self.assertEqual(result["effects"]["groups"][0]["delta"], 3)
