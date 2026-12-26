"""Index local recordings in one pass. Decode only a bounded slice for playback."""

from __future__ import annotations

import threading
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache

from src.telemetry.packet import parse_packet
from src.telemetry.store import TelemetryStore, Window

from .corners import MAX_GAP_MS, find_corners, turn_direction
from .inputs import CONTEXT_MS, MAX_INPUT_GAP_MS
from .matching import match_bends
from .review import review

CLIP_MS = 60000


@dataclass
class Segment:
    run_id: str
    car: dict
    start_ms: int
    end_ms: int
    first_ns: int
    last_ns: int
    recorded_us: int
    count: int = 0
    gaps: int = 0
    anchors: list = field(default_factory=list)

    def add(self, stamp, elapsed):
        self.gaps += stamp - self.end_ms > MAX_GAP_MS
        self.count += 1
        self.end_ms, self.last_ns = stamp, elapsed
        if not self.anchors or stamp - self.anchors[-1][0] >= 1000:
            self.anchors.append((stamp, elapsed))

    def describe(self):
        return {
            "run_id": self.run_id,
            "recorded_us": self.recorded_us,
            "car": self.car,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "arrival_ms": self.first_ns // 1_000_000,
            "frames": self.count,
            "gaps": self.gaps,
        }


class _Batches:
    """Cut only between maneuvers. Retain the detector's leading and trailing guards."""

    def __init__(self, start):
        self.frames = []
        self.floor = start
        self.cut = None

    def add(self, f):
        t = f.timestamp_ms
        if self.cut is None and t - self.floor >= 20000 and self.frames:
            prior = self.frames[-1]
            side = turn_direction(f)
            if not side or side != turn_direction(prior) or t - prior.timestamp_ms > MAX_GAP_MS:
                self.cut = t
            elif t - self.floor > 20000 + CLIP_MS:
                # An unbroken >60 s turn cannot be pinned as a real trial. Never
                # promote one of its slices. The raw timeline remains available.
                self.cut = t
        self.frames.append(f)
        if self.cut is not None and t - self.cut > MAX_INPUT_GAP_MS:
            return self.flush(self.cut)
        return []

    def flush(self, stop=None):
        result = []
        for c in find_corners(self.frames):
            if c["start_ms"] < self.floor or (stop is not None and c["start_ms"] >= stop):
                continue
            if c["duration_ms"] <= CLIP_MS:
                compact = {k: c[k] for k in ("start_ms", "end_ms", "direction", "complete", "clean")}
                compact["profile"] = {k: c["profile"][k] for k in ("points", "resolved", "length_m")}
                result.append(compact)
        if stop is not None:
            self.frames = [f for f in self.frames if f.timestamp_ms >= stop - CONTEXT_MS]
            self.floor, self.cut = stop, None
        return result


class Replay:
    def __init__(self, recorder, recording_id):
        self.recorder = recorder
        self.id = recording_id
        self.info = recorder.info(recording_id)
        self.segments = []
        self.bends = []
        self.invalid = self.ignored = 0
        self._scan()

    def _scan(self):
        # Use original arrival time for stale detection, not the indexing speed.
        # A compact fallback id cannot masquerade as a verified original run.
        epoch = int(datetime.fromisoformat(self.info["started_at"]).timestamp() * 1000000)
        markers = dict(self.info.pop("runs", []))
        first_accepted = min(markers, default=0)
        local = TelemetryStore(history_seconds=1)
        token = pending = None

        def keep(corners):
            self.bends.extend((len(self.segments) - 1, c) for c in corners)

        for ns, payload in self.recorder.iter_packets(self.id):
            f = parse_packet(payload)
            if f is None:
                self.invalid += 1
                continue
            # A recording can start mid-drive on a duplicate or reordered packet.
            # The receiver marks the first actually accepted packet, not the first bytes.
            if ns < first_accepted:
                self.ignored += 1
                continue
            if ns in markers:
                local = TelemetryStore(history_seconds=1)
            accepted = local.update(f, now=ns / 1e9)
            if accepted is None:
                self.ignored += 1
                continue
            t = f.timestamp_ms
            if accepted != token:
                if pending is not None:
                    keep(pending.flush())
                token = accepted
                rid = markers.get(ns) if not self.info["incomplete"] else None
                rid = rid or f"replay-{self.id}-{len(self.segments)}"
                at = epoch + ns // 1000
                if self.segments:
                    at = max(at, self.segments[-1].recorded_us + 1)
                self.segments.append(Segment(rid, f.to_dict()["car"], t, t, ns, ns, at))
                pending = _Batches(t)
            self.segments[-1].add(t, ns)
            keep(pending.add(f))
        if pending is not None:
            keep(pending.flush())

    def timeline(self, reference=None):
        rows = []
        candidates = []
        for i, c in self.bends:
            rows.append({"segment": i, **{k: v for k, v in c.items() if k != "profile"}})
            s = self.segments[i]
            candidates.append(
                {
                    "run_id": s.run_id,
                    "recorded_us": s.recorded_us,
                    "car": s.car,
                    "demo": False,
                    "corner": c,
                }
            )
        matching = None
        if reference:
            # Legacy browser pins may predate the host timestamp. Within this
            # recording the original run marker still fixes their order.
            for s in self.segments:
                if s.run_id == reference["run_id"]:
                    reference = dict(reference, recorded_us=s.recorded_us)
                    break
            matching = match_bends(reference, candidates)
            matching["excluded"] = dict(
                Counter(reason for entry in matching.pop("rejected") for reason in entry["reasons"])
            )
        return {
            "recording": self.info,
            "invalid": self.invalid,
            "ignored": self.ignored,
            "segments": [s.describe() for s in self.segments],
            "bends": rows,
            "matching": matching,
        }

    def iter_frames(self, segment: int, begin: int, end: int):
        """Yield original arrival times and unthinned frames in one segment (game ms)."""
        s = self.segments[segment]
        begin = max(begin, s.start_ms)
        if begin > min(end, s.end_ms):
            return
        cursor = bisect_right(s.anchors, begin, key=lambda a: a[0]) - 1
        first_ns = s.anchors[cursor][1]
        last = s.anchors[cursor][0] - 1
        for ns, raw in self.recorder.iter_packets(self.id, first_ns, s.last_ns):
            f = parse_packet(raw)
            if f is None or not f.is_race_on or f.timestamp_ms <= last:
                continue
            last = f.timestamp_ms
            if last > end:
                break
            if last >= begin:
                yield ns, f

    def clip(self, segment: int, offset_ms: int, duration_ms: int) -> dict:
        if not 0 <= segment < len(self.segments):
            raise ValueError("No such driving segment")
        s = self.segments[segment]
        begin = s.start_ms + offset_ms
        if not s.start_ms <= begin <= s.end_ms or not 1 <= duration_ms <= CLIP_MS:
            raise ValueError("Invalid replay window")
        end = min(begin + duration_ms, s.end_ms)
        frames, times = [], []
        for ns, f in self.iter_frames(segment, begin, end):
            frames.append(f)
            times.append(ns)
        if not frames:
            raise ValueError("No driving frames in this interval")
        data = review(Window(frames, s.run_id, False, 0, s.recorded_us), trace=True, full_trace=True)
        for row, t in zip(data["trace"], times, strict=True):
            row["arrival_ns"] = t
        data.update(
            source="replay",
            seconds_since_update=None,
            replay={
                "recording_id": self.id,
                "segment": segment,
                "segment_start_ms": s.start_ms,
                "offset_ms": offset_ms,
                "duration_ms": end - begin,
                "incomplete": self.info["incomplete"],
                "dropped": self.info["dropped"],
                "invalid": self.invalid,
            },
        )
        return data


# Bound concurrent scans. Never cache raw frames, and invalidate on file changes.
_index_lock = threading.Lock()


@lru_cache(maxsize=2)
def _cached(recorder, recording_id, size, mtime, sidecar_mtime):
    return Replay(recorder, recording_id)


def open_replay(recorder, recording_id):
    path = recorder.recording_path(recording_id)
    stat = path.stat()
    sidecar = path.with_suffix(".fh6raw.json")
    revision = sidecar.stat().st_mtime_ns if sidecar.is_file() else None
    with _index_lock:
        return _cached(recorder, recording_id, stat.st_size, stat.st_mtime_ns, revision)
