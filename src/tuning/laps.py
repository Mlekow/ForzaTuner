"""Verify observed start/finish crossings and compare complete circuits from raw FH6 frames.

A change of lap number alone is not a time measurement. A timed reference
requires two witnessed boundaries in one replay segment. Never close the
partial first or last lap using the best lap field or another segment.
"""

from __future__ import annotations

from bisect import bisect_left
from itertools import pairwise
from math import dist

from .corners import interference
from .inputs import _controls, speed_mismatch
from .measurement import MAX_GAP_MS
from .replay import Replay

STATIONS = 256
BINS = 100
LINE_M = 5.0
ROUTE_M = 12.0
CLOCK_TOLERANCE_MS = 50  # allow tick and timer rounding, not time lost in menus


def _point(f):
    return f.position_x, f.position_y, f.position_z


def _interpolate(a, b, fraction):
    return [x + (y - x) * fraction for x, y in zip(a, b, strict=True)]


def _boundary(prev, frame):
    """Check a forward counter tick and estimate the start line inside its sampling interval."""
    reasons = set()
    if frame.lap_number != prev.lap_number + 1:
        reasons.add("lap_counter")
    dt = frame.timestamp_ms - prev.timestamp_ms
    if dt > MAX_GAP_MS:
        reasons.add("lap_gap")
    elapsed = frame.current_lap * 1000
    if not 0 <= elapsed <= dt + 5 or prev.current_lap <= frame.current_lap:
        reasons.add("lap_clock")
    fraction = max(0.0, min(1.0, 1 - elapsed / dt))
    return reasons, _interpolate(_point(prev), _point(frame), fraction)


class _Path:
    """Retain a bounded polyline for one lap and a fixed number of landmarks on output."""

    def __init__(self, line):
        self.totals = [0.0] * 3
        self.samples = [(0.0, line, tuple(self.totals))]
        self.previous = line
        self.length = 0.0
        self.stride = 0.25

    def add(self, point, frame):
        step = dist(self.previous, point)
        for i, value in enumerate(_controls(frame)):
            self.totals[i] += step * value
        self.length += step
        self.previous = point
        if self.length - self.samples[-1][0] >= self.stride:
            self.samples.append((self.length, point, tuple(self.totals)))
            if len(self.samples) > 8192:
                self.samples = self.samples[::2]
                self.stride *= 2

    def _resample(self, count, field):
        points = [self.samples[0][field]]
        for i in range(1, count):
            station = self.length * i / count
            j = bisect_left(self.samples, station, key=lambda row: row[0])
            a, b = self.samples[j - 1], self.samples[j]
            points.append(_interpolate(a[field], b[field], (station - a[0]) / (b[0] - a[0])))
        points.append(self.samples[-1][field])
        return points

    def summary(self):
        if self.length < 100:
            return [], []
        if self.length > self.samples[-1][0]:
            self.samples.append((self.length, self.previous, tuple(self.totals)))
        points = self._resample(STATIONS, 1)
        # Integrate every source interval before any decimation. Differences
        # of the cumulative integrals give distance-weighted pedal/steer bins.
        edges = self._resample(BINS, 2)
        controls = [
            [round((y - x) * BINS / self.length, 1) for x, y in zip(a, b, strict=True)]
            for a, b in pairwise(edges)
        ]
        return [[round(x, 3) for x in p] for p in points], controls


def _step(prev, frame, reasons):
    dt = frame.timestamp_ms - prev.timestamp_ms
    if dt > MAX_GAP_MS:
        reasons.add("lap_gap")
    expected = (prev.speed_ms + frame.speed_ms) * dt / 2000
    actual = dist(_point(prev), _point(frame))
    if actual > 2 + min(0.16 * dt, 1.5 * expected):
        reasons.add("lap_motion")
    # A stopped interval contributes no distance to the input profile but
    # all its time to the lap clock. Never interpret it as a tuning gain.
    if frame.speed_ms <= 1 or (frame.gear == 0 and frame.velocity_z < 0) or speed_mismatch(frame):
        reasons.add("lap_motion")
    if any(interference(frame)):
        reasons.add("lap_disturbed")
    return expected, actual


class _Lap:
    def __init__(self, prev, guard_ns, start, ns, boundary):
        reasons, line = boundary
        self.start = start
        self.ns = ns
        self.guard_ns = guard_ns
        self.reasons = set(reasons)
        self.path = _Path(line)
        self.gears = set()
        self.max_brake = self.max_throttle = 0
        self.min_throttle = 255
        self.path.add(_point(start), prev)
        self.expected = self.actual = 0.0
        self.sample_ms = start.timestamp_ms
        _step(prev, start, self.reasons)

    def add(self, prev, frame, boundary):
        expected, actual = _step(prev, frame, self.reasons)
        # Count opportunities in the interval just driven. The sample past
        # the finish belongs to the following lap.
        if 1 <= prev.gear <= 10:
            self.gears.add(prev.gear)
        self.max_brake = max(self.max_brake, prev.brake)
        self.max_throttle = max(self.max_throttle, prev.accel)
        self.min_throttle = min(self.min_throttle, prev.accel)
        self.expected += expected
        self.actual += actual
        # Check sustained position freezes as well as isolated jumps. A long
        # dead straight with detached position data cannot validate a circuit.
        if boundary or frame.timestamp_ms - self.sample_ms >= 500:
            if abs(self.expected - self.actual) > max(3, 0.2 * self.expected):
                self.reasons.add("lap_motion")
            self.expected = self.actual = 0.0
            self.sample_ms = frame.timestamp_ms
        elapsed = frame.timestamp_ms - self.start.timestamp_ms
        if boundary:
            self.reasons.update(boundary[0])
            self.path.add(boundary[1], prev)
            clock = frame.last_lap + frame.current_lap
            if frame.last_lap <= 0:
                self.reasons.add("lap_clock")
        else:
            self.path.add(_point(frame), prev)
            clock = frame.current_lap
            if clock < prev.current_lap:
                self.reasons.add("lap_clock")
        if abs((clock - self.start.current_lap) * 1000 - elapsed) > CLOCK_TOLERANCE_MS:
            self.reasons.add("lap_clock")
        if (
            self.start.current_race_time > 0
            and abs((frame.current_race_time - self.start.current_race_time) * 1000 - elapsed) > 200
        ):
            self.reasons.add("lap_clock")

    def finish(self, frame, ns, segment, segment_ms, bends):
        points, controls = self.path.summary()
        if not points or dist(points[0], points[-1]) > LINE_M:
            self.reasons.add("lap_motion")
        start = self.start
        temp = start.tire_temp
        return {
            "segment": segment,
            "offset_ms": start.timestamp_ms - segment_ms,
            "number": start.lap_number,
            "start_ms": start.timestamp_ms,
            "end_ms": frame.timestamp_ms,
            "guard_ns": self.guard_ns,
            "start_ns": self.ns,
            "end_ns": ns,
            "start_kmh": round(start.speed_kmh, 2),
            "end_kmh": round(frame.speed_kmh, 2),
            "start_temp_c": round(temp.avg(), 2) if min(temp.to_dict().values()) > 0 else None,
            "time_ms": round(frame.last_lap * 1000, 2) if frame.last_lap > 0 else None,
            "reasons": sorted(self.reasons),
            "path": points,
            "controls": controls,
            "length_m": round(self.path.length, 2),
            "indices": bends,
            "gears": sorted(self.gears),
            "brake_max": self.max_brake,
            "throttle_max": self.max_throttle,
            "throttle_min": self.min_throttle,
        }


def _corners(bends, cursor, segment, lap, end):
    """A bend crossing the finish line belongs to neither timed trial."""
    indices = []
    while cursor < len(bends):
        i, bend = bends[cursor]
        if i > segment or (i == segment and bend["start_ms"] >= end):
            break
        if i == segment and bend["end_ms"] >= lap.start.timestamp_ms:
            if bend["end_ms"] >= end:
                # Leave the cursor here so the next lap is also flagged.
                lap.reasons.add("lap_route")
                break
            if bend["start_ms"] < lap.start.timestamp_ms or not bend["complete"]:
                lap.reasons.add("lap_route")
            else:
                indices.append(cursor)
        cursor += 1
    return cursor, indices


def scan_laps(replay: Replay) -> list[dict]:
    """Retain all bracketed attempts including invalid ones, in acquisition order.

    start_ns and end_ns denote the first sample after each crossing. Include
    guard_ns when assigning a lap to a stage so no change straddles the line.
    """
    laps = []
    cursor = 0
    for i, s in enumerate(replay.segments):
        prev = previous_ns = lap = None
        for ns, f in replay.iter_frames(i, s.start_ms, s.end_ms):
            if prev is not None:
                boundary = _boundary(prev, f) if prev.lap_number != f.lap_number else None
                if lap is not None:
                    lap.add(prev, f, boundary)
                    if boundary:
                        cursor, indices = _corners(replay.bends, cursor, i, lap, f.timestamp_ms)
                        laps.append(lap.finish(f, ns, i, s.start_ms, indices))
                if boundary:
                    lap = _Lap(prev, previous_ns, f, ns, boundary)
            prev, previous_ns = f, ns
    return laps


def lap_match(ref: dict, other: dict) -> list[str]:
    """Require the same line, direction and ordered XYZ route, including straights."""
    reasons = set(ref["reasons"]) | set(other["reasons"])
    a, b = ref["path"], other["path"]
    if len(a) != STATIONS + 1 or len(b) != len(a):
        reasons.add("lap_route")
    else:
        short, long = sorted([ref["length_m"], other["length_m"]])
        if short < 0.95 * long or any(dist(a[i], b[i]) > LINE_M for i in (0, -1)):
            reasons.add("lap_route")
        if any(dist(x, y) > ROUTE_M or abs(x[1] - y[1]) > LINE_M for x, y in zip(a, b, strict=True)):
            reasons.add("lap_route")
        # Explicitly check forward progress from the line even on narrow circuits.
        j = max(1, min(STATIONS // 8, round(20 * STATIONS / max(1, long))))
        if sum((a[j][k] - a[0][k]) * (b[j][k] - b[0][k]) for k in range(3)) <= 0:
            reasons.add("lap_route")
    return sorted(reasons)
