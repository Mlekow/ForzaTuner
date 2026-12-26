"""Conservative checks for driver-input and setup experiments in FH6.

Thresholds are review prompts, not a calibrated vehicle model. The caller
declares what changed. Telemetry does not identify the actual setup.
"""

from __future__ import annotations

from math import dist

from .inputs import BINS
from .priorities import repeat_setting, repeated_pattern

ADVICE = {
    "personal_test": "Two passes differ from this car's comparable reference bends in the same direction. Check the part and test one change, then restore A.",
    "personal_hold": "The repeated symptom lacks consistent support from the car's own baseline. Keep settings and recheck conditions.",
    "profile_mismatch": "The baseline profiles differ. Repeat with the same setup, assists, tires and profile.",
    "setup_test": "After the driving check, try only the listed adjustment if adjustable. Restore A and compare.",
    "motion": "No consistent chassis response across unchanged runs. Check the slip windows before changing setup.",
    "missing": "Capture a new reference with a full input profile and known temperatures.",
    "conditions": "Match the route, entry speed, tire temperature and run duration before judging the setup.",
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


def _input_changes(a, b, onsets):
    changes = []
    for key in ("brake", "throttle", "steer", "gear"):
        diff = [round(y - x, 1) for x, y in zip(a[key], b[key], strict=True)]
        limit = 1 if key == "gear" else 15
        for i, value in enumerate(diff):
            sustained = i + 1 < BINS and abs(diff[i + 1]) >= limit and value * diff[i + 1] > 0
            if abs(value) < limit or not (sustained or (key != "gear" and abs(value) >= 30)):
                continue
            lo, hi = 100 * i / BINS, 100 * (i + 1) / BINS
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
            changes.append(
                {"channel": key, "from_pct": lo, "to_pct": hi, "delta": value, "order": order}
            )
            break
    return sorted(changes, key=lambda c: c["from_pct"])


def assess_pair(x, y, delta, cautions, intent, drivetrain):
    adjustment = None
    a, b = x.get("profile"), y.get("profile")
    if any(not p or not p["resolved"] or not p.get("approach") for p in (a, b)) or not all(
        k in delta for k in ("entry_temp_c", "throttle_pct", "brake_pct")
    ):
        return _decision("missing", intent=intent, matched=False, changes=[], flags=[])
    events = [c["event"] for c in (x, y) if c.get("event")]
    changes = _input_changes(a, b, [e["distance_pct"] for e in events])
    gap = max(dist(p, q) for p, q in zip(a["points"], b["points"], strict=True))
    flags = []
    if gap > 5 or min(a["length_m"], b["length_m"]) < 0.9 * max(a["length_m"], b["length_m"]):
        flags.append("line")
    if any(abs(a["approach"][k] - b["approach"][k]) >= 15 for k in ("brake", "throttle", "steer")):
        flags.append("approach")
    if abs(delta["entry_kmh"]) >= 3:
        flags.append("entry")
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
        max_path_gap_m=round(gap, 1),
    )


def check_return(a, b, restored, ab, aa, ba):
    """Evaluate a pre-specified A-axis against *both* baselines, without a significance claim."""
    for pair, result in (("ab", ab), ("aa", aa), ("ba", ba)):
        if not result["attribution"]["matched"]:
            check = result["attribution"]
            return _decision(
                check["status"], mismatch=pair, flags=check["flags"], changes=check["changes"]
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
