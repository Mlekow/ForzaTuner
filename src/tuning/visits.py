"""Count passages against a fixed template before scoring A/A or A/B/A trials."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
from itertools import pairwise
from math import dist

from .aa_targets import template_key
from .corners import _clean, find_corners, interference, turn_direction
from .inputs import CONTEXT_MS, MAX_INPUT_GAP_MS, speed_mismatch
from .matching import CAR_FIELDS, MAX_LANDMARK_M, geometry_match
from .measurement import MAX_GAP_MS as SAMPLE_GAP_MS
from .replay import Replay

# Broader search than the strict five-landmark check, so a missed turn-in or a
# wider line still appears in the attempt log. Do not join vertically stacked roads.
SEARCH_M = 12.0


def _gates(points):
    for i, center in enumerate(points):
        a, b = points[max(0, i - 1)], points[min(i + 1, 4)]
        length = dist(a, b)
        if not length:
            raise ValueError("Unusable direction at bend landmark")
        normal = tuple((y - x) / length for x, y in zip(a, b, strict=True))
        yield center, normal


def _crossings(gates, a, b, step):
    """Forward crossings, with time interpolated to a fixed plane, never a frame index."""
    dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    for i, (point, (nx, ny, nz)) in enumerate(gates):
        x, y, z = a[0] - point[0], a[1] - point[1], a[2] - point[2]
        if max(abs(x), abs(y), abs(z)) > SEARCH_M + step:
            continue
        movement = dx * nx + dy * ny + dz * nz
        before = x * nx + y * ny + z * nz
        if movement <= step * 0.25 or not before < 0 <= before + movement:
            continue
        fraction = -before / movement
        vertical = y + fraction * dy
        if abs(vertical) > MAX_LANDMARK_M:
            continue
        radius = (x + fraction * dx) ** 2 + vertical**2 + (z + fraction * dz) ** 2
        if radius <= SEARCH_M**2:
            yield i, fraction


@dataclass
class _Passage:
    segment: int
    # Arrival brackets and interpolated host times use recording-relative ns.
    first_ns: int
    gate_start_ns: int
    last_ns: int = 0
    gate_end_ns: int = 0
    hits: dict[int, float] = field(default_factory=dict)
    gap: int = 0
    ambiguous: bool = False
    jump: bool = False

    @property
    def start(self):
        return next(iter(self.hits.values()))

    @property
    def end(self):
        return next(reversed(self.hits.values()))


def _passages(replay, gates, duration):
    # Enter with one landmark, require several in order, and re-arm only for
    # the next approach. A brief loss of lateral G never changes this state.
    for n, segment in enumerate(replay.segments):
        pending = previous = None
        for ns, f in replay.iter_frames(n, segment.start_ms, segment.end_ms):
            point = (f.position_x, f.position_y, f.position_z)
            stamp = f.timestamp_ms
            if previous is not None:
                last, a, last_ns = previous
                dt = stamp - last
                if pending and stamp - pending.end > duration:
                    yield pending
                    pending = None
                if pending:
                    pending.gap = max(pending.gap, dt)
                step = dist(a, point)
                if step > 2 + 0.16 * dt:  # do not traverse gates on a position reset
                    if pending:
                        pending.jump = True
                    previous = stamp, point, ns
                    continue
                for i, fraction in _crossings(gates, a, point, step):
                    at = last + fraction * dt
                    if pending and i <= max(pending.hits):
                        if i == 0 and at - pending.start > duration / 2:
                            yield pending
                            pending = None
                        else:
                            pending.ambiguous = True
                            continue
                    gate_ns = last_ns + round((ns - last_ns) * fraction)
                    if pending is None:
                        pending = _Passage(n, last_ns, gate_ns, gap=dt)
                    pending.last_ns, pending.gate_end_ns = ns, gate_ns
                    pending.hits[i] = at
                    if i == 4:
                        yield pending
                        pending = None
            previous = stamp, point, ns
        if pending:
            yield pending


def _attempts(replay, gates, duration):
    """Keep a pause, reset or change of car inside one passage as one failed attempt."""
    group = []
    for p in _passages(replay, gates, duration):
        if group:
            prev = group[-1]
            # A one-frame vehicle/PI glitch can create a short segment with
            # no crossing between the two halves. Never stitch frame data.
            continuation = (
                prev.segment < p.segment
                and 4 not in prev.hits
                and 0 not in p.hits
                and max(prev.hits) < min(p.hits)
                and replay.segments[prev.segment].end_ms - prev.end < duration / 2
                and p.start - replay.segments[p.segment].start_ms < duration / 2
                and sum(s.end_ms - s.start_ms for s in replay.segments[prev.segment + 1 : p.segment])
                <= CONTEXT_MS
            )
            if not continuation:
                yield group
                group = []
        group.append(p)
    if group:
        yield group


def _fragments(replay, p):
    # One plane can fall just outside the original tick due to rounding the
    # XYZ landmark. This tolerance applies to unresolved passages only.
    pad = SAMPLE_GAP_MS if len(p.hits) == 1 else 0
    i = bisect_left(replay.bends, (p.segment, p.start - pad), key=lambda x: (x[0], x[1]["end_ms"]))
    while i < len(replay.bends):
        segment, c = replay.bends[i]
        if segment != p.segment or c["start_ms"] > p.end + pad:
            return
        if p.start == p.end or min(c["end_ms"], p.end) - max(c["start_ms"], p.start) >= 100:
            yield i
        i += 1


def _corroborated(replay, target, p, fragments):
    """Keep early departures without treating a road crossing as a visit."""
    for i in fragments:
        c = replay.bends[i][1]
        if c["direction"] != target["direction"]:
            continue
        gaps = list(map(dist, c["profile"]["points"], target["profile"]["points"]))
        if len(p.hits) >= 2 and any(gaps[k] <= SEARCH_M for k in p.hits):
            return True
        for k, tick in ((0, c["start_ms"]), (4, c["end_ms"])):
            if k in p.hits and gaps[k] <= MAX_LANDMARK_M and abs(tick - p.hits[k]) <= CONTEXT_MS:
                return True
    return False


def _neighbors(replay, index):
    """A repeated threshold dip can make a fragment itself the selected template."""
    segment, c = replay.bends[index]
    for i in (index - 1, index + 1):
        if 0 <= i < len(replay.bends):
            n, other = replay.bends[i]
            if n == segment and other["direction"] == c["direction"]:
                gap = max(c["start_ms"], other["start_ms"]) - min(c["end_ms"], other["end_ms"])
                if gap <= CONTEXT_MS:
                    yield i


def _canonical(replay, index, reasons, signals):
    """Re-run the exact detector with its original approach and boundary guards."""
    n, c = replay.bends[index]
    s = replay.segments[n]
    start, end = c["start_ms"], c["end_ms"]
    samples = list(replay.iter_frames(n, max(s.start_ms, start - CONTEXT_MS), end + CONTEXT_MS))
    frames = [f for _, f in samples]
    gap = max(
        (b.timestamp_ms - a.timestamp_ms for a, b in pairwise(frames) if a.timestamp_ms <= end),
        default=0,
    )
    corner = next(
        (x for x in find_corners(frames) if (x["start_ms"], x["end_ms"]) == (start, end)), None
    )
    if not corner:
        reasons.append("ambiguous")
        return None, gap, samples
    # A threshold dip can leave a stub below the detector's minimum duration.
    # Do not silently promote the remaining part to a complete passage.
    side = 1 if c["direction"] == "right" else -1
    if any(not start <= f.timestamp_ms <= end and turn_direction(f) == side for f in frames):
        reasons.append("split")
    if not corner["profile"]["approach"]:
        reasons.append("approach")
    # A missing slip channel can masquerade as a complete cure on B, or
    # hide a cost on the opposite axle. Check only scored intervals, never
    # the straight or the zero-duration last sample. Quiet values are valid.
    slip = [f.tire_slip_angle for f in frames if start <= f.timestamp_ms < end]
    if not any(s.fl for s in slip) or not any(s.fr for s in slip):
        reasons.append("slip_front_missing")
    if not any(s.rl for s in slip) or not any(s.rr for s in slip):
        reasons.append("slip_rear_missing")
    if any(not _clean(f) for f in frames if f.timestamp_ms < start) and "disturbed" not in reasons:
        reasons.append("disturbed")
    if "disturbed" in reasons:
        for frame in frames:
            if frame.timestamp_ms > end + MAX_INPUT_GAP_MS:
                break
            for flag in interference(frame):
                signals.setdefault(flag, frame.timestamp_ms - start)
        if corner["test"] == "signal":
            for frame in frames:
                if start <= frame.timestamp_ms <= end and speed_mismatch(frame):
                    signals["speed_channel"] = frame.timestamp_ms - start
                    break
    return (
        {
            "run_id": s.run_id,
            "recorded_us": s.recorded_us,
            "car": s.car,
            "demo": False,
            "corner": corner,
        },
        gap,
        samples,
    )


def discover_visits(replay: Replay, target_index: int) -> list[dict]:
    """Search the entire raw timeline. Bend IDs index replay.bends, not the rows.

    A missing or fragmented turn occupies a slot but never gets a synthetic
    corner. The selected bend is a geographic template, not a trial start.
    """
    rows = [row for row, _, _ in iter_visits(replay, target_index, replay)]
    if all(target_index not in row["fragments"] for row in rows):
        raise ValueError("Reference bend does not traverse the position gates")
    return rows


def iter_visits(reference_replay: Replay, target_index: int, replay: Replay):
    """Yield rows, crossings and bounded canonical samples from the searched replay.

    The template comes only from reference_replay. A trial may have no intact
    bends at all, so do not require or select a second template in that file.
    """
    if type(target_index) is not int or not 0 <= target_index < len(reference_replay.bends):
        raise ValueError("No such reference bend")
    target_segment, target = reference_replay.bends[target_index]
    reference = reference_replay.segments[target_segment]
    car = reference.car
    if template_key(reference.run_id, car, target) is None:
        raise ValueError("Select a complete, clean bend with a usable position profile")
    gates = list(_gates(target["profile"]["points"]))
    duration = target["end_ms"] - target["start_ms"]
    for group in _attempts(replay, gates, duration):
        p = group[0]
        s = replay.segments[p.segment]
        count = sum(len(trace.hits) for trace in group)
        fragments = [i for t in group for i in _fragments(replay, t)]
        clipped = count == 2 and (
            len(group) > 1 or min(p.start - s.start_ms, s.end_ms - p.end) <= duration / 2
        )
        if count < 3 and not clipped and not _corroborated(replay, target, p, fragments):
            continue
        if len(fragments) == 1:
            fragments = sorted([*fragments, *_neighbors(replay, fragments[0])])
        sections = replay.segments[p.segment : group[-1].segment + 1]
        reasons = []
        if any(section.car[k] != car[k] for section in sections for k in CAR_FIELDS):
            reasons.append("car")
        if any(section.run_id.startswith(("replay-", "sample-")) for section in sections):
            reasons.append("recovered")
        if any(t.ambiguous for t in group):
            reasons.append("ambiguous")
        if any(t.jump for t in group):
            reasons.append("path")
        index = None
        offset = round(p.start) - s.start_ms
        gate_ms = max_m = run = None
        signals = {}
        samples = []
        gap = max(t.gap for t in group)
        if len(group) > 1 or len(fragments) > 1:
            reasons.append("split")
        elif not fragments:
            reasons.append("missed")
        else:
            index = fragments[0]
            c = replay.bends[index][1]
            offset = c["start_ms"] - s.start_ms
            match = geometry_match(target, c)
            reasons.extend(match["reasons"])
            max_m = match["max_m"]
            run, context_gap, samples = _canonical(replay, index, reasons, signals)
            gap = max(gap, context_gap)
        if count < 5 or len(group) > 1:
            reasons.append("partial")
        elif gap <= SAMPLE_GAP_MS and not p.ambiguous and not p.jump:
            gate_ms = round(p.end - p.start, 2)
        if gap > SAMPLE_GAP_MS:
            reasons.append("gap")
        yield (
            {
                "index": index,
                "segment": p.segment,
                "offset_ms": offset,
                "run": run,
                "reasons": list(dict.fromkeys(reasons)),
                "max_m": max_m,
                "gate_ms": gate_ms,
                "fragments": fragments,
                "signals_ms": signals,
                "gates": [i for trace in group for i in trace.hits],
                "max_gap_ms": gap,
            },
            group,
            samples,
        )
