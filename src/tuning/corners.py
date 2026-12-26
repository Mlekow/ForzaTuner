"""Corner candidates from FH6 lateral acceleration, not track-specific turn IDs."""

from __future__ import annotations

from itertools import pairwise
from math import dist

from src.telemetry.packet import TelemetryData

SPEED_MIN_MS = 5.0
LATERAL_G_CORNER = 0.30
BRAKE_THRESHOLD = 51
ACCEL_THRESHOLD = 76
MAX_GAP_MS = 200
MIN_CORNER_MS = 600
MIN_EVENT_MS = 200
SLIP_BIAS = 1.30
PHASES = ("brake", "coast", "power")

# Test one change only. Values are exploratory game settings, not measurements.
TESTS = {
    "lift": "Ease off the throttle progressively before turn-in. Compare rear slip before altering the car.",
    "travel": "Check travel near the limit on smooth pavement before changing an anti-roll bar.",
    "repeat": "Repeat the same bend at similar speed and line. Keep the setup unchanged.",
    "entry": "Try braking 5 m earlier. Keep the setup and turn-in point fixed.",
    "power": "Delay throttle pickup by 0.2 s. Repeat with the same gear and entry speed.",
    "both": "Try a 5 km/h slower entry. Both axles show high slip. Leave the setup alone.",
    "front_arb": "If the push repeats on coast, try front ARB −1.0 game unit if adjustable. Hold all other settings.",
    "rear_arb": "If the loose rear repeats on coast, try rear ARB −1.0 game unit if adjustable. Hold all other settings.",
    "unload": "Repeat without clipping kerbs or using the handbrake. Keep the setup unchanged.",
    "partial": "Record the full bend with a straight on either side before changing settings.",
}


def axle_slip(frame: TelemetryData) -> tuple[float, float]:
    s = frame.tire_slip_angle
    return (abs(s.fl) + abs(s.fr)) / 2, (abs(s.rl) + abs(s.rr)) / 2


def pedal(frame: TelemetryData) -> str:
    if frame.brake > BRAKE_THRESHOLD:
        return "brake"
    return "power" if frame.accel > ACCEL_THRESHOLD else "coast"


def _state(front: float, rear: float) -> str:
    if min(front, rear) > 1.0:
        return "both"
    if front > 1.0 and front > rear * SLIP_BIAS:
        return "front"
    if rear > 1.0 and rear > front * SLIP_BIAS:
        return "rear"
    return "other"


def _direction(frame: TelemetryData) -> int:
    if not frame.is_race_on or frame.speed_ms < SPEED_MIN_MS:
        return 0
    g = frame.g_force_lateral
    return 1 if g >= LATERAL_G_CORNER else -1 if g <= -LATERAL_G_CORNER else 0


def _clean(frame: TelemetryData) -> bool:
    return not (
        frame.hand_brake > 0
        or frame.smashable_vel_diff > 0.5
        or any(frame.wheel_on_rumble_strip.to_dict().values())
        or any(frame.wheel_in_puddle.to_dict().values())
    )


def _summarize(group: list[TelemetryData], complete: bool) -> dict:
    """Weight intervals by game time. Do not give the last frame an invented duration."""
    start, end = group[0], group[-1]
    duration = end.timestamp_ms - start.timestamp_ms
    times = {p: {"front": 0, "rear": 0, "both": 0, "other": 0} for p in PHASES}
    front_sum = rear_sum = speed_sum = throttle_sum = brake_sum = 0.0
    lift_ms = travel_ms = 0
    last_throttle = None
    for frame, following in pairwise(group):
        dt = following.timestamp_ms - frame.timestamp_ms
        front, rear = axle_slip(frame)
        state = _state(front, rear)
        times[pedal(frame)][state] += dt
        throttle_sum += frame.accel * dt
        brake_sum += frame.brake * dt
        if frame.accel >= 153:
            last_throttle = frame.timestamp_ms
        if (
            last_throttle is not None
            and frame.timestamp_ms - last_throttle <= 400
            and frame.accel <= 25
            and state == "rear"
        ):
            lift_ms += dt
        if state in ("front", "rear") and any(
            v > 0.96 or v < 0.04 for v in frame.suspension_travel.to_dict().values()
        ):
            travel_ms += dt
        front_sum += front * dt
        rear_sum += rear * dt
        speed_sum += frame.speed_kmh * dt

    lost = {key: sum(t[key] for t in times.values()) for key in ("front", "rear", "both")}
    bias = max(lost, key=lost.get)
    phase = max(PHASES, key=lambda p: times[p][bias])
    clean = all(_clean(f) for f in group)
    if lost[bias] < max(MIN_EVENT_MS, 0.2 * duration):
        bias, phase = "none", None
    elif sum(ms >= max(MIN_EVENT_MS, 0.2 * duration) for ms in lost.values()) > 1:
        bias, phase = "mixed", None
    if not complete:
        test = "partial"
    elif not clean:
        test = "unload"
    elif bias == "both":
        test = "both"
    elif bias in ("mixed", "none") or times[phase][bias] < MIN_EVENT_MS:
        test = "repeat"
    elif phase == "brake":
        test = "entry"
    elif phase == "power":
        test = "power"
    elif bias == "rear" and lift_ms >= 150:
        test = "lift"
    elif travel_ms >= MIN_EVENT_MS:
        test = "travel"
    else:
        test = bias + "_arb"

    def point(f):
        return [round(f.position_x, 1), round(f.position_y, 1), round(f.position_z, 1)]

    middle = min(group, key=lambda f: abs(f.timestamp_ms - start.timestamp_ms - duration / 2))
    return {
        "start_ms": start.timestamp_ms,
        "end_ms": end.timestamp_ms,
        "duration_ms": duration,
        "direction": "right" if _direction(start) > 0 else "left",
        "complete": complete,
        "clean": clean,
        "frames": len(group),
        "path": [point(start), point(middle), point(end)],
        "entry_kmh": round(start.speed_kmh, 1),
        "avg_kmh": round(speed_sum / duration, 1),
        "min_kmh": round(min(f.speed_kmh for f in group), 1),
        "exit_kmh": round(end.speed_kmh, 1),
        "front_slip": round(front_sum / duration, 3),
        "rear_slip": round(rear_sum / duration, 3),
        "throttle_pct": round(throttle_sum / duration / 2.55, 1),
        "brake_pct": round(brake_sum / duration / 2.55, 1),
        "entry_temp_c": round(start.tire_temp.avg(), 1)
        if min(start.tire_temp.to_dict().values()) > 0
        else None,
        "lift_ms": lift_ms,
        "travel_limit_ms": travel_ms,
        "phase_ms": times,
        "loss_ms": lost,
        "bias": bias,
        "phase": phase,
        "test": test,
        "suggestion": TESTS[test],
    }


def find_corners(frames: list[TelemetryData]) -> list[dict]:
    """Split on side changes, inactive frames, low lateral G and gaps."""
    result = []
    start = 0
    for i in range(1, len(frames) + 1):
        prev = frames[i - 1]
        side = _direction(prev)
        if i < len(frames) and (
            side == _direction(frames[i])
            and 0 < frames[i].timestamp_ms - prev.timestamp_ms <= MAX_GAP_MS
        ):
            continue
        if side and i - start >= 8 and prev.timestamp_ms - frames[start].timestamp_ms >= MIN_CORNER_MS:
            complete = (
                start > 0
                and i < len(frames)
                and frames[start - 1].is_race_on
                and frames[i].is_race_on
                and 0 < frames[start].timestamp_ms - frames[start - 1].timestamp_ms <= MAX_GAP_MS
                and 0 < frames[i].timestamp_ms - prev.timestamp_ms <= MAX_GAP_MS
            )
            result.append(_summarize(frames[start:i], bool(complete)))
        start = i
    return result


def compare_runs(a: dict, b: dict) -> dict:
    """Comparison of two selected segments. Deltas are B minus A, never a verdict."""
    x, y = a["corner"], b["corner"]
    reasons = []
    if a["demo"] != b["demo"]:
        reasons.append("source")
    if not a["car"]["ordinal"] or any(
        a["car"][k] != b["car"][k] for k in ("ordinal", "pi", "class", "drivetrain")
    ):
        reasons.append("car")
    if a["run_id"] == b["run_id"] and max(x["start_ms"], y["start_ms"]) <= min(x["end_ms"], y["end_ms"]):
        reasons.append("overlap")
    if not x["complete"] or not y["complete"]:
        reasons.append("partial")
    if not x["clean"] or not y["clean"]:
        reasons.append("disturbed")
    if (
        x["direction"] != y["direction"]
        or any(dist(c["path"][0], c["path"][-1]) < 5 for c in (x, y))
        or any(dist(s, t) > 20 for s, t in zip(x["path"], y["path"], strict=True))
    ):
        reasons.append("path")
    if min(x["entry_kmh"], y["entry_kmh"]) < 0.9 * max(x["entry_kmh"], y["entry_kmh"]):
        reasons.append("speed")
    if reasons:
        return {"comparable": False, "reasons": reasons}
    delta = {
        key: round(y[key] - x[key], 2) for key in ("entry_kmh", "min_kmh", "exit_kmh", "duration_ms")
    }
    for key in ("front", "rear", "both"):
        delta[key + "_pp"] = round(
            100 * (y["loss_ms"][key] / y["duration_ms"] - x["loss_ms"][key] / x["duration_ms"]), 1
        )
    cautions = []
    for key, limit in (("throttle_pct", 10), ("brake_pct", 10), ("entry_temp_c", 10)):
        if x.get(key) is not None and y.get(key) is not None:
            delta[key] = round(y[key] - x[key], 1)
            if abs(delta[key]) >= limit:
                cautions.append(key)
    if abs(delta["duration_ms"]) > 0.2 * x["duration_ms"]:
        cautions.append("duration")
    if delta["exit_kmh"] < -2 and min(delta["front_pp"], delta["rear_pp"], delta["both_pp"]) < -5:
        cautions.append("slower_exit")
    return {"comparable": True, "delta": delta, "cautions": cautions}
