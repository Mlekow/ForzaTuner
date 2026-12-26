"""Suggest A/A templates using location only, without ranking driving results."""

from __future__ import annotations

from collections import defaultdict
from itertools import chain, product
from math import dist, floor

from .matching import CAR_FIELDS, MAX_LANDMARK_M, geometry_match

MAX_SUGGESTIONS = 12
_NEIGHBORS = tuple(product((-1, 0, 1), repeat=3))


def template_key(run_id, car, corner):
    """Partition eligible rows by source, car identity and direction."""
    if (
        not isinstance(run_id, str)
        or not run_id.strip()
        or run_id.startswith("sample-")
        or not isinstance(car, dict)
        or not all(type(car.get(k)) is int and car[k] > 0 for k in ("ordinal", "pi"))
        or not all(
            isinstance(car.get(k), str) and car[k].strip().lower() not in ("", "?", "unknown")
            for k in ("class", "drivetrain")
        )
        or not isinstance(corner, dict)
        or type(corner.get("start_ms")) is not int
        or type(corner.get("end_ms")) is not int
        or not 0 <= corner["start_ms"] < corner["end_ms"] < 2**32
        or corner["end_ms"] - corner["start_ms"] > 60000
        or corner.get("complete") is not True
        or corner.get("clean") is not True
        or geometry_match(corner, corner)["reasons"]
        or corner["profile"]["resolved"] is not True
    ):
        return None
    # The middle gate normals use neighboring stations. A folded path can
    # have distinct consecutive points but still give a zero-length normal.
    points = corner["profile"]["points"]
    if any(dist(points[i - 1], points[i + 1]) == 0 for i in (1, 2, 3)):
        return None
    return run_id.startswith("replay-"), tuple(car[k] for k in CAR_FIELDS), corner["direction"]


def _pinned(replay, eligible, reference):
    """Resolve even a late or external pin to one actual bend in this file."""
    if not isinstance(reference, dict) or reference.get("demo") or reference.get("source") == "sample":
        return None
    ref = reference.get("corner")
    key = template_key(reference.get("run_id"), reference.get("car"), ref)
    if key is None:
        return None
    best = None
    for i, candidate_key in eligible.items():
        segment, corner = replay.bends[i]
        if candidate_key != key or geometry_match(ref, corner)["reasons"]:
            continue
        if replay.segments[segment].run_id == reference["run_id"] and all(
            corner[k] == ref[k] for k in ("start_ms", "end_ms")
        ):
            return i
        # Use raw distances for ranking. The matcher's display meters are rounded.
        score = max(map(dist, ref["profile"]["points"], corner["profile"]["points"]))
        if best is None or score < best[0]:
            best = score, i
    return best[1] if best else None


def suggest_targets(replay, reference=None) -> dict:
    """Return original replay.bends indices, including manual choices outside the shortlist.

    Counts describe independent searches around each template (including itself).
    Overlapping search neighborhoods may count a row for two templates. These are
    navigation hints only, never a sample size or evidence of repeatability.
    """
    eligible = {}
    for i, (segment, corner) in enumerate(replay.bends):
        if type(segment) is not int or not 0 <= segment < len(replay.segments):
            continue
        s = replay.segments[segment]
        key = template_key(s.run_id, s.car, corner)
        if key is not None and s.start_ms <= corner["start_ms"] < corner["end_ms"] <= s.end_ms:
            eligible[i] = key
    if not eligible:
        return {"selected": None, "basis": "none", "targets": [], "eligible": []}

    pinned = _pinned(replay, eligible, reference)
    # Only index representatives. A strict hit must be in a neighboring
    # cell at every station. At crowded crossings, search a sparser station.
    grid = defaultdict(list)
    counts = {}

    def cell(point):
        return tuple(floor(x / MAX_LANDMARK_M) for x in point)

    def matches(i):
        corner = replay.bends[i][1]
        size = len(counts) + 1
        buckets = []
        for station in (2, 0, 4, 1, 3):
            x, y, z = cell(corner["profile"]["points"][station])
            nearby = [
                grid.get((eligible[i], station, (x + dx, y + dy, z + dz)), ())
                for dx, dy, dz in _NEIGHBORS
            ]
            n = sum(map(len, nearby))
            if n < size:
                buckets, size = nearby, n
            if size <= 4:
                break
        for j in chain.from_iterable(buckets):
            if i == j or not geometry_match(corner, replay.bends[j][1])["reasons"]:
                yield j

    # Pin first, otherwise retain the earliest representative. A-B and B-C
    # matches do not imply an A-C match, so never chain through non-anchors.
    order = list(eligible)
    if pinned is not None:
        order.remove(pinned)
        order.insert(0, pinned)
    for i in order:
        if next(matches(i), None) is None:
            for station, point in enumerate(replay.bends[i][1]["profile"]["points"]):
                grid[eligible[i], station, cell(point)].append(i)
            counts[i] = 0

    # Count in both temporal directions, including visits before a late anchor.
    for i in eligible:
        for j in matches(i):
            counts[j] += 1

    ranked = sorted(counts, key=lambda i: (-counts[i], i))
    selected = pinned if pinned is not None else ranked[0]
    shown = [i for i in ranked if counts[i] > 1 or i == selected][:MAX_SUGGESTIONS]
    if selected not in shown:
        shown[-1] = selected
    return {
        "selected": selected,
        "basis": "pin" if pinned is not None else "frequency",
        "targets": [{"index": i, "count": counts[i]} for i in shown],
        "eligible": list(eligible),
    }
