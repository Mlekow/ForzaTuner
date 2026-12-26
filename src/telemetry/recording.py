"""Local, opt-in recording at the UDP boundary, independent of the live window.

FTU1 is little endian. The file starts with magic + UTC Unix nanoseconds.
Every datagram has a monotonic offset from Start (ns), payload size and CRC32
of the preceding two fields plus the unmodified bytes. No network addresses
are saved. A JSON sidecar holds the seek index and live run boundaries. The
binary stream remains readable after an interrupted write or missing sidecar.
"""

from __future__ import annotations

import json
import os
import queue
import re
import struct
import threading
import time
import zlib
from bisect import bisect_left
from collections.abc import Iterator
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from .packet import PACKET_SIZE

MAGIC = b"FTU1"
_HEADER = struct.Struct("<4sQ")
_RECORD = struct.Struct("<QH")
_CRC = struct.Struct("<I")
_INDEX_NS = 5_000_000_000
_ID = re.compile(r"[0-9a-f]{32}")
Packet = tuple[int, bytes]


def _create(path):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    return os.fdopen(os.open(path, flags, 0o600), "wb")


def _header(stream):
    raw = stream.read(_HEADER.size)
    if len(raw) != _HEADER.size or raw[:4] != MAGIC:
        raise ValueError("Invalid FTU1 recording header")
    return _HEADER.unpack(raw)[1]


def _records(stream):
    previous = -1
    while prefix := stream.read(_RECORD.size):
        checksum = stream.read(_CRC.size)
        if len(prefix) != _RECORD.size or len(checksum) != _CRC.size:
            raise EOFError("Truncated final packet header")
        elapsed, size = _RECORD.unpack(prefix)
        payload = stream.read(size)
        if len(payload) != size:
            raise EOFError("Truncated final UDP payload")
        if _CRC.pack(zlib.crc32(payload, zlib.crc32(prefix))) != checksum or elapsed < previous:
            raise ValueError(f"Corrupt recording near byte {stream.tell()}")
        previous = elapsed
        yield elapsed, payload


def iter_file(
    path: Path, start_ns: int = 0, end_ns: int | None = None, *, offset: int = _HEADER.size
) -> Iterator[Packet]:
    """Read complete datagrams in arrival order. Only a torn final packet is ignored."""
    with path.open("rb") as stream:
        _header(stream)
        stream.seek(offset)
        try:
            for elapsed, payload in _records(stream):
                if end_ns is not None and elapsed > end_ns:
                    return
                if elapsed >= start_ns:
                    yield elapsed, payload
        except EOFError:
            return


def _empty(recording_id=None, started_ns=None):
    return {
        "id": recording_id,
        "active": False,
        "started_at": (
            datetime.fromtimestamp(started_ns / 1e9, UTC).isoformat() if started_ns else None
        ),
        "duration_ms": 0,
        "elapsed_ms": 0,
        "packets": 0,
        "bytes": _HEADER.size if recording_id else 0,
        "invalid_sizes": 0,
        "clock_ties": 0,
        "dropped": 0,
        "incomplete": False,
        "error": None,
    }


def _account(meta, index, elapsed, size):
    if not index or elapsed - index[-1][0] >= _INDEX_NS:
        index.append([elapsed, meta["bytes"]])
    meta["packets"] += 1
    meta["bytes"] += _RECORD.size + _CRC.size + size
    meta["duration_ms"] = (elapsed + 999_999) // 1_000_000
    meta["invalid_sizes"] += size != PACKET_SIZE


@lru_cache(maxsize=4)
def _recover(path, file_size, mtime_ns):
    """Inventory polling should not rescan hours of data after a power loss."""
    with path.open("rb") as stream:
        meta = _empty(path.stem, _header(stream))
        index = []
        meta.update(incomplete=True, error="Missing or stale recording metadata")
        try:
            for elapsed, payload in _records(stream):
                _account(meta, index, elapsed, len(payload))
        except EOFError as exc:
            meta["error"] = str(exc)
        meta.update(elapsed_ms=meta["duration_ms"], bytes=file_size, runs=[], index=index)
        return meta


def _valid_metadata(info, path, stat):
    if not isinstance(info, dict) or not _empty().keys() <= info.keys():
        return False
    counts = (
        "duration_ms",
        "elapsed_ms",
        "packets",
        "bytes",
        "invalid_sizes",
        "clock_ties",
        "dropped",
    )
    if not all(type(info[k]) is int and info[k] >= 0 for k in counts):
        return False
    if (
        info["id"] != path.stem
        or info["bytes"] != stat.st_size
        or info.get("mtime_ns") != stat.st_mtime_ns
        or info["active"] is not False
        or not isinstance(info["started_at"], str)
        or datetime.fromisoformat(info["started_at"]).tzinfo is None
        or not isinstance(info["incomplete"], bool)
        or not (info["error"] is None or isinstance(info["error"], str))
        or not isinstance(info.get("index"), list)
        or not isinstance(info.get("runs"), list)
    ):
        return False
    # A broken auxiliary file must not change game identity or redirect a clip.
    for key in ("index", "runs"):
        last = -1
        for entry in info[key]:
            if not isinstance(entry, list) or len(entry) != 2:
                return False
            stamp, value = entry
            if type(stamp) is not int or not last < stamp <= info["duration_ms"] * 1_000_000:
                return False
            if key == "index":
                if type(value) is not int or not _HEADER.size <= value < stat.st_size:
                    return False
            elif not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
                return False
            last = stamp
    return True


def inspect_file(path: Path) -> dict:
    """Load the index or reconstruct its seek points from the complete prefix."""
    stat = path.stat()
    sidecar = path.with_suffix(".fh6raw.json")
    if sidecar.is_file() and not sidecar.is_symlink():
        try:
            with sidecar.open(encoding="utf-8") as source:
                info = json.load(source)
            if _valid_metadata(info, path, stat):
                return info
        except (ValueError, OSError):
            pass
    return _recover(path, stat.st_size, stat.st_mtime_ns)


def _save(path, meta):
    target = path.with_suffix(".fh6raw.json")
    temp = target.with_suffix(".json.tmp")
    with _create(temp) as stream:
        stream.write(json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8"))
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(target)


class _Session:
    def __init__(self, path, queue_size):
        self.path = path
        self.queue = queue.Queue(maxsize=queue_size)
        self.started_ns = time.time_ns()
        self.origin = time.monotonic_ns()
        self.meta = _empty(path.stem, self.started_ns)
        self.meta["active"] = True
        self.index = []
        self.runs = []
        self.last_stamp = -1
        self.last_arrival = None
        self.accepting = True
        self.offered = 0

    def elapsed_ms(self):
        ns = max(self.last_stamp, time.monotonic_ns() - self.origin)
        return (ns + 999_999) // 1_000_000


class Recorder:
    """One writer per session. The receive callback never waits for disk or queue space."""

    def __init__(self, directory: Path, *, queue_size: int = 4096):
        if queue_size < 1:
            raise ValueError("Queue size must be positive")
        self.directory = Path(directory)
        self._queue_size = queue_size
        self._control = threading.Lock()
        self._lock = threading.Lock()
        self._session = None
        self._worker = None

    def status(self) -> dict:
        with self._lock:
            session = self._session
            if session is None:
                return _empty()
            result = session.meta.copy()
            if session.accepting:
                result["elapsed_ms"] = session.elapsed_ms()
            return result

    def start(self, *, validation: dict | None = None, profile: str | None = None) -> dict:
        with self._control:
            if self._worker and self._worker.is_alive():
                raise RuntimeError("A recording is already active")
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = self.directory / (uuid4().hex + ".fh6raw")
            session = _Session(path, self._queue_size)
            if profile:
                session.meta["profile"] = profile
            if validation is not None:
                session.meta["validation"] = validation
            stream = _create(path)
            try:
                stream.write(_HEADER.pack(MAGIC, session.started_ns))
                stream.flush()
                worker = threading.Thread(
                    target=self._write, args=(session, stream), name="fh6-recorder", daemon=True
                )
                worker.start()
            except Exception:
                stream.close()
                path.unlink(missing_ok=True)
                raise
            with self._lock:
                self._session = session
                self._worker = worker
            return self.status()

    def receive(self, payload: bytes) -> None:
        session = self._session
        if session is None or not session.accepting:
            return
        with self._lock:
            if not session.accepting:
                return
            elapsed = time.monotonic_ns() - session.origin
            # Run markers use the arrival stamp as their key, even on coarse clocks.
            if elapsed <= session.last_stamp:
                elapsed = session.last_stamp + 1
                session.meta["clock_ties"] += 1
            session.last_stamp = elapsed
            session.offered += 1
            try:
                session.queue.put_nowait((elapsed, bytes(payload)))
                session.last_arrival = elapsed
            except queue.Full:
                session.last_arrival = None
                session.meta["dropped"] += 1
                session.meta["incomplete"] = True

    def mark_stage(self, recording_id, expected, arm, value):
        """Append a boundary on the datagram clock. Never move a previous mark."""
        with self._lock:
            session = self._session
            if not session or not session.accepting or session.meta["id"] != recording_id:
                raise RuntimeError("Recording changed")
            plan = session.meta.get("validation")
            if not plan or len(plan["markers"]) != expected:
                raise RuntimeError("Validation stage changed")
            if session.last_stamp < plan["markers"][-1]["ns"]:
                raise RuntimeError("No data in this stage")
            stamp = max(session.last_stamp + 1, time.monotonic_ns() - session.origin)
            mark = {"ns": stamp, "arm": arm, "value": value}
            # Replace the list so previously returned status snapshots stay immutable.
            session.meta["validation"] = {**plan, "markers": [*plan["markers"], mark]}
            # Preserve the ordering even if the host clock has coarse resolution.
            session.last_stamp = stamp - 1
        return self.status()

    def mark_run(self, run_id: str) -> bool:
        """Called on the same receive loop after live acceptance, return whether learning is frozen."""
        session = self._session
        if session is None or not session.accepting:
            return False
        with self._lock:
            if session.accepting and session.last_arrival is not None:
                if not session.runs or session.runs[-1][1] != run_id:
                    session.runs.append([session.last_arrival, run_id])
                session.last_arrival = None
            return "validation" in session.meta

    def stop(self) -> dict:
        with self._control:
            with self._lock:
                session = self._session
                if session and session.accepting:
                    session.meta["elapsed_ms"] = session.elapsed_ms()
                    session.accepting = False
                    try:
                        session.queue.put_nowait(None)
                    except queue.Full:
                        pass  # The writer is already awake. It drains the full queue before exiting.
            if self._worker:
                self._worker.join()
            return self.status()

    def _write(self, session, stream):
        meta = session.meta
        try:
            with stream:
                last_sync = time.monotonic()
                while session.accepting or not session.queue.empty():
                    try:
                        item = session.queue.get(timeout=1)
                    except queue.Empty:
                        item = ()
                    if item is None:
                        break
                    if item:
                        elapsed, payload = item
                        prefix = _RECORD.pack(elapsed, len(payload))
                        crc = _CRC.pack(zlib.crc32(payload, zlib.crc32(prefix)))
                        stream.write(prefix + crc + payload)
                        with self._lock:
                            _account(meta, session.index, elapsed, len(payload))
                    if time.monotonic() - last_sync >= 1:
                        stream.flush()
                        os.fsync(stream.fileno())
                        last_sync = time.monotonic()
                stream.flush()
                os.fsync(stream.fileno())
            _save(
                session.path,
                {
                    **meta,
                    "active": False,
                    "mtime_ns": session.path.stat().st_mtime_ns,
                    "index": session.index,
                    "runs": session.runs,
                },
            )
        # This is the terminal worker boundary. All failures must reach the
        # HUD and disable enqueueing, even if the rest of the app keeps running.
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                if session.accepting:
                    meta["elapsed_ms"] = session.elapsed_ms()
                session.accepting = False
                meta.update(error=str(exc), incomplete=True)
                meta["dropped"] = session.offered - meta["packets"]
        finally:
            with self._lock:
                meta["active"] = False

    def recording_path(self, recording_id: str) -> Path:
        if not isinstance(recording_id, str) or not _ID.fullmatch(recording_id):
            raise FileNotFoundError("No such recording")
        with self._lock:
            if (
                self._session
                and self._session.meta["active"]
                and self._session.path.stem == recording_id
            ):
                raise RuntimeError("Stop recording before replay")
        path = self.directory / (recording_id + ".fh6raw")
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError("No such recording")
        return path

    def info(self, recording_id: str) -> dict:
        meta = inspect_file(self.recording_path(recording_id))
        return {k: v for k, v in meta.items() if k not in ("index", "mtime_ns")}

    def list_recordings(self) -> list[dict]:
        results = []
        for path in self.directory.glob("*.fh6raw"):
            try:
                info = self.info(path.stem)
            except (OSError, RuntimeError):
                continue
            except ValueError as exc:
                info = _empty(path.stem)
                info.update(error=str(exc), incomplete=True, bytes=path.stat().st_size)
            info.pop("runs", None)
            results.append(info)
        return sorted(results, key=lambda r: r["started_at"] or "", reverse=True)

    def iter_packets(
        self, recording_id: str, start_ns: int = 0, end_ns: int | None = None
    ) -> Iterator[Packet]:
        path = self.recording_path(recording_id)
        offset = _HEADER.size
        if start_ns:
            index = inspect_file(path)["index"]
            position = bisect_left(index, start_ns, key=lambda pair: pair[0])
            if position:
                offset = index[position - 1][1]
        yield from iter_file(path, start_ns, end_ns, offset=offset)
