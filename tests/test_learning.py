"""Counterexamples for time ordering, driver matching and personalized setup advice."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from src.api import server
from src.api.learning import LiveLearning
from src.db import baselines, database
from src.telemetry.packet import WheelData
from src.telemetry.store import TelemetryStore
from src.tuning.learning import BendCollector, evaluate, extract, prepare_history
from src.tuning.review import sample_window


def pass_frames(lap=0, ordinal=42, normal_q=None):
    frames = sample_window("a").frames[:280]
    for f in frames:
        f.car_ordinal = ordinal
        if normal_q is not None:
            f.tire_slip_angle = WheelData(0.5, 0.45, 0.4, 0.35)
            if 12850 <= f.timestamp_ms < 13550:
                f.acceleration_x = normal_q * f.velocity_z**2 / 1000
                f.angular_velocity_y = f.acceleration_x / f.velocity_z
        f.timestamp_ms += lap * 7000
        f.current_race_time += lap * 7
    return frames


def bend(frames):
    detector = BendCollector()
    (window,) = [payload for f in frames for payload in detector.feed("one", f)]
    return extract(*window)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.c, self.x, _, self.reason = bend(pass_frames())
        self.clean = dict(self.x, q=12.8)

    def check(self, history):
        return evaluate(self.c, self.x, [], self.reason, history)

    def test_only_one_nearest_input_match_per_bend(self):
        one = self.check([[self.clean] * 300])
        self.assertEqual((one["status"], one["count"], one["ranges"]), ("learning", 1, None))
        # The poor control match has an apparently perfect response.
        candidates = [dict(self.x, steer=self.x["steer"] + 3), self.clean]
        votes = self.check([candidates] * 30)
        self.assertEqual((votes["count"], votes["status"]), (15, "push"))
        self.assertEqual(votes["ranges"]["q"]["median"], 12.8)

    def test_keyboard_pulse_and_opposite_or_unmatched_contexts_cannot_vote(self):
        for k, v in {
            "direction": -1,
            "gear": 4,
            "speed": 120,
            "steer": 60,
            "steer_in": 50,
            "swing": 100,
            "brake_in": 45,
            "phase": 0.55,
            "throttle": 70,
            "temp": 55,
        }.items():
            with self.subTest(k=k):
                self.assertEqual(self.check([[dict(self.clean, **{k: v})]] * 8)["count"], 0)

    def test_mad_floor_one_outlier_and_wide_scatter(self):
        band = self.check([[self.clean]] * 4 + [[dict(self.clean, q=70)]])
        self.assertEqual(band["status"], "push")
        self.assertAlmostEqual(band["ranges"]["q"]["low"], 11.264)
        self.assertEqual(
            self.check([[dict(self.x, q=v)] for v in (6, 8, 11, 14, 16)])["status"], "unstable"
        )
        self.assertEqual(self.check([[self.x]] * 5)["status"], "typical")

    def test_screen_all_contexts_not_just_the_probe(self):
        abnormal = dict(self.clean, q=5)
        accepted, reason, priors = prepare_history(
            123, 456, [self.clean, abnormal], "learned", [(i, i + 1, [self.clean]) for i in range(5)]
        )
        self.assertEqual((accepted, reason, len(priors)), ([self.clean], "learned", 5))

    def test_rear_needs_two_abnormal_metrics_and_independent_motion_support(self):
        d = BendCollector()
        windows = [pair for f in sample_window("a").frames for pair in d.feed("x", f)]
        c, x, _, reason = extract(*windows[1])
        for q, beta, status in [(11, 0, "rotation"), (11, 1.3, "unusual"), (20, 0, "unusual")]:
            history = [[dict(x, q=q, beta=beta)]] * 5
            result = evaluate(c, x, [], reason, history)
            self.assertEqual(result["status"], status)
            self.assertFalse(result["accepted"])
        c["dynamics"]["motion"]["state"] = "conflict"
        self.assertEqual(evaluate(c, x, [], reason, [[dict(x, q=11, beta=0)]] * 5)["status"], "unusual")

    def test_quality_and_boundary_filters(self):
        for field in (
            "clutch",
            "hand_brake",
            "angular_velocity_y",
            "tire_temp",
            "tire_slip_ratio",
            "suspension_travel",
        ):
            frames = pass_frames(normal_q=12.8)
            for f in frames:
                if field in ("tire_temp", "suspension_travel"):
                    getattr(f, field).fl = 0
                elif field == "tire_slip_ratio":
                    f.tire_slip_ratio.fr = 1.7
                else:
                    setattr(f, field, 0 if field == "angular_velocity_y" else 200)
            with self.subTest(field=field):
                self.assertFalse(bend(frames)[2])
        d = BendCollector()
        self.assertFalse(
            [
                a
                for f in pass_frames(normal_q=12.8)
                for a in d.feed("before" if f.timestamp_ms < 14000 else "after", f)
            ]
        )

    def test_current_observation_cannot_train_during_freeze_or_demo(self):
        c, x, pts, reason = bend(pass_frames(normal_q=12.8))
        self.assertTrue(evaluate(c, x, pts, reason, [])["accepted"])
        self.assertFalse(evaluate(c, x, pts, reason, [], enabled=False)["accepted"])
        self.assertFalse(evaluate(c, x, pts, reason, [], demo=True)["accepted"])


class LiveBaselineTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(tmp) / "garage.db"))
        self.store = self.enterContext(patch.object(server, "store", TelemetryStore()))
        await database.init_db()
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://localhost")
        )
        self.learn = LiveLearning(0)
        self.worker = asyncio.create_task(self.learn.work())
        server.app.state.learning = self.learn

    async def asyncTearDown(self):
        await self.learn.queue.put(None)
        await self.worker
        del server.app.state.learning

    async def drive(self, lap, car=42, q=None):
        for f in pass_frames(lap, car, q):
            run = self.store.update(f)
            if run:
                self.learn.receive(run, f)
        await self.learn.queue.join()
        self.assertFalse(self.learn.error)
        data = (await self.client.get("/api/tune/review?seconds=7")).json()
        return {
            "run_id": data["run_id"],
            "car": data["car"],
            "corner": data["corners"][-1],
            "demo": False,
        }

    async def control(self, label="default", enabled=True):
        res = await self.client.post("/api/learning", json={"label": label, "enabled": enabled})
        self.assertEqual(res.status_code, 200)
        return res.json()

    async def decision(self, a, b):
        res = await self.client.post("/api/tune/compare", json={"a": a, "b": b, "intent": "repeat"})
        self.assertEqual(res.status_code, 200)
        return res.json()["attribution"]

    async def test_validation_freeze_travels_with_job_without_changing_learning_settings(self):
        first = await self.drive(0, 42, 12.8)
        for f in pass_frames(1, 42, 12.8):
            run = self.store.update(f)
            if run:
                self.learn.receive(run, f, freeze=True)
        await self.learn.queue.join()
        car = first["car"]
        self.assertTrue(baselines.status(car)["enabled"])
        self.assertEqual(baselines.status(car)["stored"], 1)
        self.assertEqual(baselines.status(car)["last"], "frozen")
        await self.drive(2, 42, 12.8)
        self.assertEqual(baselines.status(car)["stored"], 2)

    async def test_two_cars_same_observed_slip_different_setup_decisions(self):
        for ordinal, normal, status in [(42, 12.8, "personal_test"), (43, 9.7, "personal_hold")]:
            for i in range(5):
                p = await self.drive(i, ordinal, normal)
                ref = p["corner"]["benchmark"]
                self.assertEqual((ref["stored"], ref["count"], ref["status"]), (i, i, "learning"))
            a = await self.drive(5, ordinal)
            b = await self.drive(6, ordinal)
            self.assertEqual(a["corner"]["benchmark"]["count"], 5)
            self.assertFalse(b["corner"]["benchmark"]["accepted"])
            for item in (a, b):
                item["corner"]["benchmark"] = {"status": "push", "count": 999, "ranges": {"q": {}}}
            result = await self.decision(a, b)
            self.assertEqual(result["status"], status)
            if ordinal == 42:
                self.assertEqual(result["adjustment"]["prior_matches"], [5, 5])
                self.assertEqual(result["adjustment"]["step"], -1)
                self.assertEqual(result["adjustment"]["reference_ranges"]["q"]["median"], 12.8)
            else:
                self.assertIsNone(result["adjustment"])
            diagnostic = (await self.client.get("/api/tune/diagnose?seconds=7")).json()
            self.assertEqual(diagnostic["understeer"]["benchmark"]["count"], 5)

    async def test_no_self_future_replay_or_read_side_effects(self):
        first = await self.drive(0, q=12.8)
        for i in range(1, 6):
            last = await self.drive(i, q=12.8)
        self.assertEqual(last["corner"]["benchmark"]["status"], "typical")
        for endpoint in ("review?seconds=60", "analyze?seconds=60", "diagnose?seconds=60"):
            view = (await self.client.get("/api/tune/" + endpoint)).json()
            self.assertEqual(view["corners"][0]["benchmark"], first["corner"]["benchmark"])
        demo = (await self.client.get("/api/tune/review?sample=a")).json()
        self.assertEqual([c["benchmark"]["status"] for c in demo["corners"]], ["push", "rotation"])
        replay = await self.drive(0, q=12.8)
        self.assertNotEqual(first["run_id"], replay["run_id"])
        self.assertFalse(replay["corner"]["benchmark"]["accepted"])
        self.assertEqual((await self.client.get("/api/learning")).json()["stored"], 6)
        await database.init_db()
        self.assertEqual(baselines.status(first["car"])["stored"], 6)

    async def test_label_freeze_identity_and_reset_are_scoped(self):
        a = await self.drive(0, q=12.8)
        car = a["car"]
        for k, v in {"pi": 880, "ordinal": 46, "class": "A", "drivetrain": "AWD"}.items():
            self.assertEqual(baselines.status(dict(car, **{k: v}))["stored"], 0)
        old = await self.drive(1)
        self.assertEqual((await self.control("Wet"))["stored"], 0)
        await self.drive(2, q=12.8)
        new = await self.drive(3)
        self.assertEqual((await self.decision(old, new))["status"], "profile_mismatch")
        self.assertEqual((await self.control("Wet", False))["stored"], 1)
        frozen = await self.drive(4, q=12.8)
        self.assertEqual(frozen["corner"]["benchmark"]["reason"], "frozen")
        self.assertEqual(frozen["corner"]["benchmark"]["count"], 1)
        for req in (dict(car, label="default"), dict(car, label="Wet", pi=500)):
            self.assertEqual((await self.client.post("/api/learning/reset", json=req)).status_code, 409)
        self.assertEqual(
            (await self.client.post("/api/learning/reset", json=dict(car, label="Wet"))).json()[
                "stored"
            ],
            0,
        )
        self.assertEqual((await self.control())["stored"], 1)
        self.assertFalse((await self.client.get("/api/trials")).json())

    async def test_stale_jobs_cannot_resurrect_a_reset_profile(self):
        frames = pass_frames(normal_q=12.8)
        for f in frames:
            self.store.update(f)
        job = (self.store.snapshot(1).run_id, frames, 12400, 0)
        baselines.record(*job)
        baselines.record(*job)
        car = frames[0].to_dict()["car"]
        self.assertEqual(baselines.status(car)["stored"], 1)
        await self.learn.change("default", True, car)
        baselines.record(*job)
        self.assertEqual(baselines.status(car)["stored"], 0)

    async def test_reset_does_not_promote_two_old_pins_to_generic_trials(self):
        a, b = await self.drive(1), await self.drive(2)
        self.assertEqual((await self.decision(a, b))["status"], "front_arb")
        await self.learn.change("default", True, a["car"])
        verdict = await self.decision(a, b)
        self.assertEqual(verdict["status"], "personal_hold")
        self.assertIsNone(verdict["adjustment"])

    async def test_configuration_validation(self):
        for label in (" ", "a" * 33, "a\nb"):
            res = await self.client.post("/api/learning", json={"label": label, "enabled": True})
            self.assertEqual(res.status_code, 422)
