"""Compare local body response at the same relative distance in A, B and restored A.

The caller matches route, car, setup and whole-bend inputs. Only the original A
selects the distance. A pass that no longer slips still has a measurable response.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from itertools import pairwise
from math import isfinite

from src.telemetry.packet import TelemetryData

from .dynamics import WINDOW_MS, motion_average
from .inputs import BINS, input_profile, speed_mismatch

MAX_GAP_MS = 80
MIN_STEER_PCT = 5
MAX_SPEED_SPAN_KMH = 5
MAX_SPEED_FRACTION = 0.05
MAX_INPUT_SPAN_PP = {"steer": 5, "throttle": 10, "brake": 8}
MAX_RETURN_Q_FRACTION = 0.10
MAX_RETURN_BETA_DEG = 0.75


def _point(group, stamps, start, side):
    stop = start + WINDOW_MS
    if stop > stamps[-1]:
        return None
    window = group[bisect_right(stamps, start) - 1 : bisect_left(stamps, stop) + 1]
    gear = window[0].gear
    if not 1 <= gear <= 10 or any(f.gear != gear or f.clutch > 25 or f.hand_brake for f in window):
        return None
    motion, _, residual = motion_average(window, start, side)
    if not motion or not isfinite(residual) or motion["steer_pct"] < MIN_STEER_PCT:
        return None
    throttle = brake = 0
    for a, b in pairwise(window):
        dt = min(b.timestamp_ms, stop) - max(a.timestamp_ms, start)
        throttle += a.accel * dt
        brake += a.brake * dt
    return {
        "q": motion["curvature"],
        "beta": motion["beta_deg"],
        "gear": gear,
        "speed": motion["speed_kmh"],
        "steer": motion["steer_pct"],
        "throttle": round(throttle / (2.55 * WINDOW_MS), 3),
        "brake": round(brake / (2.55 * WINDOW_MS), 3),
    }


def motion_grid(frames: list[TelemetryData], corner: dict) -> list[dict | None]:
    """Measure 200 ms from each 5% distance edge, entirely inside a clean bend.

    Units are rad/km for q, outward degrees for beta, km/h for speed and
    percent for controls. Steering is positive into the turn. Missing windows
    stay empty, including short tails even if the following straight is in frames.
    """
    grid = [None] * BINS
    side = {"right": 1, "left": -1}.get(corner.get("direction"))
    if not side or not corner.get("clean") or not corner.get("complete"):
        return grid
    start, end = corner["start_ms"], corner["end_ms"]
    group = [f for f in frames if start <= f.timestamp_ms <= end]
    stamps = [f.timestamp_ms for f in group]
    if (
        len(group) <= BINS
        or stamps[0] != start
        or stamps[-1] != end
        or any(not 0 < b - a <= MAX_GAP_MS for a, b in pairwise(stamps))
        or any(
            not f.is_race_on or not isfinite(f.speed_ms) or f.speed_ms <= 0 or speed_mismatch(f)
            for f in group
        )
    ):
        return grid
    # Use the same trapezoidal distance integration as the slip onset in A.
    profile, distance = input_profile(group, [])
    if not profile["resolved"]:
        return grid
    for j in range(BINS):
        target = distance[-1] * j / BINS
        i = bisect_right(distance, target) - 1
        fraction = (target - distance[i]) / (distance[i + 1] - distance[i])
        t = stamps[i] + round(fraction * (stamps[i + 1] - stamps[i]))
        grid[j] = _point(group, stamps, t, side)
    return grid


def _finite(value):
    return type(value) in (float, int) and isfinite(value)


def _valid(point):
    return (
        isinstance(point, dict)
        and all(_finite(point.get(k)) for k in ("q", "beta", "gear", "speed", *MAX_INPUT_SPAN_PP))
        and point["gear"] in range(1, 11)
        and point["q"] > 0
        and point["speed"] > 0
        and MIN_STEER_PCT <= point["steer"] <= 100
        and 0 <= point["throttle"] <= 100
        and 0 <= point["brake"] <= 100
    )


def response_delta(grids, distance_pct: float) -> tuple[float | None, float | None]:
    """Return B vs mean(A, restored A) in q percent and outward beta degrees.

    Supply grids in A, B, restored A order and A's event distance percentage.
    Use the nearest bin edge, with ties rounded forward. If that exact comparison
    fails, do not search adjacent bins for a more favorable outcome.
    """
    missing = (None, None)
    if not _finite(distance_pct) or not 0 <= distance_pct < 100:
        return missing
    j = int(distance_pct * BINS / 100 + 0.5)
    if j >= BINS or not isinstance(grids, (tuple, list)) or len(grids) != 3:
        return missing
    if any(not isinstance(g, (tuple, list)) or len(g) != BINS or not _valid(g[j]) for g in grids):
        return missing
    points = [g[j] for g in grids]
    a, b, restored = points
    if not a["gear"] == b["gear"] == restored["gear"]:
        return missing
    slowest = min(p["speed"] for p in points)
    speed_limit = min(MAX_SPEED_SPAN_KMH, MAX_SPEED_FRACTION * slowest)
    for field, limit in {**MAX_INPUT_SPAN_PP, "speed": speed_limit}.items():
        values = [p[field] for p in points]
        if max(values) - min(values) > limit + 1e-9:
            return missing
    q = (a["q"] + restored["q"]) / 2
    beta = (a["beta"] + restored["beta"]) / 2
    if abs(a["q"] - restored["q"]) > MAX_RETURN_Q_FRACTION * q + 1e-9:
        return missing
    if abs(a["beta"] - restored["beta"]) > MAX_RETURN_BETA_DEG + 1e-9:
        return missing
    return round(100 * (b["q"] / q - 1), 3), round(b["beta"] - beta, 3)
