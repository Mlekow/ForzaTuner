"""Deterministic recorder tests. All datagrams originate here or in sample_packet()."""

import asyncio
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.check_capture import check_capture
from src.telemetry import recording
from src.telemetry.listener import TelemetryListener
from src.telemetry.packet import parse_packet
from src.telemetry.recording import Recorder, iter_file
from src.telemetry.store import TelemetryStore
from src.tuning.review import sample_packet


class RecordingTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(temp) / "recordings"
        self.recorder = Recorder(self.folder)
        self.addCleanup(self.recorder.stop)

    def test_armed_only_and_idle_restarts(self):
        r = self.recorder
        r.receive(sample_packet(0))
        self.assertEqual(r.list_recordings(), [])
        self.assertFalse(r.status()["active"])
        self.assertFalse(self.folder.exists())
        first = r.start()["id"]
        with self.assertRaises(RuntimeError):
            r.start()
        with self.assertRaises(RuntimeError):
            list(r.iter_packets(first))
        self.assertEqual(r.list_recordings(), [])
        empty = r.stop()
        self.assertEqual(empty["packets"], 0)
        self.assertEqual(empty, r.stop())
        r.receive(sample_packet(1))
        second = r.start()["id"]
        self.assertNotEqual(first, second)
        r.receive(sample_packet(2))
        self.assertEqual(r.stop()["packets"], 1)
        self.assertEqual(list(r.iter_packets(first)), [])
        self.assertEqual([p for _, p in r.iter_packets(second)], [sample_packet(2)])
        self.assertEqual({it["id"] for it in r.list_recordings()}, {first, second})

    def test_monotonic_timing_raw_bytes_run_changes_and_cli(self):
        r = self.recorder
        packets = [sample_packet(0), sample_packet(0), b"x" * 331, b"", sample_packet(25)]
        with patch.object(recording.time, "monotonic_ns", return_value=1000) as clock:
            key = r.start()["id"]
            for i, p in enumerate(packets):
                clock.return_value = 1000 + 1_000_000_001 * i
                r.receive(p)
                if i < 2:
                    r.mark_run("first")
                elif i == 4:
                    r.mark_run("second")
            meta = r.stop()
        self.assertFalse(meta["active"])
        self.assertFalse(meta["incomplete"])
        self.assertIsNone(meta["error"])
        self.assertEqual((meta["packets"], meta["invalid_sizes"], meta["duration_ms"]), (5, 2, 4001))
        path = r.recording_path(key)
        self.assertEqual(path.stat().st_size, meta["bytes"])
        self.assertEqual(
            list(iter_file(path)), [(1_000_000_001 * i, data) for i, data in enumerate(packets)]
        )
        reopened = Recorder(self.folder)
        self.assertEqual(reopened.info(key)["runs"], [[0, "first"], [4_000_000_004, "second"]])
        self.assertNotIn("runs", reopened.list_recordings()[0])
        summary = check_capture(path)
        self.assertEqual((summary["records"], summary["invalid"], summary["skipped_active"]), (5, 2, 1))
        self.assertEqual(summary["vehicles"][0]["runs"], 2)
        self.assertIn("2 invalid", summary["warnings"][0])

    def test_hours_of_elapsed_time_indexed_seek_inclusive_end(self):
        r = self.recorder
        # Advance the host clock three hours, independently of the game's clock.
        with patch.object(recording.time, "monotonic_ns", return_value=0) as clock:
            key = r.start()["id"]
            for i in range(3601):
                clock.return_value = 3_000_000_000 * i
                r.receive(sample_packet(i))
            result = r.stop()
        self.assertEqual(result["duration_ms"], 10_800_000)
        self.assertEqual(result["packets"], 3601)
        start = 3_000_000_000 * 3599
        with patch.object(recording, "iter_file", wraps=iter_file) as read:
            found = list(r.iter_packets(key, start, start + 3_000_000_000))
            self.assertGreater(read.call_args.kwargs["offset"], 1_000_000)
        self.assertEqual([parse_packet(p).timestamp_ms for t, p in found], [13599, 13600])
        self.assertEqual(list(r.iter_packets(key, start, start)), [found[0]])

    def test_tied_host_ticks_keep_distinct_run_boundaries(self):
        r = self.recorder
        with patch.object(recording.time, "monotonic_ns", return_value=42):
            key = r.start()["id"]
            for name in ("first", "first", "second"):
                r.receive(b"x")
                r.mark_run(name)
            result = r.stop()
        self.assertEqual(result["clock_ties"], 2)
        self.assertEqual(result["elapsed_ms"], result["duration_ms"])
        self.assertEqual([ns for ns, _ in r.iter_packets(key)], [0, 1, 2])
        self.assertEqual(r.info(key)["runs"], [[0, "first"], [2, "second"]])

    def test_missing_metadata_and_torn_tail_recover_complete_records_only(self):
        r = self.recorder
        key = r.start()["id"]
        for i in range(3):
            r.receive(sample_packet(i))
        r.mark_run("demo")
        r.stop()
        path = r.recording_path(key)
        raw = path.read_bytes()
        for cut in (1, 324 + 1):
            path.write_bytes(raw[:-cut])
            meta = r.info(key)
            self.assertEqual(meta["packets"], 2)
            self.assertTrue(meta["incomplete"])
            self.assertIn("Truncated", meta["error"])
            self.assertEqual(meta["runs"], [])
            self.assertEqual([p for _, p in r.iter_packets(key)], [sample_packet(0), sample_packet(1)])
        path.write_bytes(raw)
        path.with_suffix(".fh6raw.json").unlink()
        self.assertEqual(r.info(key)["packets"], 3)
        self.assertTrue(r.info(key)["incomplete"])
        self.assertEqual(len(list(r.iter_packets(key, 1))), 3)

    def test_corrupt_payload_header_and_nonrecording_paths(self):
        r = self.recorder
        key = r.start()["id"]
        r.receive(sample_packet(0))
        r.stop()
        path = r.recording_path(key)
        for bad in ("", ".", "..", "a" * 32, str(path), key + ".fh6raw", "x/" + key):
            with self.assertRaises(FileNotFoundError):
                r.info(bad)
        broken = bytearray(path.read_bytes())
        broken[-10] ^= 1
        path.write_bytes(broken)
        with self.assertRaisesRegex(ValueError, "Corrupt"):
            list(r.iter_packets(key))
        path.write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "header"):
            r.info(key)
        self.assertTrue(r.list_recordings()[0]["incomplete"])

    def test_overflow_never_blocks_receive_or_marks_dropped_run(self):
        r = Recorder(self.folder, queue_size=1)
        gate = threading.Event()
        write = r._write

        def blocked(session, stream):
            gate.wait(timeout=3)
            write(session, stream)

        with patch.object(r, "_write", blocked):
            key = r.start()["id"]
            try:
                r.receive(b"a")
                r.mark_run("first")
                r.receive(b"b")
                r.mark_run("dropped")
                self.assertEqual(r.status()["dropped"], 1)
            finally:
                gate.set()
                result = r.stop()
        self.assertTrue(result["incomplete"])
        self.assertEqual(result["packets"], 1)
        self.assertEqual([run for _, run in r.info(key)["runs"]], ["first"])
        self.assertEqual([p for _, p in r.iter_packets(key)], [b"a"])

    def test_storage_failure_surfaces_and_allows_restart(self):
        r = self.recorder
        with patch.object(recording.os, "fsync", side_effect=OSError("volume unavailable")):
            key = r.start()["id"]
            r.receive(sample_packet(0))
            result = r.stop()
        self.assertFalse(result["active"])
        self.assertTrue(result["incomplete"])
        self.assertIn("volume unavailable", result["error"])
        self.assertTrue(r.info(key)["incomplete"])
        self.assertEqual(len(list(r.iter_packets(key))), 1)
        self.assertTrue(r.start()["active"])

    def test_corrupt_json_rebuild_without_writing_new_metadata(self):
        r = self.recorder
        key = r.start()["id"]
        r.receive(b"payload")
        r.stop()
        sidecar = r.recording_path(key).with_suffix(".fh6raw.json")
        meta = json.loads(sidecar.read_text())
        self.assertEqual(meta["id"], key)
        for changes in ({"runs": [None]}, {"index": [[0, -1]]}, {"packets": "unknown"}):
            sidecar.write_text(json.dumps(meta | changes))
            self.assertTrue(r.info(key)["incomplete"])
            self.assertEqual([p for _, p in r.iter_packets(key, 1)], [b"payload"])
        sidecar.write_text("{")
        self.assertTrue(r.info(key)["incomplete"])
        self.assertEqual(sidecar.read_text(), "{")


class RecordingListenerTest(unittest.IsolatedAsyncioTestCase):
    async def test_loopback_records_wire_bytes_before_parse_or_deduplication(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        recorder = Recorder(folder)
        listener = TelemetryListener(host="127.0.0.1", port=0)
        live = TelemetryStore()
        listener.on_datagram = recorder.receive
        listener.on_frame = lambda run_id, f: recorder.mark_run(run_id)
        wire = [b"bad", bytes(324), sample_packet(0), sample_packet(0), sample_packet(25)]
        with patch("src.telemetry.listener.store", live):
            task = asyncio.create_task(listener.start())
            try:
                await asyncio.sleep(0)
                key = recorder.start()["id"]
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    for payload in wire:
                        sock.sendto(payload, ("127.0.0.1", listener.port))
                async with asyncio.timeout(3):
                    while listener.stats["packets_received"] < len(wire):
                        if task.done():
                            await task
                        await asyncio.sleep(0.01)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                await asyncio.to_thread(recorder.stop)
        self.assertEqual(len(live.get_history()), 2)
        self.assertEqual([p for _, p in recorder.iter_packets(key)], wire)
        self.assertEqual(recorder.info(key)["runs"][0][1], live.snapshot(30).run_id)
