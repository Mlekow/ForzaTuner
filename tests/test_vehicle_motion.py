"""Independent planar motion windows around the two synthetic FH6 slip events."""

from dataclasses import replace
from math import degrees, hypot
from unittest import TestCase

from src.telemetry.packet import WheelData
from src.tuning.corners import find_corners
from src.tuning.dynamics import body_response, wheel_evidence
from src.tuning.review import sample_window


def event_time(c):
    return c["start_ms"] + c["event"]["offset_ms"]


class VehicleMotionTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = sample_window("a").frames
        cls.front, cls.rear = find_corners(cls.frames)

    def motion(self, corner, *, yaw=0.5, outward=0, added_steer=0, step=25):
        """Prescribe r and lateral velocity independently. Preserve a_lat = u*r + dv/dt."""
        side = 1 if corner["direction"] == "right" else -1
        for ms in range(-200, 201, step):
            rate = yaw if ms >= 0 else 0.5
            vx = -side * outward * max(ms, 0) / 1000
            yield replace(
                self.frames[0],
                timestamp_ms=event_time(corner) + ms,
                speed_ms=hypot(20, vx),
                velocity_z=20,
                velocity_x=vx,
                gear=3,
                steer=side * (40 + (added_steer if ms >= 0 else 0)),
                angular_velocity_y=side * rate,
                acceleration_x=side * (20 * rate - (outward if ms >= 0 else 0)),
            )

    def test_steady_turn_is_not_itself_evidence_of_push(self):
        for step in (10, 25, 40):
            for extra, state in ((0, "neutral"), (10, "supported")):
                with self.subTest(step=step, extra=extra):
                    frames = list(self.motion(self.front, added_steer=extra, step=step))
                    result = body_response(frames, self.front)
                    self.assertEqual(result["state"], state)
                    self.assertAlmostEqual(result["before"]["yaw_dps"], degrees(0.5), places=3)
                    self.assertEqual(result["after"]["curvature"], 25)
                    self.assertEqual(result["max_residual_ms2"], 0)

    def test_rotation_requires_yaw_response_and_outward_velocity(self):
        for yaw, outward, expected in (
            (0.75, 0, "neutral"),
            (0.5, 5, "neutral"),
            (0.75, 5, "supported"),
        ):
            with self.subTest(yaw=yaw, outward=outward):
                result = body_response(list(self.motion(self.rear, yaw=yaw, outward=outward)), self.rear)
                self.assertEqual(result["state"], expected)
                self.assertEqual(result["max_residual_ms2"], 0)
        opposite = list(self.motion(self.front, yaw=0.75, outward=5))
        self.assertEqual(body_response(opposite, self.front)["state"], "conflict")

    def test_mirrored_motion_and_uniform_yaw_polarity(self):
        for c in (self.front, self.rear):
            direction = "left" if c["direction"] == "right" else "right"
            mirrored = [
                replace(
                    f,
                    steer=-f.steer,
                    velocity_x=-f.velocity_x,
                    acceleration_x=-f.acceleration_x,
                    angular_velocity_y=-f.angular_velocity_y,
                )
                for f in self.frames
            ]
            reference = body_response(self.frames, c)
            self.assertEqual(reference["state"], "supported")
            self.assertEqual(body_response(mirrored, dict(c, direction=direction)), reference)
            flipped = [replace(f, angular_velocity_y=-f.angular_velocity_y) for f in self.frames]
            self.assertEqual(body_response(flipped, c), reference)

    def test_bad_motion_or_missing_history_does_not_vote(self):
        frames = list(self.motion(self.front, added_steer=10))
        for change in (
            {"gear": 0},
            {"velocity_z": -20},
            {"velocity_z": 9, "speed_ms": 9, "acceleration_x": 4.5},
            {"angular_velocity_y": 0},
            {"roll": 0.5},
            {"acceleration_x": 4},
        ):
            with self.subTest(change=change):
                self.assertEqual(
                    body_response([replace(f, **change) for f in frames], self.front)["reason"], "motion"
                )
        swapped = [
            replace(f, angular_velocity_y=-0.5) if f.timestamp_ms >= event_time(self.front) else f
            for f in frames
        ]
        self.assertEqual(body_response(swapped, self.front)["reason"], "motion")
        for truncated in (frames[1:], frames[:-1], frames[:3] + frames[6:]):
            self.assertEqual(body_response(truncated, self.front)["reason"], "coverage")

    def test_offset_wheel_spikes_dont_become_axle_spin(self):
        left = wheel_evidence(self.frames, self.rear)
        self.assertEqual(left["inside"], "rl")
        self.assertEqual(left["durations_ms"]["inner"], 200)
        onset = event_time(self.rear)
        for left_end, right_start, overlap in ((100, 100, 0), (125, 100, 25), (200, 0, 200)):
            frames = []
            for f in self.frames:
                ms = f.timestamp_ms - onset
                ratios = WheelData(
                    rl=1.4 if ms < left_end else 0,
                    rr=1.3 if ms >= right_start else 0,
                )
                frames.append(replace(f, tire_slip_ratio=ratios))
            durations = wheel_evidence(frames, self.rear)["durations_ms"]
            self.assertEqual(durations["both"], overlap)
            self.assertEqual(durations["long_slip"], 200)

    def test_inner_spin_needs_a_faster_inside_wheel_and_continuous_power(self):
        onset = event_time(self.rear)
        frames = [f for f in self.frames if onset <= f.timestamp_ms <= onset + 200]
        same_speed = [replace(f, wheel_rotation_speed=WheelData(rl=90, rr=90)) for f in frames]
        self.assertEqual(wheel_evidence(same_speed, self.rear)["durations_ms"]["inner"], 0)
        frames[4] = replace(frames[4], clutch=255)
        result = wheel_evidence(frames, self.rear)["durations_ms"]
        self.assertEqual(result["shift"], 25)
        self.assertEqual(result["inner"], 100)

    def test_stepped_input_is_weighted_by_game_time(self):
        frames = list(self.motion(self.front, step=10))
        onset = event_time(self.front)
        # Sample the last half of the window at 20 Hz, the first half at 100 Hz.
        frames = [
            replace(f, steer=60) if f.timestamp_ms >= onset + 100 else f
            for f in frames
            if f.timestamp_ms < onset + 100 or (f.timestamp_ms - onset) % 50 == 0
        ]
        out = body_response(frames, self.front)
        self.assertAlmostEqual(out["after"]["steer_pct"], 50 * 100 / 127, places=3)

    def test_alternating_bad_yaw_cannot_cancel_out(self):
        frames = [
            replace(f, angular_velocity_y=float(i % 2))
            for i, f in enumerate(self.motion(self.front, added_steer=10))
        ]
        self.assertEqual(body_response(frames, self.front)["reason"], "motion")

    def test_export_preserves_high_resolution_windows_only_in_review(self):
        from src.tuning.review import review

        w = sample_window("a")
        self.assertNotIn("motion_windows", review(w, structured=True))
        data = review(w, trace=True)
        self.assertEqual(len(data["motion_windows"]), 2)
        self.assertLessEqual(len(data["trace"]), 361)
        for i, item in enumerate(data["motion_windows"]):
            onset = event_time(data["corners"][i])
            self.assertEqual(item["corner_index"], i)
            self.assertEqual(item["onset_ms"], onset)
            self.assertEqual(
                [f["timestamp_ms"] for f in item["frames"]], list(range(onset - 200, onset + 201, 25))
            )
            row = item["frames"][8]
            raw = next(f for f in w.frames if f.timestamp_ms == onset)
            self.assertEqual(row["angular_velocity_y"], raw.angular_velocity_y)
            self.assertEqual(row["wheel_rotation_speed"]["rl"], raw.wheel_rotation_speed.rl)
