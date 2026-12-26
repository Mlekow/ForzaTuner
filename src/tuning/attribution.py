"""Conservative checks for driver-input and setup experiments in FH6.

Thresholds are review prompts, not a calibrated vehicle model. The caller
declares what changed. Telemetry does not identify the actual setup.
"""

from __future__ import annotations

from math import dist

from .inputs import BINS

ADVICE = {
    "missing": "Capture a new reference with a full input profile and known temperatures.",
    "conditions": "Match the route, entry speed, tire temperature and run duration before judging the setup.",
    "inputs": "Inputs differ. Repeat with the same controls before crediting the setup.",
    "driver": "Driving inputs changed. Repeat with this setup and isolate one driving action.",
    "unknown": "Specify what changed between passes. Setup values are not part of the stream.",
    "variable": "Keep the setup. Repeat on the same line to check normal variation and slip timing.",
    "front_arb": "If the push matches your experience and the part is adjustable, try only front ARB −1.0.",
    "rear_arb": "If the loose rear matches your experience and the part is adjustable, try only rear ARB −1.0.",
    "revert": "Restore A and repeat the same corner to check baseline drift.",
    "no_signal": "No clear separation from the original setup. Keep A and collect more passes.",
    "drift": "The repeat of A moved too much to isolate B. Repeat the baseline.",
    "tradeoff": "Check exit speed and slip on the other axle before retaining B.",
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


def assess_pair(x, y, delta, cautions, intent):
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
    if flags:
        status = "conditions"
    elif changed:
        status = "driver" if intent == "driver" else "inputs"
    elif intent == "repeat":
        status = "variable"
        if (
            len(events) == 2
            and x.get("test") == y.get("test") == "baseline"
            and events[0]["axis"] == events[1]["axis"] in ("front", "rear")
            and abs(events[0]["distance_pct"] - events[1]["distance_pct"]) <= 10
            and abs(delta[events[0]["axis"] + "_pp"]) <= 10
            and abs(delta["exit_kmh"]) <= 2
        ):
            status = events[0]["axis"] + "_arb"
    elif intent == "setup":
        status = "revert"
    elif intent == "driver":
        status = "variable"
    else:
        status = "unknown"
    return _decision(
        status,
        intent=intent,
        matched=not flags and not changed,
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
    corners = [r["corner"] for r in (a, b, restored)]
    axis = (corners[0].get("event") or {}).get("axis")
    if axis not in ("front", "rear") or corners[0].get("test") in (None, "repeat", "travel"):
        return _decision("no_signal")
    shares = [round(c["loss_ms"][axis] * 100 / c["duration_ms"], 1) for c in corners]
    baseline, experiment, repeat = shares
    drift = round(abs(repeat - baseline), 1)
    change = round(experiment - (baseline + repeat) / 2, 1)
    other = "rear_pp" if axis == "front" else "front_pp"
    returned = corners[2].get("event")
    if (
        drift > 10
        or not returned
        or returned["axis"] != axis
        or abs(returned["distance_pct"] - corners[0]["event"]["distance_pct"]) > 10
        or corners[0].get("test") != corners[2].get("test")
        or abs(aa["delta"]["exit_kmh"]) > 2
    ):
        status = "drift"
    elif (experiment - baseline) * (experiment - repeat) <= 0 or min(
        abs(experiment - baseline), abs(experiment - repeat)
    ) < max(5, drift):
        status = "no_signal"
    elif change > 0:
        status = "worse"
    elif (
        corners[1].get("test") == "travel"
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
        baseline_spread_pp=drift,
        change_pp=change,
        exit_kmh=[c["exit_kmh"] for c in corners],
    )
