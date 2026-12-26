"""Per-bend distances and the order of events at sustained slip onset."""

from __future__ import annotations

from bisect import bisect_right
from itertools import accumulate, pairwise
from math import hypot

from src.telemetry.packet import TelemetryData

BINS = 20
CONTEXT_MS = 400
MAX_INPUT_GAP_MS = 100


def speed_mismatch(f: TelemetryData) -> bool:
    norm = hypot(f.velocity_x, f.velocity_y, f.velocity_z)
    return abs(norm - f.speed_ms) > max(1.0, 0.05 * f.speed_ms)


def _controls(f):
    return (f.brake / 2.55, f.accel / 2.55, max(-100, f.steer * 100 / 127))


def _approach(prior, start):
    """Time-weighted controls before the lateral-G crossing, including corner entry."""
    if not prior or start.timestamp_ms - prior[0].timestamp_ms < 300:
        return None
    totals = [0.0, 0.0, 0.0]
    for frame, following in pairwise(prior + [start]):
        dt = following.timestamp_ms - frame.timestamp_ms
        for i, value in enumerate(_controls(frame)):
            totals[i] += value * dt
    span = start.timestamp_ms - prior[0].timestamp_ms
    return {
        key: round(v / span, 1) for key, v in zip(("brake", "throttle", "steer"), totals, strict=True)
    }


def input_profile(group: list[TelemetryData], prior: list[TelemetryData]) -> tuple[dict, list[float]]:
    """Integrate speed, then apportion *intervals* to equal-distance bins.

    Steering is a signed controller request. Gear is discrete, so take the
    gear at the bin center. Keep world landmarks to check route alignment.
    """
    steps = [
        (a.speed_ms + b.speed_ms) * (b.timestamp_ms - a.timestamp_ms) / 2000 for a, b in pairwise(group)
    ]
    distance = list(accumulate(steps, initial=0.0))
    length = distance[-1]
    bins = [[0.0] * BINS for _ in range(3)]
    width = length / BINS
    for f, lo, hi in zip(group[:-1], distance[:-1], distance[1:], strict=True):
        values = _controls(f)
        for j in range(int(lo / width), min(BINS, int(hi / width) + 1)):
            share = max(0.0, min(hi, (j + 1) * width) - max(lo, j * width)) / width
            for channel, value in zip(bins, values, strict=True):
                channel[j] += value * share

    def landmark(fraction):
        d = length * fraction
        i = min(len(steps) - 1, bisect_right(distance, d) - 1)
        t = (d - distance[i]) / steps[i]
        return [
            round((1 - t) * getattr(group[i], k) + t * getattr(group[i + 1], k), 1)
            for k in ("position_x", "position_y", "position_z")
        ]

    return {
        "length_m": round(length, 2),
        "resolved": len(steps) >= BINS and max(steps) <= width * 2,
        "approach": _approach(prior, group[0]),
        "points": [landmark(i / 4) for i in range(5)],
        "gear": [group[bisect_right(distance, width * (j + 0.5)) - 1].gear for j in range(BINS)],
        **{
            k: [round(v, 1) for v in values]
            for k, values in zip(("brake", "throttle", "steer"), bins, strict=True)
        },
    }, distance


def _released(history, field, high, low):
    """Find a high-to-low transition, never counting a later driver correction."""
    armed = False
    at = None
    for f in history:
        value = getattr(f, field)
        if value >= high:
            armed, at = True, None
        elif value <= low and armed:
            armed, at = False, f.timestamp_ms
    return None if at is None else history[-1].timestamp_ms - at


def first_event(group, prior, states, axis, distance, minimum_ms, prior_state):
    """First sustained interval of dominant slip, measured on original timestamps."""
    start = None
    for i, state in enumerate(states):
        if state != axis:
            start = None
            continue
        if start is None:
            start = i
        frame = group[start]
        if i - start < 2 or group[i + 1].timestamp_ms - frame.timestamp_ms < minimum_ms:
            continue
        # Only look back through contiguous samples. No evidence after onset.
        history = []
        for f in reversed(prior + group[: start + 1]):
            if frame.timestamp_ms - f.timestamp_ms > CONTEXT_MS:
                break
            if history and history[-1].timestamp_ms - f.timestamp_ms > MAX_INPUT_GAP_MS:
                break
            history.append(f)
        history.reverse()
        brake, throttle, steer = _controls(frame)
        return {
            "axis": axis,
            "offset_ms": frame.timestamp_ms - group[0].timestamp_ms,
            "distance_pct": round(100 * distance[start] / distance[-1], 1),
            "brake_pct": round(brake, 1),
            "throttle_pct": round(throttle, 1),
            "steer_pct": round(steer, 1),
            "gear": frame.gear,
            "context_ms": frame.timestamp_ms - history[0].timestamp_ms,
            "preexisting": start == 0 and prior_state == axis,
            "brake_release_ms": _released(history, "brake", 52, 12),
            "lift_ms": _released(history, "accel", 153, 25),
        }
    return None
