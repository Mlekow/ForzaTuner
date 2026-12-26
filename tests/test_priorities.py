"""Same lateral symptom, different driver, wheel and chassis mechanisms."""

import unittest
from copy import deepcopy

import httpx

from src.api.server import Experiment, app
from src.telemetry.packet import WheelData
from src.tuning.corners import compare_experiment
from src.tuning.review import review, sample_window
from tests.test_attribution import experiment


def case(axis="rear", drive=1, mode="spin", phase=0):
    """Keep the two response windows fixed while changing one mechanism."""
    w = sample_window("a")
    start = 13150 if axis == "front" else 20600
    for f in w.frames:
        f.drivetrain = drive
        f.tire_slip_ratio = WheelData()
        if axis == "rear" and start <= f.timestamp_ms < 21250:
            f.accel = 0
        if mode == "lift" and start - 300 <= f.timestamp_ms < start:
            f.accel = 200
        if start <= f.timestamp_ms < start + 200:
            if mode == "lift":
                f.accel = 0
            inside, outside = ("fr", "fl") if axis == "front" else ("rl", "rr")
            if mode in ("spin", "both", "power", "unload", "shift", "missing", "outside", "opposite"):
                f.accel = 200
            if mode in ("spin", "both", "unload", "shift", "missing", "opposite"):
                setattr(f.tire_slip_ratio, inside, 1.35)
                setattr(f.wheel_rotation_speed, inside, 1.25 * getattr(f.wheel_rotation_speed, outside))
            if mode == "missing":
                f.wheel_rotation_speed = WheelData()
            if mode in ("both", "outside"):
                setattr(f.tire_slip_ratio, outside, 1.5)
            if mode == "opposite":
                setattr(f.tire_slip_ratio, "fl" if axis == "rear" else "rl", 1.5)
            if mode == "unload":
                setattr(f.suspension_travel, inside, 0.01)
            if mode == "compression":
                setattr(f.suspension_travel, inside if phase else outside, 0.99)
            if mode == "shift" and f.timestamp_ms >= start + 50:
                f.gear += 1
            if mode in ("brake", "brake_slip"):
                f.brake = 190
                f.accel = 0
                if mode == "brake_slip":
                    setattr(f.tire_slip_ratio, inside, -1.5)
            if mode == "no_yaw":
                f.angular_velocity_y = 0
    data = review(w)
    c = data["corners"][int(axis == "rear")]
    return {"corner": c, "car": data["car"], "run_id": "one", "demo": False}


def pair(a, b=None, intent="repeat"):
    b = deepcopy(a) if b is None else b
    b["run_id"] = "two"
    return Experiment(a=a, b=b, intent=intent).runs()


class SetupPriorityTest(unittest.TestCase):
    def check(self, axis, drive, mode, expected, cause, step=None):
        single = case(axis, drive, mode)
        self.assertEqual(single["corner"]["dynamics"]["cause"], cause)
        result = compare_experiment(**pair(single))["attribution"]
        adjustment = result["adjustment"]
        if not expected:
            self.assertIsNone(adjustment)
        else:
            self.assertEqual(
                (adjustment["key"], adjustment["axis"], adjustment["step"]), (expected, axis, step)
            )

    def test_problem_can_repeat_without_an_isolated_setup_change(self):
        for mode in ("both", "unload", "brake", "shift", "outside"):
            with self.subTest(mode=mode):
                check = compare_experiment(**pair(case(mode=mode)))["attribution"]
                self.assertEqual(check["status"], "hold")
                self.assertIsNone(check["adjustment"])

    def test_return_catches_new_wheelspin_even_without_a_lateral_event_in_b(self):
        for mode in ("inner", "both", "short"):
            with self.subTest(mode=mode):
                data = experiment()
                w = sample_window("b")
                for f in w.frames:
                    f.tire_slip_angle = WheelData()
                    if 15400 <= f.timestamp_ms < (15500 if mode == "short" else 15550):
                        f.tire_slip_ratio.rr = 1.3
                        f.wheel_rotation_speed.rr *= 1.3
                        if mode == "both":
                            f.tire_slip_ratio.rl = 1.3
                data["b"]["corner"] = review(w)["corners"][0]
                self.assertIsNone(data["b"]["corner"]["event"])
                result = compare_experiment(**Experiment(**data).runs())["return_check"]
                self.assertEqual(result["status"], "candidate" if mode == "short" else "tradeoff")
                self.assertEqual(result["new_power_slip"], [] if mode == "short" else ["rear_" + mode])

    def test_power_lock_depends_on_driven_axle_and_pattern(self):
        for axle, drive in (("rear", 1), ("rear", 2), ("front", 0), ("front", 2)):
            with self.subTest(axle=axle, drive=drive):
                self.check(axle, drive, "spin", "accel_up", "inside_spin", 2)
                self.check(axle, drive, "power", "accel_down", "power_balance", -2)
                self.check(axle, drive, "both", None, "axle_spin")
        self.check("front", 1, "spin", None, "throttle")
        self.check("rear", 0, "spin", None, "throttle")

    def test_suspension_and_shift_take_precedence(self):
        self.check("rear", 1, "unload", None, "extension")
        self.check("rear", 1, "shift", None, "shift")
        self.check("front", 1, "compression", "height", "compression", 1)
        c = case("front", 1, "compression")
        d = case("front", 1, "compression", phase=1)
        self.assertIsNone(compare_experiment(**pair(c, d))["attribution"]["adjustment"])

    def test_no_lock_step_without_clean_evidence(self):
        for mode in ("outside", "missing", "opposite"):
            self.check("rear", 1, mode, None, "traction")
        for intent in ("driver", "setup", "unknown"):
            self.assertIsNone(
                compare_experiment(**pair(case(), intent=intent))["attribution"]["adjustment"]
            )
        for alternate in (case(mode="power"), case(mode="both")):
            self.assertIsNone(compare_experiment(**pair(case(), alternate))["attribution"]["adjustment"])

    def test_braking_and_coast_are_distinct(self):
        for axis in ("front", "rear"):
            self.check(axis, 1, "brake", None, "braking")
            self.check(axis, 1, "brake_slip", "brakes", "brake_slip", -1)
        self.check("front", 0, "lift", "coast", "lift", -1)
        self.check("front", 1, "lift", None, "lift")
        # Mid-bend lift in the second demo is too late for the entry-specific test.
        self.check("rear", 1, "lift", None, "lift")

    def test_both_arb_directions_need_credible_motion(self):
        self.check("front", 1, "coast", "arb", "balance", -1)
        self.check("rear", 1, "coast", "arb", "balance", -1)
        self.check("rear", 1, "no_yaw", None, "balance")

    def test_old_reference_does_not_issue_a_setting(self):
        a = case("front", 1, "coast")
        b = deepcopy(a)
        a["corner"].pop("dynamics")
        result = compare_experiment(**pair(a, b))
        self.assertTrue(result["comparable"])
        self.assertEqual(result["attribution"]["status"], "motion")
        self.assertIsNone(result["attribution"]["adjustment"])


class PriorityApiTest(unittest.IsolatedAsyncioTestCase):
    async def test_compare_rebuilds_hypothesis_and_rejects_invalid_overlap(self):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            data = pair(case())
            for run in (data["a"], data["b"]):
                m = run["corner"]["dynamics"]
                m.update(cause="power_balance", priorities={"first": "Apply a different setup"})
                m["motion"]["state"] = "conflict"
            data["adjustment"] = {"step": 44}
            reply = await client.post("/api/tune/compare", json=data)
            self.assertEqual(reply.status_code, 200)
            self.assertEqual(reply.json()["attribution"]["adjustment"]["step"], 2)
            data["a"]["corner"]["dynamics"]["wheels"]["durations_ms"]["inner"] = 201
            self.assertEqual((await client.post("/api/tune/compare", json=data)).status_code, 422)
