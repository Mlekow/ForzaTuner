"""A/B/A measurements include no-slip passes and never follow B's event."""

from copy import deepcopy
from dataclasses import replace
from math import nan
from unittest import TestCase

from src.telemetry.packet import TelemetryData, WheelData
from src.tuning.corners import find_corners
from src.tuning.measurement import BINS, motion_grid, response_delta
from src.tuning.review import sample_window


class MeasurementTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = [sample_window(label).frames for label in ("a", "b", "a2")]
        cls.corners = [find_corners(frames) for frames in cls.frames]
        cls.grids = [
            motion_grid(frames, corners[0])
            for frames, corners in zip(cls.frames, cls.corners, strict=True)
        ]
        cls.distance = cls.corners[0][0]["event"]["distance_pct"]

    def test_sample_different_slip_durations_do_not_imply_different_motion(self):
        self.assertEqual(self.corners[0][0]["direction"], "right")
        self.assertEqual(len(self.grids[0]), 20)
        self.assertEqual(self.grids[0][5]["q"], 9.7)
        self.assertEqual(response_delta(self.grids, self.distance), (0.0, 0.0))
        self.assertIsNone(self.grids[0][-1])  # insufficient bend left for a full 200 ms
        left = motion_grid(self.frames[0], self.corners[0][1])
        self.assertGreater(left[10]["steer"], 0)
        self.assertGreater(left[10]["beta"], 0)

    def test_no_event_in_b_still_measures_the_same_location(self):
        for scale, delta in ((1.1, 10), (0.8, -20)):
            with self.subTest(scale=scale):
                frames = [replace(f, tire_slip_angle=WheelData()) for f in self.frames[1]]
                for f in frames:
                    if 12850 <= f.timestamp_ms < 13550:
                        f.angular_velocity_y *= scale
                        f.acceleration_x *= scale
                bend = find_corners(frames)[0]
                self.assertIsNone(bend["event"])
                grids = [self.grids[0], motion_grid(frames, bend), self.grids[2]]
                self.assertEqual(response_delta(grids, self.distance), (delta, 0.0))

    def test_distance_edge_and_time_weighted_partial_intervals(self):
        # v=10+10t m/s over 2s. Half the 40m is reached at 1.236s, not 1s.
        frames = []
        for t in range(0, 2001, 40):
            speed = 10 + 0.01 * t
            frames.append(
                TelemetryData(
                    timestamp_ms=t,
                    is_race_on=1,
                    speed_ms=speed,
                    velocity_z=speed,
                    steer=40,
                    gear=3,
                    angular_velocity_y=0.35,
                    acceleration_x=0.35 * speed,
                    accel=255 if t >= 1360 else 0,
                )
            )
        bend = {"start_ms": 0, "end_ms": 2000, "direction": "right", "clean": True, "complete": True}
        grid = motion_grid(frames, bend)
        self.assertEqual(grid[10]["throttle"], 38.0)  # 76 of 200 ms on throttle

    def test_bad_window_is_not_replaced_by_a_nearby_valid_one(self):
        for changes in ({"gear": 4}, {"clutch": 26}, {"roll": 0.5}, {"angular_velocity_y": -1}):
            with self.subTest(changes=changes):
                frames = [
                    replace(f, **changes) if f.timestamp_ms == 13200 else f for f in self.frames[1]
                ]
                b = motion_grid(frames, self.corners[1][0])
                self.assertIsNotNone(b[6])
                self.assertIsNone(b[5])
                self.assertEqual(
                    response_delta([self.grids[0], b, self.grids[2]], self.distance), (None, None)
                )

    def test_bend_requires_clean_full_coverage(self):
        bend = self.corners[0][0]
        frames = [f for f in self.frames[0] if bend["start_ms"] <= f.timestamp_ms <= bend["end_ms"]]
        self.assertEqual(motion_grid(frames, bend), self.grids[0])
        for partial in (frames[:30] + frames[33:], frames[1:], frames[:-1], frames[:30] + frames[29:]):
            self.assertEqual(motion_grid(partial, bend), [None] * BINS)
        for flag in ("complete", "clean"):
            self.assertEqual(motion_grid(frames, {**bend, flag: False}), [None] * BINS)

    def test_compare_to_mean_of_two_baselines_and_round_to_nearest_edge(self):
        grids = deepcopy(self.grids)
        for g, q, beta in zip(grids, (9.5, 12, 10.5), (1.25, 0.5, 1.75), strict=True):
            g[5].update(q=q, beta=beta)
        self.assertEqual(response_delta(grids, 22.5), (20.0, -1.0))
        self.assertEqual(response_delta(grids, 27.4), (20.0, -1.0))
        self.assertEqual(response_delta(grids, 27.5), (0.0, 0.0))

    def test_unmatched_inputs_and_baseline_drift_suppress_both_outputs(self):
        for index, changes in (
            (1, {"gear": 4}),
            (1, {"speed": 100}),  # less than 5 km/h but more than 5%
            (1, {"throttle": 22}),
            (1, {"brake": 9}),
            (1, {"steer": 51}),
            (1, {"q": nan}),
            (2, {"q": 11}),
            (2, {"beta": 0.76}),
        ):
            with self.subTest(changes=changes):
                grids = deepcopy(self.grids)
                grids[index][5].update(changes)
                self.assertEqual(response_delta(grids, self.distance), (None, None))
        for distance in (nan, -1, 100, None):
            self.assertEqual(response_delta(self.grids, distance), (None, None))
        for bad in (None, self.grids[:2], [self.grids[0], [], None]):
            self.assertEqual(response_delta(bad, self.distance), (None, None))
