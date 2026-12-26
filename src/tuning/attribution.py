"""Conservative checks for driver-input and setup experiments in FH6.

Thresholds are review prompts, not a calibrated vehicle model. The caller
declares what changed. Telemetry does not identify the actual setup.
"""

from __future__ import annotations

from math import dist

from .inputs import BINS
from .matching import MAX_LANDMARK_M, MAX_LENGTH_DELTA
from .priorities import repeat_setting, repeated_pattern

ADVICE = {
    "personal_test": "Two passes differ from this car's comparable reference bends in the same direction. Check the part and test one change, then restore A.",
    "personal_hold": "The repeated symptom lacks consistent support from the car's own baseline. Keep settings and recheck conditions.",
    "profile_mismatch": "The baseline profiles differ. Repeat with the same setup, assists, tires and profile.",
    "setup_test": "After the driving check, try only the listed adjustment if adjustable. Restore A and compare.",
    "motion": "No consistent chassis response across unchanged runs. Check the slip windows before changing setup.",
    "missing": "Capture a new reference with a full input profile and known temperatures.",
    "conditions": "Recheck the flagged conditions and repeat before judging the setup.",
    "inputs": "Inputs differ. Repeat with the same controls before crediting the setup.",
    "driver": "Driving inputs changed. Repeat with this setup and isolate one driving action.",
    "unknown": "Specify what changed between passes. Setup values are not part of the stream.",
    "hold": "The symptom repeated. No single setting is isolated. Check the driving or road conditions first.",
    "variable": "Keep the setup. Repeat on the same line to check normal variation and slip timing.",
    "front_arb": "If the push matches your experience and the part is adjustable, try only front ARB −1.0.",
    "rear_arb": "If the loose rear matches your experience and the part is adjustable, try only rear ARB −1.0.",
    "revert": "Restore A and repeat the same corner to check baseline drift.",
    "no_signal": "No clear separation from the original setup. Keep A and collect more passes.",
    "drift": "The repeat of A moved too much to isolate B. Repeat the baseline.",
    "tradeoff": "Review wheelspin, suspension travel, speed, body response and opposite-axle slip before retaining B.",
    "candidate": "B reduced the target slip share versus both A passes. Repeat the sequence and check lap time.",
    "worse": "B increased the target slip share versus both A passes. Recheck with A.",
}


def _decision(status, **evidence):
    return {"status": status, "advice": ADVICE[status], **evidence}


# Both the compact verdict and the expanded dashboard use these same checks.
MEAN_LIMITS = {"throttle_pct": 10, "brake_pct": 10, "entry_temp_c": 10}
DURATION_FRACTION = 0.20


def difference(a, b, unit, limit, *, strict=False, delta=None):
    """Describe the rejection rule. Percent input differences are percentage points."""
    value = round(b - a, 9) if delta is None else delta
    limit = round(limit, 9)
    return {
        "a": a,
        "b": b,
        "unit": unit,
        "delta": value,
        "delta_unit": "pp" if unit == "%" else unit,
        "limit": limit,
        "operator": ">" if strict else ">=",
        "triggered": abs(value) > limit if strict else abs(value) >= limit,
    }


def _checks(x, y, a, b, delta):
    gaps = [dist(p, q) for p, q in zip(a["points"], b["points"], strict=True)]
    gap = max(gaps)
    checks = {
        "path_gap": {
            "delta": round(gap, 4),
            "delta_unit": "m",
            "limit": MAX_LANDMARK_M,
            "operator": ">",
            "triggered": gap > MAX_LANDMARK_M,
            "station_pct": 25 * gaps.index(gap),
        },
        "length_m": difference(
            a["length_m"],
            b["length_m"],
            "m",
            MAX_LENGTH_DELTA * max(a["length_m"], b["length_m"]),
            strict=True,
        ),
        "entry_kmh": difference(x["entry_kmh"], y["entry_kmh"], "km/h", 3, delta=delta["entry_kmh"]),
        "duration_ms": difference(
            x["duration_ms"],
            y["duration_ms"],
            "ms",
            DURATION_FRACTION * x["duration_ms"],
            strict=True,
            delta=delta["duration_ms"],
        ),
    }
    for key in ("brake", "throttle", "steer"):
        checks["approach_" + key] = difference(a["approach"][key], b["approach"][key], "%", 15)
    for key, limit in MEAN_LIMITS.items():
        unit = "°C" if key == "entry_temp_c" else "%"
        checks[key] = difference(x[key], y[key], unit, limit, delta=delta[key])
    return checks


def _input_changes(a, b, onsets):
    changes = []
    for key in ("brake", "throttle", "steer", "gear"):
        diff = [round(y - x, 1) for x, y in zip(a[key], b[key], strict=True)]
        limit = 1 if key == "gear" else 15
        for i, value in enumerate(diff):
            sustained = i + 1 < BINS and abs(diff[i + 1]) >= limit and value * diff[i + 1] > 0
            if abs(value) < limit or not (sustained or (key != "gear" and abs(value) >= 30)):
                continue
            count = 1 if key != "gear" and abs(value) >= 30 else 2
            lo, hi = 100 * i / BINS, 100 * (i + count) / BINS
            order = "unknown"
            if onsets:
                # Avoid calling a change a late correction when only one
                # of the two passes has reached its slip onset.
                if hi <= min(onsets):
                    order = "before"
                elif lo > max(onsets):
                    order = "after"
                elif any(lo <= onset < hi for onset in onsets):
                    order = "overlap"
                else:
                    order = "between"
            # A sustained change needs two adjacent, same-sign bins. Include both
            # values so the driver can reproduce the rule from a saved comparison.
            a_values = a[key][i : i + count]
            b_values = b[key][i : i + count]
            unstable = key == "gear" and any(not 1 <= g <= 10 for g in a_values + b_values)
            changes.append(
                {
                    "channel": key,
                    "from_pct": lo,
                    "to_pct": hi,
                    "order": order,
                    "delta": None if unstable else value,
                    "a": a_values,
                    "b": b_values,
                    "limit": 30 if count == 1 else limit,
                    "unstable": unstable,
                }
            )
            break
    return sorted(changes, key=lambda c: c["from_pct"])


def assess_pair(x, y, delta, cautions, intent, drivetrain):
    adjustment = None
    a, b = x.get("profile"), y.get("profile")
    missing = {}
    for arm, c, profile in (("a", x, a), ("b", y, b)):
        absent = [key for key in MEAN_LIMITS if c.get(key) is None]
        if not profile or not profile["resolved"]:
            absent.append("profile")
        elif not profile.get("approach"):
            absent.append("approach")
        if absent:
            missing[arm] = absent
    if missing:
        return _decision("missing", intent=intent, matched=False, changes=[], flags=[], missing=missing)
    events = [c["event"] for c in (x, y) if c.get("event")]
    changes = _input_changes(a, b, [e["distance_pct"] for e in events])
    checks = _checks(x, y, a, b, delta)
    flags = []
    if checks["path_gap"]["triggered"] or checks["length_m"]["triggered"]:
        flags.append("line")
    if any(checks["approach_" + k]["triggered"] for k in ("brake", "throttle", "steer")):
        flags.append("approach")
    if checks["entry_kmh"]["triggered"]:
        flags.append("entry")
    if any(not 1 <= e["gear"] <= 10 for e in events):
        # A raw transition code at onset cannot establish a repeated steady gear.
        flags.append("event_gear")
        checks["event_gear"] = {
            "a": (x.get("event") or {}).get("gear"),
            "b": (y.get("event") or {}).get("gear"),
            "triggered": True,
        }
    flags.extend(k for k in ("entry_temp_c", "duration") if k in cautions)
    changed = bool(changes or {"throttle_pct", "brake_pct"}.intersection(cautions))
    references = [c.get("benchmark") or {} for c in (x, y)]
    mismatch = len({ref.get("label") for ref in references if ref.get("label")}) > 1
    if mismatch and intent != "setup":
        status = "profile_mismatch"
    elif flags:
        status = "conditions"
    elif changed:
        status = "driver" if intent == "driver" else "inputs"
    elif intent == "repeat":
        status = "variable"
        if repeated_pattern(x, y, delta):
            adjustment = repeat_setting(x, y, drivetrain)
            status = "hold"
            if adjustment:
                status = adjustment["axis"] + "_arb" if adjustment["key"] == "arb" else "setup_test"
                # A mature baseline may veto a generic step. It never invents
                # a component, unlocks a single pass or increases the step.
                expected = "push" if adjustment["axis"] == "front" else "rotation"
                if any(ref.get("ranges") or ref.get("status") == "pending" for ref in references):
                    if all(ref.get("status") == expected for ref in references):
                        status = "personal_test"
                        adjustment["prior_matches"] = [ref["count"] for ref in references]
                        adjustment["reference_ranges"] = references[0]["ranges"]
                    else:
                        status = "personal_hold"
                        adjustment = None
        elif len(events) == 2 and any(
            (c.get("dynamics") or {}).get("motion", {}).get("state") != "supported" for c in (x, y)
        ):
            status = "motion"
    elif intent == "setup":
        status = "revert"
    elif intent == "driver":
        status = "variable"
    else:
        status = "unknown"
    return _decision(
        status,
        intent=intent,
        adjustment=adjustment,
        matched=not flags and not changed and status != "profile_mismatch",
        changes=changes,
        flags=flags,
        checks=checks,
        profiles=[ref["label"] for ref in references] if status == "profile_mismatch" else None,
        max_path_gap_m=round(checks["path_gap"]["delta"], 1),
    )


def check_return(a, b, restored, ab, aa, ba):
    """Evaluate a pre-specified A-axis against *both* baselines, without a significance claim."""
    for pair, result in (("ab", ab), ("aa", aa), ("ba", ba)):
        if not result["attribution"]["matched"]:
            check = result["attribution"]
            return _decision(
                check["status"],
                mismatch=pair,
                flags=check["flags"],
                changes=check["changes"],
                checks=check.get("checks", {}),
                profiles=check.get("profiles"),
                missing=check.get("missing", {}),
            )
    if aa["attribution"]["status"] == "personal_hold":
        return _decision("personal_hold", mismatch="aa")
    corners = [r["corner"] for r in (a, b, restored)]
    axis = (corners[0].get("event") or {}).get("axis")
    original = corners[0].get("dynamics") or {}
    repeat_motion = corners[2].get("dynamics") or {}
    if (
        axis not in ("front", "rear")
        or not corners[0].get("test")
        or (corners[0].get("test") == "repeat" and original.get("cause") != "lift")
    ):
        return _decision("no_signal")
    shares = [round(c["loss_ms"][axis] * 100 / c["duration_ms"], 1) for c in corners]
    baseline, experiment, repeat = shares
    drift = round(abs(repeat - baseline), 1)
    change = round(experiment - (baseline + repeat) / 2, 1)
    other = "rear_pp" if axis == "front" else "front_pp"
    returned = corners[2].get("event")
    # Even a B pass without a sustained lateral event can lose drive traction.
    first, trial, last = [(c.get("dynamics") or {}).get("power_slip_ms") or {} for c in corners]
    new_slip = [
        k
        for k, ms in trial.items()
        if ms >= 120 and k in first and k in last and max(first[k], last[k]) < 120
    ]
    if (
        drift > 10
        or not returned
        or returned["axis"] != axis
        or abs(returned["distance_pct"] - corners[0]["event"]["distance_pct"]) > 10
        or corners[0].get("test") != corners[2].get("test")
        or original.get("cause") != repeat_motion.get("cause")
        or abs(aa["delta"]["exit_kmh"]) > 2
    ):
        status = "drift"
    elif (
        any(
            (c.get("dynamics") or {}).get("motion", {}).get("state") != "supported"
            for c in (corners[0], corners[2])
        )
        or (corners[1].get("dynamics") or {}).get("motion", {}).get("state") == "conflict"
    ):
        status = "motion"
    elif (experiment - baseline) * (experiment - repeat) <= 0 or min(
        abs(experiment - baseline), abs(experiment - repeat)
    ) < max(5, drift):
        status = "no_signal"
    elif change > 0:
        status = "worse"
    elif (
        new_slip
        or (corners[1].get("dynamics") or {}).get("cause") in ("compression", "extension", "travel")
        or corners[1].get("travel_limit_ms", 0) >= 200
        or corners[1].get("test") == "travel"
        or ab["delta"]["min_kmh"] < -3
        or ba["delta"]["min_kmh"] > 3
        or ab["delta"]["exit_kmh"] < -2
        or ba["delta"]["exit_kmh"] > 2
        or any(ab["delta"][k] >= 5 or ba["delta"][k] <= -5 for k in (other, "both_pp"))
    ):
        status = "tradeoff"
    else:
        status = "candidate"
    return _decision(
        status,
        axis=axis,
        shares_pct=shares,
        new_power_slip=new_slip,
        baseline_spread_pp=drift,
        change_pp=change,
        exit_kmh=[c["exit_kmh"] for c in corners],
    )
