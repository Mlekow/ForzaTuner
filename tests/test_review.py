from __future__ import annotations

import copy
import unittest
from dataclasses import replace

from src.telemetry.packet import TelemetryData, WheelData
from src.tuning.analyzer import analyze_telemetry, build_structured_diagnosis
from src.tuning.corners import compare_runs
from src.tuning.review import review, sample_window


def bend(front=1.35, rear=0.6, step=20):
    frames = []
    for t in range(0, 2201, step):
        f = TelemetryData(
            is_race_on=1,
            timestamp_ms=t,
            speed_ms=30,
            velocity_z=30,
            drivetrain=1,
            acceleration_x=8 if 200 <= t <= 2000 else 0,
            suspension_travel=WheelData(0.5, 0.5, 0.5, 0.5),
            tire_temp=WheelData(80, 80, 80, 80),
            tire_slip_angle=WheelData(front, -front, rear, -rear) if 200 <= t <= 2000 else WheelData(),
        )
        frames.append(f)
    return frames


def run(variant, index=0):
    data = review(sample_window(variant), sample=variant)
    return {"corner": data["corners"][index], "car": data["car"], "run_id": data["run_id"], "demo": True}


class DetectorTest(unittest.TestCase):
    def test_missing_data_never_perfect(self):
        for frames in (
            [],
            bend()[:10],
            bend()[:1] * 80,
            [replace(f, is_race_on=0) for f in bend()],
            [replace(f, speed_ms=2) for f in bend()],
        ):
            result = analyze_telemetry(frames)
            self.assertIsNone(result.overall_score)
            self.assertFalse(result.corners)

    def test_normalized_slip_no_fake_degrees(self):
        for front in (0.2, 1.0):
            data = build_structured_diagnosis(analyze_telemetry(bend(front, 0.1)))
            self.assertFalse(data["understeer"]["detected"])
            self.assertFalse(data["tire_heat"]["issues"])
        data = build_structured_diagnosis(analyze_telemetry(bend()))
        self.assertTrue(data["understeer"]["detected"])
        self.assertAlmostEqual(data["understeer"]["front_slip_norm"], 1.35)
        self.assertEqual(data["corners"][0]["test"], "repeat")

    def test_phase_before_setup_and_both_axles(self):
        for front, rear, throttle, brake, test in [
            (0.5, 1.4, 0, 0, "repeat"),
            (0.4, 1.4, 180, 0, "power"),
            (1.4, 0.4, 0, 180, "entry"),
            (1.6, 1.15, 0, 0, "both"),
        ]:
            frames = [replace(f, accel=throttle, brake=brake) for f in bend(front, rear)]
            result = analyze_telemetry(frames)
            self.assertEqual(result.corners[0]["test"], test)
            if test == "both":
                self.assertEqual([i.category for i in result.issues], ["mixed_slip"])

    def test_lift_and_limit(self):
        frames = bend(0.5, 1.4)
        for f in frames:
            if f.timestamp_ms < 500:
                f.tire_slip_angle = WheelData()
                f.accel = 220
        self.assertEqual(analyze_telemetry(frames).corners[0]["test"], "lift")
        for f in frames:
            f.accel = 0
            f.suspension_travel = WheelData(0.98, 0.03, 0.5, 0.5)
        result = build_structured_diagnosis(analyze_telemetry(frames))
        self.assertEqual(result["corners"][0]["test"], "travel")
        self.assertEqual(result["suspension"], {"bottoming": ["fl"], "topping": ["fr"]})

    def test_disturbance_and_truncation_block_setup(self):
        frames = bend()
        frames[20].hand_brake = 255
        report = analyze_telemetry(frames)
        self.assertEqual(report.corners[0]["test"], "unload")
        self.assertIsNone(report.overall_score)
        self.assertFalse(build_structured_diagnosis(report)["understeer"]["detected"])
        report = analyze_telemetry(bend()[15:])
        self.assertEqual(report.corners[0]["test"], "partial")
        self.assertIsNone(report.overall_score)

    def test_sample_rate_and_gate(self):
        for dt in (10, 20, 40):
            frames = bend(step=dt)
            for f in frames:
                if f.timestamp_ms >= 800:
                    f.tire_slip_angle = WheelData()
            (c,) = analyze_telemetry(frames).corners
            self.assertEqual(c["loss_ms"]["front"], 600)
            self.assertEqual(c["duration_ms"], 1800)
        frames = bend()
        frames[35:75] = []
        self.assertTrue(all(not c["complete"] for c in analyze_telemetry(frames).corners))

    def test_yaw_axis_and_slip_wheels(self):
        frames = bend()
        for i, f in enumerate(frames):
            f.acceleration_x = 0
            f.speed_ms = 60
            f.accel = 160
            f.tire_slip_ratio = WheelData(1.5, 1.5, 0.3, 0.3)
            f.angular_velocity_z = (-1) ** i
        r = build_structured_diagnosis(analyze_telemetry(frames))
        self.assertFalse(r["wheelspin"]["detected"])
        self.assertFalse(r["high_speed_instability"]["detected"])
        for i, f in enumerate(frames):
            f.angular_velocity_y = 0.12 * (-1) ** i
            f.tire_slip_ratio.rr = 1.2
        r = build_structured_diagnosis(analyze_telemetry(frames))
        self.assertTrue(r["wheelspin"]["detected"])
        self.assertTrue(r["high_speed_instability"]["detected"])

    def test_independent_speed_check_blocks_bad_layout(self):
        window = sample_window("a")
        self.assertFalse(review(window)["quality"]["suspect"])
        for f in window.frames:
            f.velocity_z = f.speed_ms / 10
        data = review(window, structured=True, trace=True)
        self.assertTrue(data["quality"]["suspect"])
        self.assertEqual(data["status"], "suspect")
        self.assertEqual(data["top_recommendations"], [])
        self.assertIsNone(data["overall_score"])
        self.assertTrue(data["trace"])

    def test_warm_tires_are_not_a_hard_failure(self):
        frames = bend(0.5, 0.5)
        for f in frames:
            f.tire_temp = WheelData(112, 112, 112, 112)
        self.assertEqual(analyze_telemetry(frames).issues, [])


class ComparisonTest(unittest.TestCase):
    def test_same_turn_reports_percentage_points(self):
        pair = compare_runs(run("a"), run("b"))
        self.assertTrue(pair["comparable"])
        self.assertEqual(pair["delta"]["front_pp"], -39.1)
        self.assertEqual(pair["cautions"], [])

    def test_mismatched_bends(self):
        a, b = run("a"), run("b")
        self.assertIn("overlap", compare_runs(a, a)["reasons"])
        self.assertIn("path", compare_runs(a, run("b", 1))["reasons"])
        for key, value, reason in [
            ("entry_kmh", 50, "speed"),
            ("clean", False, "disturbed"),
            ("path", [[0.0, 0.0, 0.0]] * 3, "path"),
            ("complete", False, "partial"),
        ]:
            other = copy.deepcopy(b)
            other["corner"][key] = value
            self.assertEqual(compare_runs(a, other)["reasons"], [reason])
        for key in ("ordinal", "pi", "drivetrain", "class"):
            other = copy.deepcopy(b)
            other["car"][key] = "different"
            self.assertEqual(compare_runs(a, other)["reasons"], ["car"])
        b["demo"] = False
        self.assertEqual(compare_runs(a, b)["reasons"], ["source"])

    def test_confounded_gain_flagged(self):
        a, b = run("a"), run("b")
        b["corner"].update(exit_kmh=100, throttle_pct=100, brake_pct=80, entry_temp_c=35)
        self.assertCountEqual(
            compare_runs(a, b)["cautions"], ["throttle_pct", "brake_pct", "entry_temp_c", "slower_exit"]
        )
