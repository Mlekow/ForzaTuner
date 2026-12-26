"""Find independent visits to a pinned bend without looking at the driver's results.

The five landmarks are ordered by *travelled distance* inside the detected
bend. Their separations include longitudinal boundary drift as well as line
changes. A geometric match never replaces the driver/attribution checks.
"""

from __future__ import annotations

from itertools import pairwise
from math import dist

MAX_LANDMARK_M = 5.0
MAX_LENGTH_DELTA = 0.10
CAR_FIELDS = ("ordinal", "pi", "class", "drivetrain")


def _number(value):
    # FH6 positions use F32. Reject non-finite values and fabricated magnitudes
    # that could overflow while computing differences or dot products.
    return type(value) in (int, float) and abs(value) < 2**128


def _landmarks(points):
    return (
        isinstance(points, (tuple, list))
        and len(points) == 5
        and all(isinstance(p, (tuple, list)) and len(p) == 3 and all(map(_number, p)) for p in points)
    )


def _heading(points):
    return [b - a for a, b in zip(points[0], points[-1], strict=True)]


def geometry_match(a: dict, b: dict) -> dict:
    """Compare corner summaries. Empty reasons indicate a usable spatial match."""
    reasons = []
    result = {"distances_m": [], "max_m": None, "length_ratio": None, "reasons": reasons}
    if not (a.get("complete") and b.get("complete")):
        reasons.append("partial")
    if not (a.get("clean") and b.get("clean")):
        reasons.append("disturbed")
    if a.get("direction") not in ("left", "right") or a["direction"] != b.get("direction"):
        reasons.append("direction")
    profiles = [c.get("profile") for c in (a, b)]
    if any(
        not isinstance(p, dict)
        or not _landmarks(p.get("points"))
        or not _number(p.get("length_m"))
        or p["length_m"] <= 0
        for p in profiles
    ):
        reasons.append("profile")
        return result
    if not all(p.get("resolved") for p in profiles):
        reasons.append("profile")
    x, y = (p["points"] for p in profiles)
    gaps = [dist(u, v) for u, v in zip(x, y, strict=True)]
    short, long = sorted(p["length_m"] for p in profiles)
    # Decide on unrounded distances. Display rounding cannot turn a miss into a match.
    result.update(
        distances_m=[round(g, 2) for g in gaps],
        max_m=round(max(gaps), 2),
        length_ratio=round(short / long, 4),
    )
    if max(gaps) > MAX_LANDMARK_M:
        reasons.append("line")
    if round(long - short, 9) > round(MAX_LENGTH_DELTA * long, 9):
        reasons.append("length")
    # A stationary position channel, a loop with no heading or a reversed
    # traversal must not match itself even if all five gaps are small.
    if (
        any(dist(p[0], p[-1]) < 5 or any(dist(u, v) == 0 for u, v in pairwise(p)) for p in (x, y))
        or sum(i * j for i, j in zip(_heading(x), _heading(y), strict=True)) <= 0
    ):
        reasons.append("path")
    return result


def _source(run):
    if run.get("demo") or run.get("source") == "sample":
        return "sample"
    # A replay with original run ids can be compared with the corresponding
    # live series. Recovered captures lacking that identity stay separate.
    return "recovered" if run["run_id"].startswith("replay-") else "game"


def _valid_run(run):
    c = run.get("corner")
    return (
        isinstance(run.get("run_id"), str)
        and bool(run["run_id"])
        and isinstance(c, dict)
        and type(c.get("start_ms")) is int
        and type(c.get("end_ms")) is int
        and 0 <= c["start_ms"] < c["end_ms"] <= c["start_ms"] + 60000
    )


def earlier_session(a, b):
    """Game clocks restart. Compare different sessions only when both have a host clock."""
    return (
        a["run_id"] != b["run_id"]
        and a.get("recorded_us") is not None
        and b.get("recorded_us") is not None
        and b["recorded_us"] < a["recorded_us"]
    )


def match_bends(reference: dict, candidates: list[dict]) -> dict:
    """Rank later independent visits, newest first. Index refers to the input list.

    Send runs in chronological order. Game timestamps only order visits within
    the same run. Never pick a winner between overlapping detections.
    """
    result = {"selected": None, "reason": "reference", "matches": [], "rejected": []}
    car = reference.get("car") or {}
    if (
        not _valid_run(reference)
        or not isinstance(car, dict)
        or not car.get("ordinal")
        or not all(k in car for k in CAR_FIELDS)
        or geometry_match(reference["corner"], reference["corner"])["reasons"]
    ):
        return result

    a = reference["corner"]
    groups = {}
    for i, candidate in enumerate(candidates):
        if not _valid_run(candidate):
            result["rejected"].append(
                {"index": i, "distances_m": [], "max_m": None, "length_ratio": None, "reasons": ["path"]}
            )
            continue
        b = candidate["corner"]
        item = {"index": i, **geometry_match(a, b)}
        reasons = item["reasons"]
        if _source(candidate) != _source(reference):
            reasons.append("source")
        vehicle = candidate.get("car")
        if not isinstance(vehicle, dict) or any(vehicle.get(k) != car[k] for k in CAR_FIELDS):
            reasons.append("car")
        if earlier_session(reference, candidate):
            reasons.append("order")
        if candidate["run_id"] == reference["run_id"]:
            if b["end_ms"] < a["start_ms"]:
                reasons.append("order")
            elif b["start_ms"] <= a["end_ms"]:
                reasons.append("overlap")
        if reasons:
            result["rejected"].append(item)
        else:
            groups.setdefault(candidate["run_id"], []).append((b["start_ms"], b["end_ms"], item))

    result["reason"] = "none"
    for visits in reversed(groups.values()):
        visits.sort(key=lambda v: v[0])
        furthest = -1
        for pos, (start, end, item) in enumerate(visits):
            if start <= furthest or (pos + 1 < len(visits) and visits[pos + 1][0] <= end):
                item["reasons"].append("ambiguous")
            furthest = max(furthest, end)
        for _, _, item in reversed(visits):
            if result["reason"] == "none":
                if item["reasons"]:
                    result["reason"] = "ambiguous"
                else:
                    result.update(reason="matched", selected=item["index"])
            result["rejected" if item["reasons"] else "matches"].append(item)
    return result
