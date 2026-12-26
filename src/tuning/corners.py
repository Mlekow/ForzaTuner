"""Corner candidates from FH6 lateral acceleration, not track-specific turn IDs."""

from __future__ import annotations

from itertools import pairwise
from math import dist

from src.telemetry.packet import TelemetryData

from .attribution import (
    DURATION_FRACTION,
    MEAN_LIMITS,
    assess_pair,
    check_return,
    difference,
)
from .dynamics import diagnose_corner
from .inputs import (
    CONTEXT_MS,
    MAX_INPUT_GAP_MS,
    first_event,
    input_profile,
    speed_mismatch,
)
from .matching import earlier_session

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
    "baseline": "Leave the setup unchanged. Pin this pass and repeat with the same line, entry speed and controls.",
    "release": "Try releasing the brake more progressively at the same entry speed. Keep the setup unchanged.",
    "signal": "Check local speed channels and missing frames. Capture this corner again.",
    "lift": "Try easing off the throttle progressively. Check rear slip with the same setup.",
    "travel": "Check travel near the limit on smooth pavement before changing an anti-roll bar.",
    "repeat": "Repeat the same bend at similar speed and line. Keep the setup unchanged.",
    "entry": "Try braking 5 m earlier. Keep the setup and turn-in point fixed.",
    "power": "Delay throttle pickup by 0.2 s. Repeat with the same gear and entry speed.",
    "both": "Try a 5 km/h slower entry. Both axles show high slip. Leave the setup alone.",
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


def turn_direction(frame: TelemetryData) -> int:
    if not frame.is_race_on or frame.speed_ms < SPEED_MIN_MS:
        return 0
    g = frame.g_force_lateral
    return 1 if g >= LATERAL_G_CORNER else -1 if g <= -LATERAL_G_CORNER else 0


def interference(frame: TelemetryData):
    """Signals that disqualify a pass. A collision proxy cannot prove a collision."""
    if frame.hand_brake > 0:
        yield "handbrake"
    if frame.smashable_vel_diff > 0.5:
        yield "impact"
    if any(frame.wheel_on_rumble_strip.to_dict().values()):
        yield "kerb"
    if any(frame.wheel_in_puddle.to_dict().values()):
        yield "puddle"


def _clean(frame: TelemetryData) -> bool:
    return not any(interference(frame))


def _summarize(group: list[TelemetryData], complete: bool, prior, edges) -> dict:
    """Weight intervals by game time. Do not give the last frame an invented duration."""
    start, end = group[0], group[-1]
    duration = end.timestamp_ms - start.timestamp_ms
    times = {p: {"front": 0, "rear": 0, "both": 0, "other": 0} for p in PHASES}
    front_sum = rear_sum = speed_sum = throttle_sum = brake_sum = 0.0
    travel_ms = 0
    states = []
    for frame, following in pairwise(group):
        dt = following.timestamp_ms - frame.timestamp_ms
        front, rear = axle_slip(frame)
        state = _state(front, rear)
        times[pedal(frame)][state] += dt
        throttle_sum += frame.accel * dt
        brake_sum += frame.brake * dt
        states.append(state)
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
    leading_axis = bias
    suspect = sum(map(speed_mismatch, group)) >= len(group) * 0.2 or any(
        b.timestamp_ms - a.timestamp_ms > MAX_INPUT_GAP_MS for a, b in pairwise(group)
    )
    clean = not suspect and all(_clean(f) for f in group + edges)
    if lost[bias] < max(MIN_EVENT_MS, 0.2 * duration):
        bias, phase = "none", None
    elif sum(ms >= max(MIN_EVENT_MS, 0.2 * duration) for ms in lost.values()) > 1:
        bias, phase = "mixed", None
    profile, distance = input_profile(group, prior)
    prior_state = _state(*axle_slip(prior[-1])) if prior else None
    event = first_event(group, prior, states, leading_axis, distance, MIN_EVENT_MS, prior_state)
    if not complete:
        test = "partial"
    elif suspect:
        test = "signal"
    elif not clean:
        test = "unload"
    elif not event or bias in ("none", "mixed"):
        test = "repeat"
    elif bias == "both":
        test = "both"
    elif event["preexisting"]:
        test = "repeat"
    elif event["brake_pct"] > 20:
        test = "entry"
    elif event["throttle_pct"] >= 30:
        test = "power"
    elif bias == "rear" and event["lift_ms"] is not None:
        test = "lift"
    elif event["brake_release_ms"] is not None:
        test = "release"
    elif travel_ms >= MIN_EVENT_MS:
        test = "travel"
    elif (
        event["context_ms"] < 300
        or event["brake_pct"] > 5
        or event["lift_ms"] is not None
        or phase != "coast"
        or times["brake"][bias] >= MIN_EVENT_MS
        or times["power"][bias] >= MIN_EVENT_MS
    ):
        test = "repeat"
    else:
        test = "baseline"

    def point(f):
        return [round(f.position_x, 1), round(f.position_y, 1), round(f.position_z, 1)]

    middle = min(group, key=lambda f: abs(f.timestamp_ms - start.timestamp_ms - duration / 2))
    corner = {
        "start_ms": start.timestamp_ms,
        "end_ms": end.timestamp_ms,
        "duration_ms": duration,
        "direction": "right" if turn_direction(start) > 0 else "left",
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
        "profile": profile,
        "event": event,
        "travel_limit_ms": travel_ms,
        "phase_ms": times,
        "loss_ms": lost,
        "bias": bias,
        "phase": phase,
        "test": test,
        "suggestion": TESTS[test],
    }
    corner["dynamics"] = diagnose_corner(group, corner)
    # Preserve legacy test codes for readers of earlier reviews, but keep
    # the actual advice consistent between API, MCP and dashboard.
    if clean and complete and bias in ("front", "rear"):
        corner["suggestion"] = corner["dynamics"]["priorities"]["first"]
    return corner


def find_corners(frames: list[TelemetryData]) -> list[dict]:
    """Split on side changes, inactive frames, low lateral G and gaps."""
    result = []
    start = 0
    for i in range(1, len(frames) + 1):
        prev = frames[i - 1]
        side = turn_direction(prev)
        if i < len(frames) and (
            side == turn_direction(frames[i])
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
            prior = []
            for j in range(start - 1, -1, -1):
                f = frames[j]
                if (
                    not f.is_race_on
                    or frames[start].timestamp_ms - f.timestamp_ms > CONTEXT_MS
                    or not 0 < frames[j + 1].timestamp_ms - f.timestamp_ms <= MAX_INPUT_GAP_MS
                ):
                    break
                prior.append(f)
            prior.reverse()
            # A short dip below the threshold must not turn a single interrupted
            # maneuver into two independent clean tests.
            edges = []
            for indices, anchor in (
                (range(start - 1, -1, -1), frames[start]),
                (range(i, len(frames)), prev),
            ):
                for j in indices:
                    if abs(frames[j].timestamp_ms - anchor.timestamp_ms) > MAX_INPUT_GAP_MS:
                        break
                    edges.append(frames[j])
                    if turn_direction(frames[j]) == side:
                        complete = False
            result.append(_summarize(frames[start:i], bool(complete), prior, edges))
        start = i
    return result


def compare_runs(a: dict, b: dict, intent: str = "unknown") -> dict:
    """Comparison of two selected segments. Deltas are B minus A, never a verdict."""
    x, y = a["corner"], b["corner"]
    reasons = []
    if any(r["run_id"].startswith("replay-") for r in (a, b)):
        reasons.append("recovered")
    if a["demo"] != b["demo"]:
        reasons.append("source")
    if not a["car"]["ordinal"] or any(
        a["car"][k] != b["car"][k] for k in ("ordinal", "pi", "class", "drivetrain")
    ):
        reasons.append("car")
    if a["run_id"] == b["run_id"] and max(x["start_ms"], y["start_ms"]) <= min(x["end_ms"], y["end_ms"]):
        reasons.append("overlap")
    elif earlier_session(a, b) or (a["run_id"] == b["run_id"] and x["start_ms"] > y["start_ms"]):
        reasons.append("order")
    if not x["complete"] or not y["complete"]:
        reasons.append("partial")
    if not x["clean"] or not y["clean"]:
        reasons.append("disturbed")
    vectors = [
        [end - start for start, end in zip(c["path"][0], c["path"][-1], strict=True)] for c in (x, y)
    ]
    wrong_way = sum(u * v for u, v in zip(*vectors, strict=True)) <= 0
    gap = max(dist(s, t) for s, t in zip(x["path"], y["path"], strict=True))
    short_path = any(dist(c["path"][0], c["path"][-1]) < 5 for c in (x, y))
    if wrong_way or x["direction"] != y["direction"] or short_path or gap > 20:
        reasons.append("path")
    speed_check = difference(
        x["entry_kmh"], y["entry_kmh"], "km/h", 0.1 * max(x["entry_kmh"], y["entry_kmh"]), strict=True
    )
    if speed_check["triggered"]:
        reasons.append("speed")
    if reasons:
        # Expose only the failed eligibility checks. No outcome deltas across different bends.
        checks = {}
        if "speed" in reasons:
            checks["speed"] = speed_check
        if "path" in reasons:
            checks["path"] = {
                "gap_m": round(gap, 3),
                "limit_m": 20,
                "opposite": wrong_way,
                "short_path": short_path,
                "direction": [x["direction"], y["direction"]],
            }
        return {"comparable": False, "reasons": reasons, "checks": checks}
    delta = {
        key: round(y[key] - x[key], 2) for key in ("entry_kmh", "min_kmh", "exit_kmh", "duration_ms")
    }
    for key in ("front", "rear", "both"):
        delta[key + "_pp"] = round(
            100 * (y["loss_ms"][key] / y["duration_ms"] - x["loss_ms"][key] / x["duration_ms"]), 1
        )
    cautions = []
    for key, limit in MEAN_LIMITS.items():
        if x.get(key) is not None and y.get(key) is not None:
            delta[key] = round(y[key] - x[key], 1)
            if abs(delta[key]) >= limit:
                cautions.append(key)
    if abs(delta["duration_ms"]) > DURATION_FRACTION * x["duration_ms"]:
        cautions.append("duration")
    if delta["exit_kmh"] < -2 and min(delta["front_pp"], delta["rear_pp"], delta["both_pp"]) < -5:
        cautions.append("slower_exit")
    assessment = assess_pair(x, y, delta, cautions, intent, a["car"]["drivetrain"])
    return {"comparable": True, "delta": delta, "cautions": cautions, "attribution": assessment}


def compare_experiment(a, b, intent="unknown", restored=None):
    """Reject mismatched or overlapping runs even in the optional third arm."""
    result = compare_runs(a, b, intent)
    if not result["comparable"] or restored is None:
        return result
    if intent != "setup":
        raise ValueError("A return to baseline requires a setup test")
    aa = compare_runs(a, restored, "repeat")
    ba = compare_runs(b, restored, "setup")
    for label, other in (("aa", aa), ("ba", ba)):
        if not other["comparable"]:
            return {**other, "restored_mismatch": True, "mismatch": label}
    result["return_check"] = check_return(a, b, restored, result, aa, ba)
    return result
