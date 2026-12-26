"""Replay complete passes on one route, keeping every measured corner as a guard."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from hashlib import sha256
from itertools import combinations, pairwise
from math import dist
from statistics import median

from .aa_targets import template_key
from .effects import ARMS, fingerprint, risks_for
from .laps import BINS, lap_match
from .matching import CAR_FIELDS, geometry_match
from .measurement import MAX_GAP_MS, motion_grid, response_delta
from .repeatability import TARGET, _pair, _visit, analyze_aa
from .track_score import lap_conditions
from .validation import _additional_risks, _values, measured_noise
from .visits import _canonical, _crossings, _gates


def _gate_time(samples, target):
    """Require a unique ordered crossing of the same five planes in the guard window."""
    gates = list(_gates(target["profile"]["points"]))
    hits = []
    for (_, a), (_, b) in pairwise(samples):
        x = a.position_x, a.position_y, a.position_z
        y = b.position_x, b.position_y, b.position_z
        dt = b.timestamp_ms - a.timestamp_ms
        for i, t in _crossings(gates, x, y, dist(x, y)):
            if i != len(hits) or not 0 < dt <= MAX_GAP_MS:
                return None
            hits.append(a.timestamp_ms + dt * t)
    return round(hits[-1] - hits[0], 2) if len(hits) == 5 else None


def passage(replay, index, labels, target=None):
    """A bounded decode per detected bend, not a rescan of the file per template."""
    seg, c = replay.bends[index]
    reasons = []
    signals = {}
    run, gap, samples = _canonical(replay, index, reasons, signals)
    key = f"{seg}.{seg}.{c['start_ms']}-{seg}.{c['end_ms']}"
    if run and template_key(run["run_id"], run["car"], c) is None:
        reasons.append("profile")
    if target is None:
        target = c
    match = geometry_match(target, c)
    reasons.extend(match["reasons"])
    gate = _gate_time(samples, target) if run and not reasons else None
    if gate is None:
        reasons.append("partial")
    return {
        "run": run,
        "reasons": reasons,
        "index": index,
        "segment": seg,
        "fragments": [index],
        "start_ns": samples[0][0] if samples else None,
        "end_ns": samples[-1][0] if samples else None,
        "grid": motion_grid([f for _, f in samples], run["corner"]) if run and not reasons else None,
        "gate_ms": gate,
        "max_gap_ms": gap,
        "max_m": match["max_m"],
        "label": labels.get(key),
        "offset_ms": c["start_ms"] - replay.segments[seg].start_ms,
    }


def _same_inputs(x, y):
    """Also check controls away from the selected turns, including straights."""
    left, right = x["controls"], y["controls"]
    if len(left) != BINS or len(right) != BINS:
        return False
    for k in range(3):
        diffs = [round(a[k] - b[k], 1) for a, b in zip(left, right, strict=True)]
        if any(abs(d) >= 30 for d in diffs) or any(
            min(abs(a), abs(b)) >= 15 and a * b > 0 for a, b in pairwise(diffs)
        ):
            return False
    return True


def extract_laps(replay, laps, labels, template, refs):
    """Preserve invalid laps as slots. No replacing them with a faster neighbor."""
    result = []
    for lap in laps:
        issues = lap_match(template, lap)
        if any(replay.segments[lap["segment"]].car[k] != refs[0]["car"][k] for k in CAR_FIELDS):
            issues.append("invalid")
        if len(lap["indices"]) != len(refs):
            issues.append("lap_route")
        visits = []
        if not issues:
            for index, ref in zip(lap["indices"], refs, strict=True):
                visit = passage(replay, index, labels, ref["corner"])
                visits.append(visit)
                if _visit(visit, 1)["reasons"]:
                    issues.append("controls")
        stamps = [fingerprint(v["run"]["corner"]) if v["run"] else "" for v in visits]
        row = {
            k: lap[k] for k in ("time_ms", "start_kmh", "start_temp_c", "number", "segment", "offset_ms")
        }
        # All bends enter the identity, regardless of which one was the P2 target.
        row.update(
            identity=sha256("".join(stamps).encode()).hexdigest() if stamps else None,
            reasons=sorted(set(issues)),
        )
        result.append({"lap": lap, "row": row, "visits": visits, "stamps": stamps})
    return result


def _compatible(a, b):
    if "lap" in a and (lap_match(a["lap"], b["lap"]) or not _same_inputs(a["lap"], b["lap"])):
        return False
    for x, y in zip(a["visits"], b["visits"], strict=True):
        if geometry_match(x["run"]["corner"], y["run"]["corner"])["reasons"]:
            return False
        pair, _ = _pair([_visit(x, 1), _visit(y, 2)], [x, y])
        if pair["reasons"]:
            return False
    return True


def _stats(values):
    return {
        "n": len(values),
        "median": round(median(values), 2),
        "low": min(values),
        "high": max(values),
    }


def _monitor(no, control, test):
    """Look for both axles and speed costs even on a previously healthy corner."""
    aa = analyze_aa(control, confirmed=True)
    axis = aa["diagnosis"]["axis"] or "front"
    noise = measured_noise(aa, axis)
    if (
        aa["input_shifts"]
        or aa["qualified"] < aa["required"]
        or any(n["limit"] is None for n in noise.values())
    ):
        return None
    other = "rear" if axis == "front" else "front"
    names = {"target_pp": axis + "_pp", "other_pp": other + "_pp"}
    outcomes = {names.get(k, k): [] for k in noise}
    risks = set()
    gains = Counter()
    reasons = set()
    for i in range(0, len(test), 3):
        visits = test[i : i + 3]
        corners = [v["run"]["corner"] for v in visits]
        onset = (corners[0].get("event") or {}).get("distance_pct")
        q, beta = response_delta([v["grid"] for v in visits], onset)
        risks.update(risks_for(corners, axis, q, beta))
        rows = [_visit(v, j + 1) for j, v in enumerate(visits)]
        values = _values(rows, corners, axis)
        risks.update(_additional_risks(values, rows, noise))
        for key, rule in noise.items():
            name = names.get(key, key)
            a, b, r = values[key]
            limit = rule["limit"]
            # A/B/A must restore the other turns too. A gain on a different
            # line or a shifted control population cannot support a lap claim.
            if (
                round(abs((a + r) / 2 - rule["center"]), 6) > limit
                or round(abs(a - r), 6) > limit
                or name.endswith("_pp")
                and abs(a - r) >= 5
                or name == "exit_kmh"
                and abs(a - r) > 2
                or name == "min_kmh"
                and abs(a - r) > 3
            ):
                reasons.add("controls")
            outcomes[name].append(round(b - (a + r) / 2, 2))
            if name.endswith("_pp") or name == "gate_ms":
                floor = 60 if name == "gate_ms" else 5
                if min(a, r) - b >= max(floor, 2 * limit):
                    gains[name] += 1
    n = len(test) // 3
    return {
        "no": no,
        "axis": axis,
        "n": n,
        "risks": sorted(risks),
        "reasons": sorted(reasons),
        "gain": not reasons and not risks and any(v * 4 >= 3 * n for v in gains.values()),
        "metrics": {k: _stats(v) for k, v in outcomes.items()},
    }


def measure_batch(batch, refs, primary, data, baseline, trial, markers):
    """Attach lap times only to the *same* primary passes that entered P3."""
    issues = batch["reasons"]
    if len(trial) != len(markers) or len(trial) != len(data["stamps"]):
        issues.append("counts")
        return
    times = [m["ns"] for m in markers]
    for i, entry in enumerate(trial):
        lap = entry["lap"]
        edges = [lap["guard_ns"], lap["end_ns"]]
        edges.extend(v[k] for v in entry["visits"] for k in ("start_ns", "end_ns") if v[k] is not None)
        if any(bisect_right(times, t) - 1 != i for t in edges):
            issues.append("marker")
            return
        entry["row"]["arm"] = markers[i]["arm"]
        if markers[i]["arm"] != ARMS[i % 3]:
            issues.append("invalid")
            return
    batch["aa"] = [e["row"] for e in baseline]
    batch["laps"] = [e["row"] for e in trial]
    for i, entry in enumerate(trial):
        if not entry["row"]["reasons"] and entry["stamps"][primary] != data["stamps"][i]:
            issues.append("invalid")
            return
    originals = set(data["baseline_stamps"])
    for entry in baseline:
        row = entry["row"]
        if not row["reasons"] and entry["stamps"][primary] not in originals:
            row["reasons"].append("invalid")
    if any(e["row"]["reasons"] for e in trial):
        return
    controls = []
    for i in range(0, len(baseline) - 1, 2):
        x, y = baseline[i : i + 2]
        if lap_conditions([x["row"], y["row"]]):
            continue
        if not _compatible(x, y) or (controls and not all(_compatible(controls[0], z) for z in (x, y))):
            y["row"]["reasons"].append("controls")
            continue
        controls.extend([x, y])
    if len(controls) < 10:
        return
    _compare(batch, refs, controls, trial)


def _compare(batch, refs, controls, trial):
    issues = batch["reasons"]
    for i in range(0, len(trial), 3):
        group = trial[i : i + 3]
        if any(not _compatible(a, b) for a, b in combinations(group, 2)) or any(
            not _compatible(controls[0], a) for a in group
        ):
            issues.append("controls")
            return
    for j in range(len(refs)):
        monitor = _monitor(j + 1, [e["visits"][j] for e in controls], [e["visits"][j] for e in trial])
        if monitor is None:
            issues.append("controls")
        else:
            issues.extend(monitor["reasons"])
            batch["monitors"].append(monitor)
    issues[:] = sorted(set(issues))


def _sections(replay, refs, primary, stamps, labels, markers=()):
    """Find each enrolled primary once, then take its exact neighbors in the same segment.

    Require every original position. A missing, rejected or ambiguous passage must
    never shift the rest of a section onto a different stage or A/A pair.
    """
    times = [m["ns"] for m in markers]
    result = []
    next_index = 0
    for index, (seg, c) in enumerate(replay.bends):
        if geometry_match(refs[primary]["corner"], c)["reasons"]:
            continue
        car = replay.segments[seg].car
        if any(car[k] != refs[0]["car"][k] for k in CAR_FIELDS):
            continue
        first = index - primary
        end = first + len(refs)
        if (
            first < next_index
            or end > len(replay.bends)
            or replay.bends[first][0] != seg
            or replay.bends[end - 1][0] != seg
        ):
            return []
        visits = [passage(replay, first + j, labels, ref["corner"]) for j, ref in enumerate(refs)]
        if any(_visit(v, 1)["reasons"] for v in visits):
            return []
        i = len(result)
        if i >= len(stamps) or fingerprint(visits[primary]["run"]["corner"]) != stamps[i]:
            return []
        if times and any(
            bisect_right(times, v[k]) - 1 != i for v in visits for k in ("start_ns", "end_ns")
        ):
            return []
        result.append({"visits": visits})
        next_index = end
    return result if len(result) == len(stamps) else []


def measure_section(batch, refs, primary, data, base, trial, markers, notes):
    """Only local observations. Never infer a lap time or claim coverage beyond this range."""
    control = _sections(base, refs, primary, data["baseline_stamps"], notes(base.id))
    if len(control) < TARGET:
        batch["reasons"].append("controls")
        return
    rows = _sections(trial, refs, primary, data["stamps"], notes(trial.id), markers)
    if not rows or len(rows) != len(markers):
        batch["reasons"].append("controls")
        return
    # Keep stable chronological pairing. Do not drop invalid controls and re-pair.
    control = control[: len(control) // 2 * 2]
    if any(not _compatible(a, b) for a, b in zip(control[::2], control[1::2], strict=True)):
        batch["reasons"].append("controls")
        return
    if any(not _compatible(control[0], e) for e in control[2:]):
        batch["reasons"].append("controls")
        return
    _compare(batch, refs, control, rows)
