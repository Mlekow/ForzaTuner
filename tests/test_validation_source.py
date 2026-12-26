"""Synthetic raw A/A templates and later recording evidence. No measured effects."""

import struct
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

from src.telemetry.recording import Recorder
from src.tuning.measurement import motion_grid, response_delta
from src.tuning.replay import open_replay
from src.tuning.validation_source import validation_visits
from src.tuning.visits import discover_visits
from tests.test_replay import lap_packet


class ValidationSource(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.recorder = Recorder(Path(folder), queue_size=8000)
        self.baseline = self.record(2, name="a" * 32)

    def record(self, count, modify=None, name="b" * 32):
        key = self.recorder.start()["id"]
        try:
            for ms in range(0, count * 15000, 25):
                packet = bytearray(lap_packet(ms))
                marker = modify(packet, *divmod(ms, 15000)) if modify else None
                self.recorder.receive(packet)
                self.recorder.mark_run(marker or name)
        finally:
            self.assertEqual(self.recorder.stop()["dropped"], 0)
        return open_replay(self.recorder, key)

    def test_trial_frames_and_grid_survive_the_loss_of_the_b_symptom(self):
        def change(packet, lap, t):
            if lap == 1:
                struct.pack_into("<2f", packet, 164, 0.7, 0.7)

        trial = self.record(3, change)
        with patch.object(trial, "clip", side_effect=AssertionError("never build a plotted trace")):
            rows = validation_visits(self.baseline, 2, trial)
        self.assertEqual([r["index"] for r in rows], [0, 2, 4])
        self.assertEqual([r["run"]["corner"]["bias"] for r in rows], ["front", "none", "front"])
        for i, r in enumerate(rows):
            self.assertFalse(r["reasons"])
            self.assertEqual(r["run"]["run_id"], "b" * 32)
            self.assertNotIn("samples", r)
            first = 10000 + i * 15000
            times = {f.timestamp_ms - first: ns for ns, f in trial.iter_frames(0, first, first + 7000)}
            self.assertEqual(r["arrival_ns"], times[2000])
            self.assertEqual(r["end_ns"], times[6000])
            self.assertLessEqual(times[2375], r["gate_start_ns"])
            self.assertLessEqual(r["gate_start_ns"], times[2425])
            self.assertLessEqual(times[5575], r["gate_end_ns"])
            self.assertLessEqual(r["gate_end_ns"], times[5625])
        onset = rows[0]["run"]["corner"]["event"]["distance_pct"]
        self.assertEqual(response_delta([r["grid"] for r in rows], onset), (0.0, 0.0))
        frames = [f for _, f in trial.iter_frames(0, 25000, 32000)]
        self.assertEqual(rows[1]["grid"], motion_grid(frames, rows[1]["run"]["corner"]))
        with patch("src.tuning.validation_source.motion_grid", side_effect=AssertionError("P1")):
            self.assertNotIn("grid", discover_visits(trial, 0)[0])

    def test_missing_axle_cannot_masquerade_as_a_quiet_turn_or_hide_a_cost(self):
        def change(packet, lap, t):
            # Leave the straight and the closing zero-duration tick intact.
            if 2400 <= t < 5600:
                if lap in (0, 1) or t == 3350:
                    struct.pack_into("<2f", packet, 164, 0, 0)
                if lap in (0, 2) or t == 3350:
                    struct.pack_into("<2f", packet, 172, 0, 0)
                if lap == 4:
                    struct.pack_into("<4f", packet, 164, 0.01, -0.01, 0.02, 0.03)

                # One dead tire channel halves the computed axle average.
                if lap in (5, 6):
                    struct.pack_into("<f", packet, 164 if lap == 5 else 176, 0)

        trial = self.record(7, change)
        front, rear = "slip_front_missing", "slip_rear_missing"
        expected = [[front, rear], [front], [rear], [], [], [front], [rear]]
        for rows in (validation_visits(self.baseline, 0, trial), discover_visits(trial, 6)):
            self.assertEqual([r["reasons"] for r in rows], expected)
            self.assertEqual(rows[4]["run"]["corner"]["bias"], "none")

    def test_does_not_recenter_on_the_trial_route(self):
        def move(packet, lap, t):
            x = struct.unpack_from("<f", packet, 244)[0]
            struct.pack_into("<f", packet, 244, x + 7)

        trial = self.record(1, move)
        self.assertFalse(discover_visits(trial, 0)[0]["reasons"])
        # Index 2 is an A/A bend. There is no trial bend with that index.
        rows = validation_visits(self.baseline, 2, trial)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["reasons"], ["line"])
        self.assertEqual(rows[0]["max_m"], 7)
        self.assertEqual(rows[0]["index"], 0)
        for bad in (False, -1, 4):
            with self.assertRaises(ValueError):
                validation_visits(self.baseline, bad, trial)

    def test_no_eligible_trial_template_needed(self):
        def erase(packet, lap, t):
            struct.pack_into("<f", packet, 20, 0)

        trial = self.record(2, erase)
        self.assertEqual(trial.bends, [])
        for target in (0, 1):
            rows = validation_visits(self.baseline, target, trial)
            self.assertEqual(len(rows), 2)
            for r in rows:
                self.assertEqual(r["reasons"], ["missed"])
                self.assertIsNone(r["grid"])
                self.assertLess(r["arrival_ns"], r["gate_start_ns"])
                self.assertLess(r["gate_end_ns"], r["end_ns"])
            self.assertLess(rows[0]["end_ns"], rows[1]["arrival_ns"])

    def test_split_pause_disturbance_and_change_of_pi_keep_their_slots(self):
        def change(packet, lap, t):
            if lap == 0 and t == 2100:
                packet[318] = 255
            if lap == 1 and t == 3725:
                struct.pack_into("<f", packet, 20, 0)
            if lap == 2 and t >= 4050:
                # Rewind just the game clock across the pause.
                struct.pack_into("<I", packet, 4, t)
                return "c" * 32
            if lap == 3:
                struct.pack_into("<i", packet, 220, 899)
                return "d" * 32
            if lap == 4:
                return "e" * 32

        trial = self.record(5, change)
        rows = validation_visits(self.baseline, 0, trial)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["reasons"], ["disturbed"])
        self.assertEqual(rows[0]["signals_ms"], {"handbrake": -300})
        self.assertEqual(rows[1]["reasons"], ["split"])
        self.assertIn("split", rows[2]["reasons"])
        self.assertIn("car", rows[3]["reasons"])
        self.assertEqual(rows[4]["reasons"], [])
        arrivals = [ns for ns, _ in self.recorder.iter_packets(trial.id)]
        for i in (1, 2):
            self.assertIsNone(rows[i]["grid"])
            self.assertEqual(rows[i]["arrival_ns"], arrivals[(i * 15000 + 2000) // 25])
            self.assertEqual(rows[i]["end_ns"], arrivals[(i * 15000 + 6000) // 25])
        for a, b in pairwise(rows):
            self.assertLess(a["end_ns"], b["arrival_ns"])
