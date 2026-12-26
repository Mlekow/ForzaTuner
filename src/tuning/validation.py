"""A/A-calibrated, chronological A/B/A contrasts for one local experiment.

The independent unit is a non-overlapping triple. All arm identities come from
the acquisition log. Never pick B by its outcome or omit a poor result.
"""

from __future__ import annotations

from collections import Counter
from math import ceil, isfinite
from statistics import median

from .corners import compare_experiment, compare_runs
from .effects import ARMS, METRICS, MIN_TRIALS, engaged, observe, risks_for
from .parameters import validate_change
from .priorities import repeated_pattern
from .repeatability import APPROACH, TARGET, _ledger, _pair

# Screening tolerances, not estimates of statistical significance. Finite
# cadence and rounding can leave a spurious zero on identical repeated laps.
FLOORS = {
    "target_pp": 2.0,
    "other_pp": 2.0,
    "both_pp": 2.0,
    "exit_kmh": 0.5,
    "min_kmh": 0.5,
    "gate_ms": 30.0,
}
PAIRS = {"ab": (0, 1), "aa": (0, 2), "ba": (1, 2)}
OUTCOMES = (*METRICS, "gate_ms")


def measured_noise(baseline, axis):
    """Use every comparable A/A pair, including non-repeating symptoms."""
    result = {}
    metrics = baseline.get("metrics", {})
    other = "rear" if axis == "front" else "front"
    aliases = {"target_pp": f"{axis}_pp", "other_pp": f"{other}_pp"}
    for key, floor in FLOORS.items():
        raw = metrics.get(aliases.get(key, key), {})
        values = {name: raw.get(name) for name in ("median_abs", "max_abs", "span", "mad")}
        n, center = raw.get("n", 0), raw.get("center")
        limit = None
        if (
            n >= 5
            and center is not None
            and isfinite(center)
            and all(v is not None and isfinite(v) and v >= 0 for v in values.values())
        ):
            limit = round(
                max(floor, values["max_abs"], values["span"], values["median_abs"] + 2 * values["mad"]),
                3,
            )
        result[key] = {"n": n, "center": center, **values, "floor": floor, "limit": limit}
    return result


def improvement_threshold(noise):
    envelope = noise["target_pp"]["limit"]
    return max(5, round(2 * envelope, 3)) if envelope is not None else None


def _against_reference(anchor, run):
    """Check cross-file controls too: three similarly mis-driven passes can agree."""
    x, y = anchor["corner"], run["corner"]
    pair = compare_runs(anchor, run, "setup")
    if not pair["comparable"] or not pair["attribution"]["matched"]:
        return False
    checks = pair["attribution"]["checks"]
    return (
        abs(checks["entry_temp_c"]["delta"]) < 5
        and all(abs(checks[k]["delta"]) <= 10 for k in APPROACH)
        and repeated_pattern(x, y, pair["delta"])
    )


def _context(baseline, row, run):
    anchor, d = baseline["anchor"], baseline["diagnosis"]
    if not row["supported"] or any(row[key] != d[key] for key in ("axis", "gear", "phase", "cause")):
        row["reasons"].append("diagnosis")
    elif not _against_reference(anchor, run):
        row["reasons"].append("context")
    ref = run["corner"].get("benchmark") or {}
    if ref.get("ranges") or ref.get("status") == "pending":
        expected = "push" if d["axis"] == "front" else "rotation"
        if ref.get("status") != expected:
            row["baseline_veto"] = True
            row["reasons"].append("baseline")
    if row["label_match"] is False:
        row["reasons"].append("driver_conflict")


def _values(rows, corners, axis):
    other = "rear" if axis == "front" else "front"
    values = {k: [row[k] for row in rows] for k in ("gate_ms", "exit_kmh", "min_kmh")}
    # Preserve exact durations through the decision. Subtracting the displayed
    # (rounded) shares could promote a marginal improvement to a win.
    for key, name in (("target_pp", axis), ("other_pp", other), ("both_pp", "both")):
        values[key] = [100 * c["loss_ms"][name] / c["duration_ms"] for c in corners]
    return values


def _additional_risks(values, rows, noise):
    # The legacy hard stops still apply. A smaller repeated cost matters if
    # it exceeds the local A/A envelope against BOTH original baselines.
    for key, code in (
        ("target_pp", "worse"),
        ("other_pp", "other"),
        ("both_pp", "both"),
        ("exit_kmh", "exit"),
        ("min_kmh", "min_speed"),
        ("gate_ms", "slower"),
    ):
        a, b, r = values[key]
        if any(x is None for x in (a, b, r)):
            continue
        loss = min(a, r) - b if key.endswith("_kmh") else b - max(a, r)
        if round(loss, 4) > noise[key]["limit"]:
            yield code
    original, test, restored = (row["label"] for row in rows)
    if rows[1]["label_match"] is False or (
        all(
            note and note.get("kind") != "uncertain" and "severity" in note
            for note in (original, test, restored)
        )
        and test["severity"] > max(original["severity"], restored["severity"])
    ):
        yield "driver"


def _measure(group, rows, visits, noise, axis, setting):
    """Preserve a valid null or adverse contrast in the denominator."""
    runs = {k: v["run"] for k, v in zip(ARMS, visits, strict=True)}
    a, b, r = runs.values()
    corners = [run["corner"] for run in runs.values()]
    values = _values(rows, corners, axis)
    extra = list(_additional_risks(values, rows, noise))
    if group["reasons"]:
        # Review-only signals on an unmatched B never enter the effect estimate.
        group["warnings"] = list(dict.fromkeys([*risks_for(corners, axis, None, None), *extra]))
        return
    if not engaged(setting["parameter"], corners):
        group["reasons"].append("unengaged")
    for k, (first, _, last) in values.items():
        # Both controls can drift together between files. In that case B
        # returning to a normal A/A result can look like an improvement.
        center_delta = round((first + last) / 2 - noise[k]["center"], 6)
        if abs(center_delta) > noise[k]["limit"]:
            group["context_keys"].append(k)
        drift = round(abs(last - first), 6)
        if drift > noise[k]["limit"] or (
            (k.endswith("_pp") and drift >= 5)
            or (k == "exit_kmh" and drift > 2)
            or (k == "min_kmh" and drift > 3)
        ):
            group["drift_keys"].append(k)
    if group["context_keys"]:
        group["reasons"].append("context")
    if group["drift_keys"]:
        group["reasons"].append("drift")
    result = compare_experiment(a, b, "setup", r)
    evidence = observe(runs, result, [v.get("grid") for v in visits])
    if evidence["code"] != "preview":
        group["reasons"].append("baseline")
    group["drift_pp"] = evidence["drift_pp"]
    metrics = evidence["metrics"]
    if not metrics or metrics["q_pct"] is None or metrics["beta_deg"] is None:
        group["reasons"].append("motion")
    risks = list(dict.fromkeys([*evidence["risks"], *extra]))
    if group["reasons"]:
        group["warnings"] = risks
        return
    t1, t2, t3 = values["gate_ms"]
    metrics["gate_ms"] = round(t2 - (t1 + t3) / 2, 2)
    first, test, last = values["target_pp"]
    threshold = max(group["required_pp"], evidence["drift_pp"])
    contrasts = round(test - first, 9), round(test - last, 9)
    group.update(
        metrics=metrics,
        risks=risks,
        required_pp=threshold,
        vs_a_pp=round(contrasts[0], 2),
        vs_restored_pp=round(contrasts[1], 2),
        # Keep the weaker of the two gains unrounded for future A/A thresholds.
        min_gain_pp=-max(contrasts),
        win=evidence["win"] and not risks and max(contrasts) <= -threshold,
    )


def _group(rows, visits, baseline, setting, noise, threshold, blocked):
    full = len(rows) == len(ARMS)
    reasons = []
    group = {
        "no": rows[0]["group"],
        "first": rows[0]["no"],
        "status": "pending" if not full else "rejected",
        "reasons": reasons,
        "pairs": {},
        "risks": [],
        "warnings": [],
        "metrics": None,
        "win": False,
        "drift_pp": None,
        "drift_keys": [],
        "context_keys": [],
        "vs_a_pp": None,
        "vs_restored_pp": None,
        "required_pp": threshold,
    }
    for i, (row, visit) in enumerate(zip(rows, visits, strict=True)):
        if not row["reasons"] and not blocked and i != 1:
            _context(baseline, row, visit["run"])
        reasons.extend(row["reasons"])
    if not full:
        reasons.append("incomplete")
    for code, (i, j) in PAIRS.items():
        if j >= len(rows):
            continue
        # P1 writes pair state to its arguments. A pass belongs to two checks
        # here and gets its final status only after the whole triple is reviewed.
        check, _ = _pair([dict(rows[i]), dict(rows[j])], [visits[i], visits[j]])
        group["pairs"][code] = check
        reasons.extend(check["reasons"])
        if code == "aa" and check["status"] == "accepted":
            if not check["repeated"]:
                reasons.append("diagnosis")
            if check["attribution"] == "personal_hold":
                reasons.append("baseline")
    if blocked:
        reasons.extend(blocked)
    elif full and all(v.get("run") and v["run"]["corner"].get("dynamics") for v in visits):
        _measure(group, rows, visits, noise, baseline["diagnosis"]["axis"], setting)
    if not reasons:
        group["status"] = "accepted"
    group["reasons"] = list(dict.fromkeys(reasons))
    for row in rows:
        row["status"] = (
            "rejected" if row["reasons"] else "withheld" if full and reasons else group["status"]
        )
    return group


def _summary(groups, key):
    values = [g["metrics"][key] for g in groups]
    return {
        "n": len(values),
        "median": round(median(values), 3) if values else None,
        "low": min(values, default=None),
        "high": max(values, default=None),
    }


def analyze_aba(baseline, visits, *, setting, confirmed=False, integrity=True, issues=()):
    """Evaluate the recorded plan without searching for better triples."""
    axis = (baseline.get("diagnosis") or {}).get("axis")
    noise = measured_noise(baseline, axis)
    minimum = improvement_threshold(noise)
    blockers = list(issues)
    if not confirmed:
        blockers.append("unconfirmed")
    if not integrity:
        blockers.append("integrity")
    anchor = baseline.get("anchor")
    if (
        not baseline.get("ready")
        or not baseline.get("integrity")
        or not baseline.get("confirmed")
        or baseline.get("count", 0) < TARGET
        or baseline.get("qualified", 0) < 5
        or not anchor
        or anchor.get("demo")
        or axis not in ("front", "rear")
        or any(stat["limit"] is None for stat in noise.values())
    ):
        blockers.append("baseline")
    elif setting:
        validate_change(
            *(setting[k] for k in ("parameter", "before", "after", "restored")),
            anchor["car"]["drivetrain"],
        )
    else:
        blockers.append("setting")

    rows = _ledger(visits)
    ids = Counter(v.get("visit_id") for v in visits if v.get("visit_id"))
    for i, (row, v) in enumerate(zip(rows, visits, strict=True)):
        no = 1 + i // 3
        row.update(group=no, pair=no, arm=v.get("phase"), visit_id=v.get("visit_id"))
        if row["arm"] != ARMS[i % 3]:
            row["reasons"].append("phase")
            blockers.append("phase")
        if row["visit_id"] and ids[row["visit_id"]] > 1:
            row["reasons"].append("overlap")
        if set(row["reasons"]) & {"order", "overlap", "recovered", "source"}:
            blockers.append("integrity")
        if (
            row["gate_ms"] is None or not v.get("run") or not v["run"]["corner"].get("dynamics")
        ) and not row["reasons"]:
            row["reasons"].append("missing")
    blockers = list(dict.fromkeys(blockers))
    blocked = bool(blockers)
    groups = [
        _group(rows[i : i + 3], visits[i : i + 3], baseline, setting, noise, minimum, blockers)
        for i in range(0, len(rows), 3)
    ]
    accepted = [g for g in groups if g["status"] == "accepted"]
    qualified = len(accepted)
    wins = sum(g["win"] for g in accepted)
    required_wins = ceil(max(qualified, MIN_TRIALS) * 0.75)
    risks = list(dict.fromkeys(code for g in accepted for code in g["risks"]))
    if qualified < MIN_TRIALS:
        blockers.append("insufficient")
    if any(g["status"] == "pending" for g in groups):
        blockers.append("incomplete")
    if any(g["status"] == "rejected" for g in groups):
        blockers.append("rejected")
    if risks:
        blockers.append("risk")
    if qualified >= MIN_TRIALS and wins < required_wins:
        blockers.append("no_effect")
    decision = "hold"
    if not blocked and (risks or "no_effect" in blockers):
        decision = "restore_a"
    if not blockers:
        decision = "keep_b"
    return {
        "decision": decision,
        "blockers": list(dict.fromkeys(blockers)),
        "confirmed": confirmed,
        "integrity": integrity,
        "axis": axis,
        "setting": setting,
        "count": len(rows),
        "visits": rows,
        "groups": groups,
        "qualified": qualified,
        "required": MIN_TRIALS,
        "wins": wins,
        "required_wins": required_wins,
        "risks": risks,
        "metrics": {k: _summary(accepted, k) for k in OUTCOMES},
        "noise": noise,
        "minimum_pp": minimum,
    }
