"""One pre-registered, bracketed lap comparison, never a factorial batch.

0 is the original setup, 1 the current incumbent and 2 the challenger.
The caller checks the recording receipt, clock chronology and slider readings.
Only full laps extracted from the original packets enter this measurement.
"""

from bisect import bisect_right
from itertools import pairwise

from .effects import risks_for
from .factorial import _block, _check_plan, _controls, _metrics, _reused
from .measurement import response_delta
from .repeatability import _visit
from .track_measure import _monitor
from .validation import _additional_risks, _values

_ORDERS = ((0, 2, 0), (0, 1, 2, 0), (0, 2, 1, 0))


def _relative(incumbent, challenger, axis, limits):
    """Direct costs of replacing the incumbent, even if both improve on A."""
    # The P4 pointwise vetoes use min/max or the mean of two references.
    # Setting both endpoints to the incumbent gives the direct contrast.
    # This is only a risk screen: no extra lap, return check or vote.
    visits = (incumbent, challenger, incumbent)
    corners = [v["run"]["corner"] for v in visits]
    onset = (corners[0].get("event") or {}).get("distance_pct")
    q, beta = response_delta([v["grid"] for v in visits], onset)
    flags = set(risks_for(corners, axis, q, beta))
    rows = [_visit(v, j + 1) for j, v in enumerate(visits)]
    values = _values(rows, corners, axis)
    other = "rear" if axis == "front" else "front"
    names = {"target_pp": axis + "_pp", "other_pp": other + "_pp"}
    noise = {k: {"limit": limits[names.get(k, k)]} for k in values}
    flags.update(_additional_risks(values, rows, noise))
    return sorted(flags)


def _corners(controls, limits, a, challenger, incumbent, restored):
    """Require A to return on each bend for both arms, including untroubled bends."""
    candidate_rows, incumbent_rows = [], []
    for i, rule in enumerate(limits):
        reference = [e["visits"][i] for e in controls]
        first, last = a["visits"][i], restored["visits"][i]
        test = challenger["visits"][i]
        monitor = _monitor(i + 1, reference, [first, test, last])
        if not monitor or monitor["reasons"]:
            return None
        monitor["relative_risks"] = []
        monitor["relative_metrics"] = {}
        if incumbent:
            prior = incumbent["visits"][i]
            current = _monitor(i + 1, reference, [first, prior, last])
            if not current or current["reasons"]:
                return None
            incumbent_rows.append(current)
            monitor["relative_risks"] = _relative(prior, test, monitor["axis"], rule)
            x, y = _metrics(prior), _metrics(test)
            monitor["relative_metrics"] = {k: round(y[k] - x[k], 4) for k in rule}
        candidate_rows.append(monitor)
    return candidate_rows, incumbent_rows


def measure(baseline, trial, markers, order):
    """Measure one A/challenger/A or A/incumbent/challenger/A (in either order)."""
    aa, controls, center, limits = _controls(baseline)
    reasons = list(aa["reasons"])
    result = {
        **aa,
        "eligible": False,
        "reasons": reasons,
        "times_ms": [None] * len(order),
        "delta_ms": None,
        "incumbent_ms": None,
        "margin_ms": None,
        "benefits": [],
        "costs": [],
        "risks": [],
        "corners": [],
        "incumbent_costs": [],
        "incumbent_risks": [],
        "incumbent_corners": [],
        "relative_costs": [],
        "relative_risks": [],
    }
    if tuple(order) not in _ORDERS or any(type(arm) is not int for arm in order):
        reasons.append("lap_order")
        return result
    problem = _check_plan(markers, order)
    if problem:
        reasons.append(problem)
    if problem or not aa["ready"]:
        return result
    if _reused([*baseline, *trial]):
        reasons.append("lap_reuse")
    times = [m["ns"] for m in markers]
    slots = [[] for _ in order]
    starts = [entry["lap"]["start_ns"] for entry in trial]
    if any(type(t) is not int or t < 0 for t in starts):
        reasons.append("marker")
        return result
    if any(a >= b for a, b in pairwise(starts)):
        reasons.append("lap_order")
    for t, entry in zip(starts, trial, strict=True):
        if len(entry["visits"]) != len(limits) and not entry["row"]["reasons"]:
            reasons.append("lap_route")
            return result
        slots[bisect_right(times, t) - 1].append(entry)
    block = _block(slots, 1, order, times, controls[0], center, aa["noise_ms"])
    result["times_ms"] = block["times_ms"]
    reasons.extend(code for code in block["reasons"] if code not in reasons)
    if reasons:
        return result

    # One complete lap per marker and strictly chronological starts.
    challenger = trial[order.index(2)]
    prior = trial[order.index(1)] if 1 in order else None
    rows = _corners(controls, limits, trial[0], challenger, prior, trial[-1])
    if rows is None:
        reasons.append("controls")
        return result
    candidate, incumbent = rows
    original = (block["times_ms"][0] + block["times_ms"][-1]) / 2
    target = challenger["row"]["time_ms"]
    current = prior["row"]["time_ms"] if prior else original
    relative_costs = [m["no"] for m in candidate if m["relative_risks"]]
    relative_risks = {r for m in candidate for r in m["relative_risks"]}
    costs = {m["no"] for m in candidate if m["risks"]} | set(relative_costs)
    risks = {r for m in candidate for r in m["risks"]} | relative_risks
    result.update(
        eligible=True,
        delta_ms=round(target - original, 6),
        incumbent_ms=round(current - original, 6),
        margin_ms=round(target - current, 6),
        benefits=[m["no"] for m in candidate if m["gain"] and m["no"] not in costs],
        costs=sorted(costs),
        risks=sorted(risks),
        corners=candidate,
        incumbent_costs=[m["no"] for m in incumbent if m["risks"]],
        incumbent_risks=sorted({r for m in incumbent for r in m["risks"]}),
        incumbent_corners=incumbent,
        relative_costs=relative_costs,
        relative_risks=sorted(relative_risks),
    )
    return result
