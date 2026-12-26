"""Fixed, chronological A/A pairs from a single local replay.

Eligibility uses recording quality, geometry, conditions and driving only.
Slip, speed outcomes, body response and subjective agreement never select
the sample. They can veto the next experiment, not improve repeatability.
"""

from __future__ import annotations

from collections import Counter
from math import ceil
from statistics import median, median_low

from .attribution import MEAN_LIMITS, _input_changes, difference
from .corners import compare_runs
from .matching import CAR_FIELDS, earlier_session
from .measurement import MAX_GAP_MS
from .priorities import repeated_pattern

TARGET = 12
APPROACH = ("approach_brake", "approach_throttle", "approach_steer")
DIRECT = ("entry_kmh", "min_kmh", "exit_kmh", "duration_ms", *MEAN_LIMITS)
SHARES = ("front", "rear", "both")
METRICS = (*DIRECT, *APPROACH, "front_pp", "rear_pp", "both_pp", "gate_ms", "onset_pct")


def _where(onset):
    if onset is None:
        return "unknown"
    if onset < 100 / 3:
        return "entry"
    return "mid" if onset < 200 / 3 else "exit"


def _label_match(row):
    """Subjective bend thirds are distinct from brake/coast/power phase."""
    label = row["label"]
    if not label or label["kind"] == "uncertain" or not row["axis"]:
        return None
    if label["kind"] == "normal":
        return row["axis"] == "none"
    if label["kind"] == "mixed":
        return row["axis"] in ("both", "mixed")
    expected = {"push": "front", "loose": "rear"}[label["kind"]]
    return row["axis"] == expected and label.get("phase", "unknown") in ("unknown", row["where"])


def _visit(visit, no):
    reasons = list(visit.get("reasons", []))
    if (visit.get("label") or {}).get("disturbed"):
        reasons.append("manual")
    if visit.get("max_gap_ms") is None:
        reasons.append("missing")
    elif visit["max_gap_ms"] > MAX_GAP_MS:
        reasons.append("gap")
    run = visit.get("run")
    c = run["corner"] if run else {}
    profile = c.get("profile") or {}
    approach = profile.get("approach") or {}
    event = c.get("event") or {}
    dynamics = c.get("dynamics") or {}
    motion = dynamics.get("motion") or {}
    if not run:
        if not reasons:
            reasons.append("missing")
    else:
        if run["demo"] or run["run_id"].startswith("sample-"):
            reasons.append("source")
        if run["run_id"].startswith("replay-"):
            reasons.append("recovered")
        if not run["car"]["ordinal"]:
            reasons.append("car")
        if not c["complete"]:
            reasons.append("partial")
        if not c["clean"]:
            reasons.append("disturbed")
        if not profile.get("resolved"):
            reasons.append("profile")
        elif not approach:
            reasons.append("approach")
        reasons.extend(key for key in MEAN_LIMITS if c.get(key) is None)
        if event and not 1 <= event["gear"] <= 10:
            reasons.append("event_gear")

    row = {
        "no": no,
        "pair": (no + 1) // 2,
        **{
            k: visit.get(k)
            for k in ("index", "segment", "offset_ms", "max_m", "gate_ms", "max_gap_ms", "label")
        },
        "fragments": visit.get("fragments", []),
        "signals_ms": visit.get("signals_ms", {}),
        "gates": visit.get("gates", []),
        "reasons": list(dict.fromkeys(reasons)),
        **{key: c.get(key) for key in DIRECT},
        **{key: approach.get(key.removeprefix("approach_")) for key in APPROACH},
        "axis": c.get("bias"),
        "event_axis": event.get("axis"),
        "gear": event.get("gear"),
        "onset_pct": event.get("distance_pct"),
        "where": _where(event.get("distance_pct")),
        "cause": dynamics.get("cause"),
        "phase": c.get("phase"),
        "motion": motion.get("state"),
        "benchmark": (c.get("benchmark") or {}).get("status"),
        "baseline_veto": False,
        "supported": c.get("bias") in ("front", "rear")
        and motion.get("state") == "supported"
        and motion.get("axis") == c["bias"] == event.get("axis"),
    }
    for axis in SHARES:
        row[axis + "_pp"] = round(100 * c["loss_ms"][axis] / c["duration_ms"], 2) if c else None
    row["label_match"] = _label_match(row)
    return row


def _ledger(visits):
    """Guard against reusing a pass even across pair boundaries."""
    rows, seen, last = [], set(), {}
    previous = vehicle = None
    for no, visit in enumerate(visits, 1):
        row = _visit(visit, no)
        rows.append(row)
        run = visit.get("run")
        if not run:
            continue
        c = run["corner"]
        prior = last.get(run["run_id"])
        if (
            row["index"] is not None
            and row["index"] in seen
            or prior
            and max(c["start_ms"], prior["start_ms"]) <= min(c["end_ms"], prior["end_ms"])
        ):
            row["reasons"].append("overlap")
        elif (prior and c["start_ms"] < prior["start_ms"]) or (
            previous and earlier_session(previous, run)
        ):
            row["reasons"].append("order")
        seen.add(row["index"])
        last[run["run_id"]] = c
        previous = run
        if "car" not in row["reasons"]:
            car = tuple(run["car"][k] for k in CAR_FIELDS)
            if vehicle is None:
                vehicle = car
            elif vehicle != car:
                row["reasons"].append("car")
    return rows


def _pair(rows, visits):
    first = rows[0]
    pair = {
        "no": first["pair"],
        "first": first["no"],
        "second": None,
        "status": "pending",
        "reasons": list(first["reasons"]),
        "delta": {},
        "checks": {},
        "changes": [],
        "consistent": None,
        "repeated": False,
        "diagnosis": None,
        "attribution": None,
    }
    if len(rows) == 1:
        first["status"] = "rejected" if first["reasons"] else "pending"
        return pair, None

    second = rows[1]
    pair["second"] = second["no"]
    reasons = pair["reasons"]
    reasons.extend(second["reasons"])
    a, b = (v.get("run") for v in visits)
    assessment = {}
    if a and b:
        comparison = compare_runs(a, b, "repeat")
        reasons.extend(comparison.get("reasons", []))
        assessment = comparison.get("attribution", {})
        checks = assessment.get("checks", comparison.get("checks", {}))
        status = assessment.get("status")
        if status in ("front_arb", "rear_arb"):
            status = "setup_test"
        pair.update(checks=checks, changes=assessment.get("changes", []), attribution=status)
        if comparison["comparable"]:
            delta = comparison["delta"]
            for key in (*APPROACH, "gate_ms", "onset_pct"):
                if key == "onset_pct" and first["event_axis"] != second["event_axis"]:
                    continue
                if first[key] is not None and second[key] is not None:
                    delta[key] = round(second[key] - first[key], 2)
            pair["delta"] = delta
            # Tighten only the controls used for this repeatability study.
            for key in APPROACH:
                if key in delta:
                    checks[key] = difference(first[key], second[key], "%", 10, strict=True)
            if "entry_temp_c" in delta:
                checks["entry_temp_c"] = difference(
                    first["entry_temp_c"], second["entry_temp_c"], "°C", 5
                )
            reasons.extend(key for key, check in checks.items() if check["triggered"])
            reasons.extend("input_" + change["channel"] for change in pair["changes"])
            if assessment["status"] == "profile_mismatch":
                reasons.append("profile_mismatch")
            if not reasons and not assessment["matched"]:
                reasons.append("missing")
    pair["reasons"] = list(dict.fromkeys(reasons))
    pair["status"] = "rejected" if reasons else "accepted"
    for row in rows:
        row["status"] = "rejected" if row["reasons"] else "withheld" if reasons else "accepted"
    if reasons:
        return pair, None
    # Count a repeated absence separately. It is never a setting candidate.
    if first["axis"] != "none" or second["axis"] != "none":
        pair["consistent"] = all(row["supported"] for row in rows) and all(
            first[k] == second[k] for k in ("axis", "cause", "phase")
        )
        if pair["consistent"]:
            pair["diagnosis"] = first["axis"]
            pair["repeated"] = repeated_pattern(a["corner"], b["corner"], pair["delta"])
    return pair, assessment.get("adjustment") if pair["repeated"] else None


def _variation(pairs, rows, key):
    """Signed second-minus-first deltas. Drift uses chronological pair centers."""
    values, centers = [], []
    for p in pairs:
        if key in p["delta"]:
            values.append(p["delta"][key])
            centers.append((rows[p["first"] - 1][key] + rows[p["second"] - 1][key]) / 2)
    n = len(values)
    half = n // 2
    middle = median(values) if n else None
    return {
        "n": n,
        "median": round(middle, 3) if n else None,
        "median_abs": round(median(map(abs, values)), 3) if n else None,
        "mad": round(median(abs(v - middle) for v in values), 3) if n else None,
        "max_abs": max(map(abs, values), default=None),
        "center": round(median(centers), 3) if n else None,
        "span": round(max(centers) - min(centers), 3) if n >= 2 else None,
        "drift": round(median(centers[-half:]) - median(centers[:half]), 3) if half >= 2 else None,
    }


def _diagnosis(accepted, rows, visits):
    patterns = {}
    for p in accepted:
        if p["repeated"]:
            i = p["first"] - 1
            r = rows[i]
            patterns[p["no"]] = (
                r["axis"],
                r["cause"],
                r["phase"],
                r["gear"],
                visits[i]["run"]["corner"]["test"],
            )
    counts = Counter(patterns.values())
    pattern = counts.most_common(1)[0][0] if counts else (None,) * 5
    dominant = [p for p in accepted if patterns.get(p["no"]) == pattern]
    labels = [
        r["label_match"] for r in rows if r["status"] == "accepted" and r["label_match"] is not None
    ]
    diagnosis = {
        "agreement": sum(p["consistent"] is True for p in accepted),
        "absence": sum(p["consistent"] is None for p in accepted),
        "supported": sum(
            all(rows[p[k] - 1]["supported"] for k in ("first", "second")) for p in accepted
        ),
        "repeated": len(patterns),
        "dominant": len(dominant),
        "anchor_pass": dominant[0]["first"] if dominant else None,
        "minimum": max(4, ceil(0.8 * len(accepted))),
        "axis": pattern[0],
        "cause": pattern[1],
        "phase": pattern[2],
        "gear": pattern[3],
        "labels": len(labels),
        "label_matches": sum(labels),
    }
    return diagnosis, dominant


def _instability(metrics, axis):
    # A/B/A effect and side-effect guards set the noise budget. Inspect
    # every pair, the spread between pair centers and slower chronological
    # drift. Alternating fast and slow pairs can otherwise look stable.
    limits = {"exit_kmh": (2, True), "min_kmh": (3, True)}
    if axis:
        # The opposite axle and simultaneous loss also matter. A/B/A would
        # flag these changes as adverse even if the primary signal improved.
        limits.update({k + "_pp": (5, False) for k in SHARES})
        limits["onset_pct"] = (10, True)

    def outside(key, stat):
        value = metrics[key][stat]
        limit, strict = limits[key]
        return value is not None and (abs(value) > limit if strict else abs(value) >= limit)

    noise = [k for k in limits if outside(k, "max_abs")]
    limits.update(entry_kmh=(3, False), entry_temp_c=(5, False), **dict.fromkeys(APPROACH, (10, True)))
    limits.update(brake_pct=(10, False), throttle_pct=(10, False))
    for key, (limit, strict) in limits.items():
        metrics[key]["guard"] = {"limit": limit, "operator": ">" if strict else ">="}
    span = [k for k in limits if outside(k, "span")]
    drift = [k for k in limits if outside(k, "drift")]
    return list(dict.fromkeys(noise + span)), span, drift


def _control_center(profiles):
    # Retain a recorded discrete gear. Never manufacture gear 3.5 across a shift.
    return {
        k: [
            (median_low if k == "gear" else median)(bin_values)
            for bin_values in zip(*(p[k] for p in profiles), strict=True)
        ]
        for k in ("brake", "throttle", "steer", "gear")
    }


def _input_shifts(accepted, visits):
    """Retain both abrupt and cumulative shifts even if within-pair inputs agree.

    Compare each accepted pair center to the first and previous accepted
    centers. Comparing only to the global median could halve and hide a
    sustained 16 pp change. Use the same 20-bin rule as ordinary A/A.
    """
    centers = {}
    shifts = []
    previous = None
    for p in accepted:
        center = _control_center(
            [visits[p[k] - 1]["run"]["corner"]["profile"] for k in ("first", "second")]
        )
        if previous is not None:
            first = next(iter(centers))
            for ref in dict.fromkeys((previous, first)):
                for change in _input_changes(centers[ref], center, []):
                    shifts.append({"reference": ref, "pair": p["no"], **change})
        previous = p["no"]
        centers[previous] = center
    half = len(accepted) // 2
    if half >= 2:
        sequence = list(centers.values())
        early, late = _control_center(sequence[:half]), _control_center(sequence[-half:])
        for change in _input_changes(early, late, []):
            shifts.append({"reference": None, "pair": None, **change})
    return shifts


def _benchmark_checks(visits, rows, accepted, axis):
    labels = set()
    expected = {"front": "push", "rear": "rotation"}.get(axis)
    for v, row in zip(visits, rows, strict=True):
        if not v.get("run") or "car" in row["reasons"]:
            continue
        ref = v["run"]["corner"].get("benchmark") or {}
        if ref.get("label"):
            labels.add(ref["label"])
        if (
            expected
            and row["status"] == "accepted"
            and (ref.get("ranges") or row["benchmark"] == "pending")
        ):
            row["baseline_veto"] = row["benchmark"] != expected
    for p in accepted:
        if p["attribution"] == "personal_hold":
            # The mature pass may agree, but its partner lacks a comparable prior.
            for key in ("first", "second"):
                r = rows[p[key] - 1]
                r["baseline_veto"] = r["benchmark"] != expected
    return len(labels) > 1, any(r["baseline_veto"] for r in rows)


def analyze_aa(visits: list[dict], *, confirmed: bool = False, integrity: bool = True) -> dict:
    """Analyze every passage returned by discover_visits, in the original order."""
    rows = _ledger(visits)
    pairs, settings = [], {}
    for i in range(0, len(rows), 2):
        pair, setting = _pair(rows[i : i + 2], visits[i : i + 2])
        pairs.append(pair)
        if setting:
            settings[pair["no"]] = {k: setting[k] for k in ("key", "axis", "name", "name_zh")}
    accepted = [p for p in pairs if p["status"] == "accepted"]
    qualified = len(accepted)
    required = max(5, ceil(0.8 * (len(rows) // 2)))
    diagnosis, dominant = _diagnosis(accepted, rows, visits)
    axis = diagnosis["axis"]
    # Never compute onset noise only on repeated_pattern successes: a
    # >10 pp shift itself prevents a repeat. Include *every* accepted pair
    # with two observed onsets on the target axle, even below the alert
    # threshold or with conflicting motion, diagnosis or gear.
    onsets = [
        p
        for p in accepted
        if axis and all(rows[p[k] - 1]["event_axis"] == axis for k in ("first", "second"))
    ]
    metrics = {k: _variation(onsets if k == "onset_pct" else accepted, rows, k) for k in METRICS}
    noise, span, drift = _instability(metrics, axis)
    onset_ids = {p["no"] for p in onsets}
    for pair in accepted:
        pair["variation_flags"] = []
        for key in noise:
            if key not in pair["delta"] or (key == "onset_pct" and pair["no"] not in onset_ids):
                continue
            guard = metrics[key]["guard"]
            value = abs(pair["delta"][key])
            if value > guard["limit"] or (value == guard["limit"] and guard["operator"] == ">="):
                pair["variation_flags"].append(key)
    shifts = _input_shifts(accepted, visits)
    mismatch, veto = _benchmark_checks(visits, rows, accepted, axis)
    candidates = [settings[p["no"]] for p in dominant if p["no"] in settings]

    blockers = []
    if not integrity or any(
        set(r["reasons"]) & {"order", "overlap", "recovered", "source"} for r in rows
    ):
        blockers.append("integrity")
    if not confirmed:
        blockers.append("unconfirmed")
    if len(rows) < TARGET:
        blockers.append("short")
    if qualified < required:
        blockers.append("quality")
    if mismatch:
        blockers.append("profile_mismatch")
    if veto:
        blockers.append("baseline")
    if axis:
        if diagnosis["dominant"] < diagnosis["minimum"]:
            blockers.append("inconsistent")
        if any(r["status"] == "accepted" and r["supported"] and r["axis"] != axis for r in rows):
            blockers.append("opposite")
        if (
            len(candidates) < diagnosis["minimum"]
            or len({(s["key"], s["axis"]) for s in settings.values()}) > 1
        ):
            blockers.append("unresolved")
    elif qualified:
        blockers.append("no_signal")
    if diagnosis["label_matches"] < diagnosis["labels"]:
        blockers.append("driver_conflict")
    if shifts:
        blockers.append("input_shift")
    if noise:
        blockers.append("noise")
    if drift:
        blockers.append("drift")
    return {
        "status": "hold" if blockers else "ready",
        "ready": not blockers,
        "blockers": blockers,
        "confirmed": confirmed,
        "integrity": integrity,
        "count": len(rows),
        "target": TARGET,
        "qualified": qualified,
        "required": required,
        "visits": rows,
        "pairs": pairs,
        "metrics": metrics,
        "diagnosis": diagnosis,
        "noise_keys": noise,
        "input_shifts": shifts,
        "drift_keys": drift,
        "span_keys": span,
        "parameter": candidates[0] if not blockers else None,
    }
