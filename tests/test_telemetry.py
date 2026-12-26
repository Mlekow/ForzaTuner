"""Protocol and time-window regressions independent of the packet format string."""

import asyncio
import math
import socket
import struct
import unittest
from unittest.mock import patch

from src.telemetry.listener import TelemetryListener
from src.telemetry.packet import PACKET_SIZE, TelemetryData, parse_packet
from src.telemetry.store import TelemetryStore


def packet():
    p = bytearray(324)
    struct.pack_into("<iIfff", p, 0, 1, 4200, 8000, 900, 7200)
    struct.pack_into("<3f", p, 20, 9.81, 0, -4.905)
    struct.pack_into("<4i", p, 132, 0, 0, 1, 0)
    struct.pack_into("<4f", p, 164, 0.2, 0.2, 0.1, 0.1)
    struct.pack_into("<5iI2f", p, 212, 3482, 6, 967, 1, 8, 26, 2.5, 12.0)
    struct.pack_into("<6f", p, 244, 1, 2, 3, 30, 150000, 456)
    struct.pack_into("<4f", p, 268, 176, 194, 212, 32)
    struct.pack_into("<7f", p, 284, 2, 0.9, 2300, 60, 61, 62, 123)
    struct.pack_into("<H6B3b", p, 312, 512, 3, 127, 32, 4, 5, 6, -71, 90, 45)
    return p


class PacketTest(unittest.TestCase):
    def test_independent_offsets_and_units(self):
        self.assertEqual(PACKET_SIZE, 324)
        f = parse_packet(packet())
        self.assertAlmostEqual(f.g_force_lateral, 1, places=5)
        self.assertAlmostEqual(f.g_force_longitudinal, -0.5, places=5)
        self.assertAlmostEqual(f.tire_slip_angle.fl, 0.2)
        self.assertEqual(f.wheel_in_puddle.rl, 1)
        self.assertEqual(
            (f.car_name, f.car_class_name, f.drivetrain_name), ("McLaren 765LT", "R", "RWD")
        )
        self.assertEqual((f.car_group, f.smashable_vel_diff, f.smashable_mass), (26, 2.5, 12))
        self.assertEqual((f.position_z, f.speed_kmh, f.power_watts), (3, 108, 150000))
        self.assertEqual(f.tire_temp.to_dict(), {"fl": 80, "fr": 90, "rl": 100, "rr": 0})
        self.assertEqual((f.lap_number, f.last_lap, f.current_race_time), (512, 61, 123))
        self.assertEqual(
            (f.race_position, f.accel, f.brake, f.clutch, f.hand_brake, f.gear, f.steer),
            (3, 127, 32, 4, 5, 6, -71),
        )
        self.assertIsNone(f.to_dict()["tire"]["wear"])

    def test_no_padding_or_nonfinite(self):
        for length in (0, 232, 323, 325, 331, 344, 4096):
            self.assertIsNone(parse_packet(bytes(length)))
        for v in (math.inf, -math.inf, math.nan):
            p = packet()
            struct.pack_into("<f", p, 256, v)
            self.assertIsNone(parse_packet(p))
        self.assertEqual(TelemetryData(engine_max_rpm=900, engine_idle_rpm=900).rpm_percent, 0)


def frame(ms, car=3482, pi=900):
    return TelemetryData(timestamp_ms=ms, car_ordinal=car, car_pi=pi, is_race_on=1, speed_ms=25)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.store = TelemetryStore()

    def test_time_window_at_125_hz(self):
        for ts in range(0, 65001, 8):
            self.store.update(frame(ts))
        self.assertEqual(self.store.get_history(60)[0].timestamp_ms, 5000)
        self.assertEqual(len(self.store.get_history(30)), 3751)

    def test_duplicate_reorder_restart_and_car_change(self):
        for ms in [3000, 3010, 3010, 3005]:
            self.store.update(frame(ms))
        self.assertEqual(len(self.store.get_history()), 2)
        for f in [frame(0), frame(20, car=21), frame(40, car=21, pi=901), frame(5000, car=21, pi=901)]:
            old = self.store.snapshot(10).run_id
            self.store.update(f)
            self.assertNotEqual(old, self.store.snapshot(10).run_id)
            self.assertEqual(self.store.get_history(), [f])

    def test_pause_keeps_evidence_for_review_only(self):
        self.store.update(frame(1000))
        self.store.update(TelemetryData())
        self.assertFalse(self.store.is_connected)
        self.assertEqual(self.store.snapshot(20).metadata()["source"], "last_run")
        self.assertEqual(self.store.get_latest().timestamp_ms, 1000)
        self.store.update(frame(1010))
        self.assertEqual(len(self.store.get_history()), 1)

    @patch("src.telemetry.store.time.monotonic")
    def test_duplicate_does_not_keep_feed_alive(self, clock):
        clock.return_value = 0
        self.store.update(frame(100))
        clock.return_value = 4
        self.store.update(frame(100))
        self.assertFalse(self.store.is_connected)
        self.store.update(frame(120))
        self.assertEqual(self.store.get_history()[0].timestamp_ms, 120)


class ReceiverTest(unittest.IsolatedAsyncioTestCase):
    async def test_loopback_and_rejection(self):
        local = TelemetryStore()
        listener = TelemetryListener(host="127.0.0.1", port=0)
        with patch("src.telemetry.listener.store", local):
            task = asyncio.create_task(listener.start())
            try:
                await asyncio.sleep(0)
                self.assertTrue(listener.stats["listening"])
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    for p in (bytes(331), packet()):
                        sock.sendto(p, ("127.0.0.1", listener.port))
                async with asyncio.timeout(3):
                    while not local.is_connected:
                        await asyncio.sleep(0.01)
                self.assertEqual(local.get_latest().speed_kmh, 108)
                self.assertEqual(listener.stats["packets_received"], 2)
                self.assertEqual(listener.stats["packets_parsed"], 1)
            finally:
                listener.stop()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self.assertFalse(listener.stats["listening"])
