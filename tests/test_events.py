"""Regression cases where the order of a driver action and a slide matters."""

import unittest

from src.telemetry.packet import WheelData
from src.tuning.analyzer import analyze_telemetry
from src.tuning.corners import find_corners
from src.tuning.review import review, sample_window
from tests.test_review import bend


def onset_frames(at=600, rear=False):
    frames = bend(0.5, 1.4) if rear else bend()
    for f in frames:
        if f.timestamp_ms < at:
            f.tire_slip_angle = WheelData()
    return frames


class EventTest(unittest.TestCase):
    def test_lift_just_outside_corner_and_at_threshold(self):
        for release in (180, 200, 220):
            frames = onset_frames(260, rear=True)
            for f in frames:
                if f.timestamp_ms < release:
                    f.accel = 220
            (c,) = find_corners(frames)
            self.assertEqual(c["test"], "lift")
            self.assertEqual(c["event"]["lift_ms"], 260 - release)
            self.assertEqual(c["event"]["offset_ms"], 60)

    def test_correction_after_slide_is_not_a_trigger(self):
        frames = onset_frames(600, rear=True)
        for f in frames:
            if 1300 <= f.timestamp_ms <= 1420:
                f.accel = 220
        (c,) = find_corners(frames)
        self.assertIsNone(c["event"]["lift_ms"])
        self.assertNotEqual(c["test"], "lift")

    def test_first_sustained_slide_overrides_majority_phase(self):
        frames = onset_frames(400)
        for f in frames:
            if f.timestamp_ms < 1000:
                f.brake = 180
        (c,) = find_corners(frames)
        self.assertEqual(c["phase"], "coast")
        self.assertEqual(c["test"], "entry")
        self.assertGreater(c["event"]["brake_pct"], 70)

    def test_release_before_slip_and_unobserved_onset(self):
        frames = onset_frames(700)
        for f in frames:
            f.brake = 170 if f.timestamp_ms < 500 else 0
        (c,) = find_corners(frames)
        self.assertEqual(c["test"], "release")
        self.assertEqual(c["event"]["brake_release_ms"], 200)
        frames = bend()
        frames[9].tire_slip_angle = frames[10].tire_slip_angle
        (c,) = find_corners(frames)
        self.assertTrue(c["event"]["preexisting"])
        self.assertEqual(c["test"], "repeat")

    def test_short_spikes_and_missing_frames(self):
        frames = bend()
        for i, f in enumerate(frames):
            if i % 2:
                f.tire_slip_angle = WheelData()
        (c,) = find_corners(frames)
        self.assertIsNone(c["event"])
        self.assertEqual(c["test"], "repeat")
        frames = onset_frames()
        del frames[31:40]
        (c,) = find_corners(frames)
        self.assertFalse(c["clean"])
        self.assertEqual(c["test"], "signal")

    def test_kerb_during_threshold_dip_cannot_create_two_valid_runs(self):
        frames = bend()
        frames[55].acceleration_x = 0
        frames[55].hand_brake = 255
        report = analyze_telemetry(frames)
        self.assertIsNone(report.overall_score)
        self.assertEqual(len(report.corners), 2)
        self.assertTrue(all(not c["complete"] and not c["clean"] for c in report.corners))

    def test_speed_disagreement_local_to_one_bend(self):
        window = sample_window("a")
        for f in window.frames:
            if 12400 <= f.timestamp_ms < 15100:
                f.velocity_z = 0
        report = review(window)
        self.assertFalse(report["quality"]["suspect"])
        first, second = report["corners"]
        self.assertEqual(first["test"], "signal")
        self.assertFalse(first["clean"])
        self.assertTrue(second["clean"])

    def test_profiles_weight_distance_not_frame_count(self):
        for step in (10, 20, 40):
            frames = bend(step=step)
            for f in frames:
                f.brake = 255 if f.timestamp_ms < 800 else 0
                f.steer = -127
            (c,) = find_corners(frames)
            p = c["profile"]
            self.assertAlmostEqual(p["length_m"], 54)
            self.assertEqual(p["steer"], [-100] * 20)
            self.assertEqual(p["brake"][:8], [100] * 6 + [66.7, 0])

    def test_trace_keeps_exact_event_even_when_downsampled(self):
        result = review(sample_window("a"), trace=True)
        stamps = {f["timestamp_ms"] for f in result["trace"]}
        self.assertLessEqual(len(stamps), 361)
        for corner in result["corners"]:
            self.assertIn(corner["start_ms"] + corner["event"]["offset_ms"], stamps)
        self.assertIn(result["start_ms"], stamps)
        self.assertIn(result["end_ms"], stamps)
