"""Closed-course, two-level factorial experiments on original, timed laps.

The independent unit is a complete block. A start and a restored control
bracket every nonempty subset once. The same controls support every contrast
in a block and never count as additional replicates.
"""

from bisect import bisect_right
from itertools import combinations, pairwise
from statistics import median

from .effects import MIN_TRIALS
from .repeatability import analyze_aa
from .track_measure import _compatible, _monitor
from .track_score import _noise, _number, lap_conditions
from .validation import measured_noise


def schedule(k, blocks=3):
    """Return a closed Gray path per block. Bit i toggles settings[i]."""
    if type(k) is not int or k not in (2, 3) or type(blocks) is not int or blocks < MIN_TRIALS:
        raise ValueError("Use two or three sliders and at least three complete blocks")
    order = []
    for i in range(blocks):
        bits = [1 << ((i + j) % k) for j in range(k)]
        if k == 3 and i % 2:
            # Preserve the rotating first and last single when traversing backwards.
            bits.reverse()
        path = [0]
        for bit in bits:
            path += [x | bit for x in reversed(path)]
        path.append(0)
        # In 2D relabelling already reverses the path. In 3D shift the
        # full dose between early and late positions as well.
        if k == 3 and i % 2:
            path.reverse()
        order.extend(path)
    return order


def _reused(entries):
    """Reject reuse even across different block labels or partial copies."""
    laps, bends = set(), set()
    for e in entries:
        identity = e["row"]["identity"]
        if identity:
            if identity in laps:
                return True
            laps.add(identity)
        for stamp in e["stamps"]:
            if stamp:
                if stamp in bends:
                    return True
                bends.add(stamp)
    return False


def _corner_noise(visits):
    """Use exactly the same accepted A/A pairs for each corner and the lap."""
    aa = analyze_aa(visits, confirmed=True)
    axis = aa["diagnosis"]["axis"] or "front"
    noise = measured_noise(aa, axis)
    if (
        aa["input_shifts"]
        or aa["qualified"] * 2 != len(visits)
        or any(m["limit"] is None for m in noise.values())
    ):
        return None
    other = "rear" if axis == "front" else "front"
    names = {"target_pp": axis + "_pp", "other_pp": other + "_pp"}
    return {names.get(k, k): v["limit"] for k, v in noise.items()}


def _controls(baseline):
    rows = [{**e["row"], "reasons": list(e["row"]["reasons"])} for e in baseline]
    kept = []
    for i in range(0, len(rows) - 1, 2):
        if lap_conditions(rows[i : i + 2]):
            continue
        pair = baseline[i : i + 2]
        if not _compatible(*pair) or (kept and any(not _compatible(kept[0], x) for x in pair)):
            rows[i + 1]["reasons"].append("controls")
            continue
        kept.extend(pair)

    pairs, rejected, center, noise = _noise(rows)
    reasons = []
    if _reused(baseline):
        reasons.append("lap_reuse")
    limits = []
    if center is None:
        reasons.append("lap_aa")
        reasons.extend(code for pair in rejected for code in pair["reasons"])
    else:
        for visits in zip(*(e["visits"] for e in kept), strict=True):
            limits.append(_corner_noise(list(visits)))
        if not limits or not all(limits):
            reasons.append("controls")
    report = {
        "ready": not reasons,
        "pairs": pairs,
        "rejected_pairs": rejected,
        "reasons": sorted(set(reasons)),
        "center_ms": center["time_ms"] if center is not None else None,
        "noise_ms": noise,
        "required_ms": 2 * noise if noise is not None else None,
    }
    return report, kept, center, limits


def prepare(baseline):
    """Preflight a fixed route. Healthy turns need repeatability but no symptom."""
    return _controls(baseline)[0]


def _check_plan(markers, order):
    if not markers or len(markers) > len(order):
        return "counts"
    times = [m["ns"] for m in markers]
    if (
        any(type(x) is not int for x in times)
        or times[0] != 0
        or any(a >= b for a, b in pairwise(times))
    ):
        return "marker"
    if any(
        type(m["arm"]) is not int or m["arm"] != arm
        for m, arm in zip(markers, order[: len(markers)], strict=True)
    ):
        return "lap_order"
    return None


def _stage(entry, i, times):
    # A mark at the first sample *after* the line is already too late.
    lap = entry["lap"]
    edges = [lap["guard_ns"], lap["end_ns"]]
    edges.extend(v[key] for v in entry["visits"] for key in ("start_ns", "end_ns"))
    return all(t is not None and bisect_right(times, t) - 1 == i for t in edges)


def _block(slots, no, order, times, anchor, center, noise):
    start = (no - 1) * len(order)
    reasons = []
    entries = []
    values = []
    for i, slot in enumerate(slots, start):
        ok = len(slot) == 1
        if not ok:
            reasons.append("counts")
        if any(not _stage(e, i, times) for e in slot):
            reasons.append("marker")
            ok = False
        if ok:
            entries.append(slot[0])
        value = slot[0]["row"]["time_ms"] if ok else None
        values.append(value if _number(value) else None)
    reasons = list(dict.fromkeys(reasons))
    if not reasons:
        reasons = lap_conditions([e["row"] for e in entries], center)
    if not reasons:
        # The common route template alone cannot bound pairwise separation.
        if any(not _compatible(anchor, e) for e in entries) or any(
            not _compatible(a, b) for a, b in combinations(entries, 2)
        ):
            reasons.append("controls")
        if round(abs(values[-1] - values[0]), 6) > noise:
            reasons.append("lap_drift")
        if round(abs((values[0] + values[-1]) / 2 - center["time_ms"]), 6) > noise:
            reasons.append("lap_context")
    return {
        "no": no,
        "arms": order,
        "times_ms": values,
        "reasons": reasons,
        "delta_ms": None,
        "best_mask": None,
        "vs_best_ms": None,
        "interaction_ms": None,
    }


def _stats(values):
    return {
        "n": len(values),
        "median": round(median(values), 4),
        "low": round(min(values), 4),
        "high": round(max(values), 4),
    }


def _subsets(mask):
    """All nonempty proper subsets, including tested pairs for a three-way change."""
    return [x for x in range(1, mask) if x & mask == x]


def _contrasts(values, mask):
    # Anchored finite differences. Corner deltas stay in their native units.
    terms = [*_subsets(mask), mask]
    return [
        round(sum(block[x] * (-1) ** (mask.bit_count() - x.bit_count()) for x in terms), 8)
        for block in values
    ]


def _direction(deltas, required, higher=False):
    # These screens use twice the A/A limit for each difference. Combining
    # 2 (or 4) differences widens that limit to 4x (or 8x), without assuming
    # independent errors or reporting a statistical confidence interval.
    favorable = [(-v if higher else v) for v in deltas]
    good = sum(x <= -required for x in favorable)
    bad = sum(x >= required for x in favorable)
    if not bad and 4 * good >= 3 * len(deltas):
        return "synergy"
    if not good and 4 * bad >= 3 * len(deltas):
        return "antagonism"
    return "unclear"


def _metrics(visit):
    c = visit["run"]["corner"]
    return {
        "gate_ms": visit["gate_ms"],
        "exit_kmh": c["exit_kmh"],
        "min_kmh": c["min_kmh"],
        **{key + "_pp": 100 * c["loss_ms"][key] / c["duration_ms"] for key in ("front", "rear", "both")},
    }


def _corners(blocks, limits, interactions):
    for no, rule in enumerate(limits, start=1):
        changes = []
        for start, tests, end in blocks:
            a, r = (_metrics(e["visits"][no - 1]) for e in (start, end))
            measured = {mask: _metrics(e["visits"][no - 1]) for mask, e in tests.items()}
            changes.append(
                {
                    key: {m: row[key] - (a[key] + r[key]) / 2 for m, row in measured.items()}
                    for key in rule
                }
            )
        for inter in interactions:
            mask = inter["mask"]
            metrics = {}
            for key, noise in rule.items():
                deltas = _contrasts([row[key] for row in changes], mask)
                required = round((1 << mask.bit_count()) * noise, 6)
                metrics[key] = {
                    **_stats(deltas),
                    "required": required,
                    "status": _direction(deltas, required, higher=key.endswith("_kmh")),
                }
            inter["corners"].append({"no": no, "metrics": metrics})


def _arm(mask, blocks, controls, required, deltas, groups):
    corners = []
    for j in range(len(controls[0]["visits"])):
        visits = [e["visits"][j] for a, tests, r in blocks for e in (a, tests[mask], r)]
        reference = [e["visits"][j] for e in controls]
        monitor = _monitor(j + 1, reference, visits)
        if not monitor or monitor["reasons"]:
            # Attribute a failed return to the affected block for review.
            for i, g in enumerate(groups):
                one = _monitor(j + 1, reference, visits[3 * i : 3 * i + 3])
                if not one or one["reasons"]:
                    g["reasons"].append("controls")
            return None
        corners.append(monitor)
    wins = losses = 0
    relative = []
    subsets = _subsets(mask)
    for block, g, values in zip(blocks, groups, deltas, strict=True):
        a, tests, r = block
        t = tests[mask]["row"]["time_ms"]
        initial, restored = a["row"]["time_ms"], r["row"]["time_ms"]
        wins += round(min(initial, restored) - t, 6) >= required
        losses += round(t - max(initial, restored), 6) >= required
        if subsets:
            best = min(subsets, key=values.get)
            relative.append(round(values[mask] - values[best], 6))
            if mask == len(tests):
                g.update(best_mask=best, vs_best_ms=relative[-1], delta_ms=values[mask])
    return {
        "mask": mask,
        "n": len(groups),
        "wins": wins,
        "losses": losses,
        "delta_ms": _stats([values[mask] for values in deltas]),
        "vs_best_ms": _stats(relative) if relative else None,
        "better": sum(x <= -required for x in relative),
        "worse": sum(x >= required for x in relative),
        "benefits": [m["no"] for m in corners if m["gain"]],
        "costs": [m["no"] for m in corners if m["risks"]],
        "risks": sorted({code for m in corners for code in m["risks"]}),
        "corners": corners,
    }


def measure(baseline, trial, markers, k, blocks=3):
    """Validate an immutable plan then measure all conditions or none.

    The API verifies slider readings, chronology and file provenance. The
    entries here come from track_measure.extract_laps, never client metrics.
    """
    order = schedule(k, blocks)
    aa, controls, center, limits = _controls(baseline)
    reasons = list(aa["reasons"])
    groups = []
    result = {
        **aa,
        "eligible": False,
        "reasons": reasons,
        "groups": groups,
        "n": 0,
        "wins": 0,
        "losses": 0,
        "better": 0,
        "worse": 0,
        "arms": [],
        "interactions": [],
        "benefits": [],
        "costs": [],
        "risks": [],
        "delta_ms": None,
        "vs_best_ms": None,
    }
    problem = _check_plan(markers, order)
    if problem:
        reasons.append(problem)
    if not aa["ready"] or problem:
        return result
    if _reused([*baseline, *trial]):
        reasons.append("lap_reuse")
    size = (1 << k) + 1
    times = [m["ns"] for m in markers]
    # Anchor to the acquisition log before considering counts. A missed
    # lap can never shift the following lap onto a different intervention.
    slots = [[] for _ in order]
    for entry in trial:
        i = bisect_right(times, entry["lap"]["start_ns"]) - 1
        slots[i].append(entry)
    tests = []
    for start in range(0, len(order), size):
        block = slots[start : start + size]
        sequence = order[start : start + size]
        g = _block(block, len(groups) + 1, sequence, times, controls[0], center, aa["noise_ms"])
        groups.append(g)
        reasons.extend(code for code in g["reasons"] if code not in reasons)
        if not g["reasons"]:
            entries = [s[0] for s in block]
            tests.append(
                (entries[0], dict(zip(sequence[1:-1], entries[1:-1], strict=True)), entries[-1])
            )
    if reasons:
        return result
    deltas = [
        {
            mask: round(e["row"]["time_ms"] - (a["row"]["time_ms"] + r["row"]["time_ms"]) / 2, 6)
            for mask, e in cases.items()
        }
        for a, cases, r in tests
    ]
    arms = []
    interactions = []
    for mask in range(1, 1 << k):
        arm = _arm(mask, tests, controls, aa["required_ms"], deltas, groups)
        if arm is None:
            reasons.append("controls")
            return result
        arms.append(arm)
        if mask.bit_count() > 1:
            values = _contrasts(deltas, mask)
            required = round((1 << mask.bit_count()) * aa["noise_ms"], 6)
            interactions.append(
                {
                    "mask": mask,
                    "delta_ms": _stats(values),
                    "required_ms": required,
                    "status": _direction(values, required),
                    "corners": [],
                }
            )
            if mask == (1 << k) - 1:
                for g, delta in zip(groups, values, strict=True):
                    g["interaction_ms"] = delta
    _corners(tests, limits, interactions)
    result.update({k: v for k, v in arms[-1].items() if k not in ("corners", "mask")})
    result.update(eligible=True, arms=arms, interactions=interactions)
    return result
