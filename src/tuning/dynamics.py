"""Planar consistency and driver response around the onset of normalized axle slip.

The game exposes controller input, not road-wheel angle. |r|/u is rotation
per forward distance, not a neutral-steer target or the curvature of the path.
See DYNAMICS.md for assumptions, thresholds and rejection cases.
"""

from __future__ import annotations

from itertools import pairwise
from math import atan2, degrees

from src.telemetry.packet import TelemetryData

from .inputs import speed_mismatch
from .priorities import priorities

WINDOW_MS = 200
CHANNELS = ("speed_kmh", "steer_pct", "yaw_dps", "curvature", "beta_deg", "lat_g")
WHEELS = {"front": ("fl", "fr"), "rear": ("rl", "rr")}


def _segments(frames, start, end):
    """Clip intervals to the requested window, preserving actual game time."""
    for a, b in pairwise(frames):
        left, right = max(start, a.timestamp_ms), min(end, b.timestamp_ms)
        if right > left:
            yield a, b, left, right


def motion_average(group, start, side):
    stop = start + WINDOW_MS
    totals = [0.0] * len(CHANNELS)
    covered = count = 0
    residual = 0.0
    direction = None
    for a, b, lo, hi in _segments(group, start, stop):
        span = b.timestamp_ms - a.timestamp_ms
        if span > 80:
            return None, "coverage", None
        dt = hi - lo
        covered += dt
        count += 1
        u = a.velocity_z
        r = a.angular_velocity_y
        if (
            min(u, b.velocity_z) < 10
            or speed_mismatch(a)
            or speed_mismatch(b)
            or abs(a.velocity_y) > 0.15 * u
            or abs(a.roll) > 0.30
            or abs(a.pitch) > 0.30
            or abs(a.velocity_x) > 0.27 * u
            or abs(a.steer) > 127
            or a.gear_state != "forward"
        ):
            return None, "motion", None
        if r and direction and r * direction < 0:
            return None, "motion", None
        direction = r or direction
        # The turn's direction comes from local X acceleration. Use only yaw
        # magnitude because the packet docs specify the axis but not polarity.
        values = (
            a.speed_kmh,
            side * a.steer * 100 / 127,
            degrees(abs(r)),
            1000 * abs(r) / u,
            -side * degrees(atan2(a.velocity_x, u)),
            abs(a.g_force_lateral),
        )
        for j, v in enumerate(values):
            totals[j] += v * dt
        # Integrated planar kinematics, not a balance test. A missing or
        # mismapped channel can otherwise look like a large handling change.
        residual += abs(
            (a.acceleration_x - side * u * abs(r)) * dt / 1000
            - (b.velocity_x - a.velocity_x) * dt / span
        )
    if covered < WINDOW_MS or count < 3:
        return None, "coverage", None
    values = {k: round(total / covered, 3) for k, total in zip(CHANNELS, totals, strict=True)}
    error = abs(residual) * 1000 / covered
    if values["yaw_dps"] < 2 or error > max(2.5, 0.35 * 9.81 * values["lat_g"]):
        return None, "motion", None
    return values, None, round(error, 2)


def body_response(group: list[TelemetryData], corner: dict) -> dict:
    """Corroborate a sustained single-axle event. Do not infer a chassis fault."""
    axis, event = corner["bias"], corner["event"]

    def unavailable(reason):
        return {"state": "unavailable", "axis": axis, "reason": reason, "before": None, "after": None}

    if not corner["complete"] or not corner["clean"]:
        return unavailable("quality")
    if axis not in WHEELS or not event or event["axis"] != axis or event["preexisting"]:
        return unavailable("slip")
    onset = corner["start_ms"] + event["offset_ms"]
    side = 1 if corner["direction"] == "right" else -1
    pre, why, err0 = motion_average(group, onset - WINDOW_MS, side)
    if why:
        return unavailable(why)
    post, why, err1 = motion_average(group, onset, side)
    if why:
        return unavailable(why)
    yaw = [
        f.angular_velocity_y for f in group if onset - WINDOW_MS <= f.timestamp_ms < onset + WINDOW_MS
    ]
    if (
        min(yaw) * max(yaw) < 0
        or pre["steer_pct"] < 5
        or abs(post["speed_kmh"] / pre["speed_kmh"] - 1) > 0.12
    ):
        return unavailable("motion")
    return {
        "axis": axis,
        "state": response_state(pre, post, axis),
        "reason": None,
        "before": pre,
        "after": post,
        "max_residual_ms2": max(err0, err1),
    }


def response_state(pre, post, axis):
    ds = post["steer_pct"] - pre["steer_pct"]
    turn = post["curvature"] / pre["curvature"] - 1
    outward = post["beta_deg"] - pre["beta_deg"]
    push = (ds >= 5 and turn <= 0.03) or (abs(ds) <= 3 and turn <= -0.10)
    rotate = ds <= 3 and turn >= 0.12 and outward >= 1 and post["beta_deg"] >= 1
    support = "front" if push else "rear" if rotate else None
    return "neutral" if support is None else "supported" if support == axis else "conflict"


def _power(f):
    return f.accel > 76 and f.brake <= 12 and f.clutch <= 25


def _powered_slip(f, inner, outer):
    """Instantaneous tests shared by the onset and the whole-bend rollback check."""
    if not _power(f):
        return False, False
    ratios, omega = f.tire_slip_ratio, f.wheel_rotation_speed
    inside, outside = abs(getattr(ratios, inner)), abs(getattr(ratios, outer))
    wi, wo = abs(getattr(omega, inner)), abs(getattr(omega, outer))
    return inside > 1 and outside < 0.8 and wo > 1 and wi > 1.1 * wo, min(inside, outside) > 1


def power_slip_ms(group, direction):
    """A change can remove lateral slip while introducing wheelspin later in B."""
    peak = {}
    for axis, wheels in WHEELS.items():
        if group[0].drivetrain not in (0 if axis == "front" else 1, 2):
            continue
        inside, outer = wheels if direction == "left" else wheels[::-1]
        one = both = longest_one = longest_both = 0
        for f, nxt in pairwise(group):
            dt = nxt.timestamp_ms - f.timestamp_ms
            single, pair = _powered_slip(f, inside, outer)
            one = one + dt if single else 0
            both = both + dt if pair else 0
            longest_one = max(one, longest_one)
            longest_both = max(both, longest_both)
        peak[axis + "_inner"] = longest_one
        peak[axis + "_both"] = longest_both
    return peak


def wheel_evidence(group, corner):
    """Longest contiguous overlap with the event. Never combine alternating wheels."""
    side = corner["bias"]
    start = corner["start_ms"] + corner["event"]["offset_ms"]
    wheels = WHEELS[side]
    other = WHEELS["rear" if side == "front" else "front"]
    inner, outer = wheels if corner["direction"] == "left" else wheels[::-1]
    current, peak = {}, {}

    def record(key, hit, dt):
        current[key] = current.get(key, 0) + dt if hit else 0
        peak[key] = max(peak.get(key, 0), current[key])

    for f, _, lo, hi in _segments(group, start, start + WINDOW_MS):
        dt = hi - lo
        ratios = f.tire_slip_ratio
        inside, outside = abs(getattr(ratios, inner)), abs(getattr(ratios, outer))
        omega = f.wheel_rotation_speed
        wi, wo = abs(getattr(omega, inner)), abs(getattr(omega, outer))
        max_other = max(abs(getattr(ratios, k)) for k in other)
        single, pair = _powered_slip(f, inner, outer)
        braking = f.brake > 51 and f.accel <= 25
        record("power", _power(f), dt)
        record("braking", braking, dt)
        record("inner", single, dt)
        record("both", pair, dt)
        record("brake_slip", braking and max(inside, outside) > 1 and max_other < 0.8, dt)
        record("long_slip", max(inside, outside, max_other) > 1, dt)
        record("other_slip", max_other > 1, dt)
        record("wheel_speed", min(wi, wo) > 1, dt)
        record(
            "shift",
            f.gear_state != "forward" or f.gear != corner["event"]["gear"] or f.clutch > 25,
            dt,
        )
        for wheel, travel in f.suspension_travel.to_dict().items():
            record(wheel + "_compressed", travel > 0.96, dt)
            record(wheel + "_extended", travel < 0.04, dt)
    return {"inside": inner, "durations_ms": peak}


def cause(c, evidence):
    """Order the most discriminating observations before balance hypotheses."""
    if not c["complete"] or not c["clean"]:
        return "quality"
    e, axis = c["event"], c["bias"]
    if axis in ("mixed", "both"):
        return axis
    if not evidence or e["preexisting"]:
        return "unclear"
    d = evidence["durations_ms"]
    if any(d[k + "_extended"] >= 120 for k in ("fl", "fr", "rl", "rr")):
        return "extension"
    if any(d[k + "_compressed"] >= 120 for k in WHEELS[axis]):
        return "compression"
    if c["travel_limit_ms"] >= 200 or any(d[k + "_compressed"] >= 120 for k in ("fl", "fr", "rl", "rr")):
        return "travel"
    if d["shift"]:
        return "shift"
    if e["brake_pct"] > 20:
        return "brake_slip" if d["brake_slip"] >= 120 else "braking"
    if e["throttle_pct"] >= 30:
        if not evidence["driven"] or d["power"] < 120:
            return "throttle"
        if d["other_slip"] >= 80:
            return "traction"
        if d["inner"] >= 120:
            return "inside_spin"
        if d["both"] >= 120:
            return "axle_spin"
        if d["long_slip"] or d["wheel_speed"] < 120:
            return "traction"
        return "power_balance"
    if d["long_slip"] >= 80:
        return "traction"
    if e["brake_release_ms"] is not None:
        return "release"
    if e["lift_ms"] is not None:
        return "lift"
    return "balance" if c["test"] == "baseline" else "unclear"


def explain(corner, data):
    data["cause"] = cause(corner, data["wheels"])
    event = corner.get("event")
    data["entry_lift"] = (
        data["cause"] == "lift" and event["distance_pct"] <= 40 and event["brake_pct"] <= 5
    )
    data["priorities"] = priorities(data)
    return data


def diagnose_corner(group, corner):
    motion = body_response(group, corner)
    evidence = None
    if corner["clean"] and corner["complete"] and corner["event"] and corner["bias"] in WHEELS:
        evidence = wheel_evidence(group, corner)
        evidence["driven"] = group[0].drivetrain in (2, 0 if corner["bias"] == "front" else 1)
    return explain(
        corner,
        {
            "motion": motion,
            "wheels": evidence,
            "power_slip_ms": power_slip_ms(group, corner["direction"]),
        },
    )
