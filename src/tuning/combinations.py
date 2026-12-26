"""Rank exact interventions on one matched circuit, using measured factorial contrasts.

A proposal from independent single-slider reports has no joint time estimate.
A factorial arm can warn against a subset, but only a dedicated independent
batch for the entire setting can train or evaluate its lap forecast.
"""

from collections import Counter, defaultdict
from copy import deepcopy
from itertools import combinations
from statistics import median

from .effects import MIN_TRIALS
from .factorial import _contrasts, _direction
from .recommendations import _dose
from .track_score import _setting

MAX_SINGLES = 12
MAX_PROBES = 12


def _key(settings):
    return tuple(sorted(_dose(s) for s in settings))


def _part(order, mask):
    return tuple(sorted(key for i, key in enumerate(order) if mask & (1 << i)))


def freeze(report, settings):
    """Keep a snapshot before the first lap. Reversing the UI order changes no dose."""
    if not report or report.get("demo"):
        return None
    for plan in report["plans"]:
        if plan["action"] == "confirm" and _key(plan["settings"]) == _key(settings):
            return deepcopy(plan["forecast"])
    return None


def check(forecast, result):
    """Audit the pre-recording forecast once against the whole subsequent batch."""
    if not forecast or not result.get("eligible") or not result.get("delta_ms"):
        return None
    prior = forecast["delta_ms"]
    actual = result["delta_ms"]["median"]
    return {
        "predicted_ms": prior["median"],
        "actual_ms": actual,
        "error_ms": round(actual - prior["median"], 3),
        "in_range": prior["low"] <= actual <= prior["high"],
    }


def _calibration(rows):
    checks = [c for row in rows if (c := check(row.get("forecast"), row["result"]))]
    n = len(checks)
    errors = [c["error_ms"] for c in checks]
    return {
        "n": n,
        "mae_ms": round(sum(map(abs, errors)) / n, 3) if n else None,
        "bias_ms": round(sum(errors) / n, 3) if n else None,
        "in_range": sum(c["in_range"] for c in checks),
        "last": checks[0] if n else None,
    }


def _combine(stats):
    """Each independent recording gets equal weight. Range spans all included blocks."""
    if not stats:
        return None
    return {
        "n": sum(s["n"] for s in stats),
        "median": round(median(s["median"] for s in stats), 3),
        "low": min(s["low"] for s in stats),
        "high": max(s["high"] for s in stats),
    }


def _agreement(items):
    statuses = {s["status"] for s in items}
    if len(statuses) == 1:
        return statuses.pop()
    return "mixed" if "antagonism" in statuses else "unclear"


def _threshold(items, field):
    # Different A/A envelopes across recordings cannot be shown as one cutoff.
    values = {s[field] for s in items}
    return values.pop() if len(values) == 1 else None


def _interaction(items):
    by_corner = defaultdict(lambda: defaultdict(list))
    for item in items:
        for corner in item["corners"]:
            for name, metric in corner["metrics"].items():
                by_corner[corner["no"]][name].append(metric)
    corners = []
    for no, values in sorted(by_corner.items()):
        metrics = {
            name: {
                **_combine(stats),
                "status": _agreement(stats),
                "required": _threshold(stats, "required"),
            }
            for name, stats in values.items()
        }
        corners.append({"no": no, "metrics": metrics})
    return {
        "status": _agreement(items),
        "required_ms": _threshold(items, "required_ms"),
        "delta_ms": _combine([s["delta_ms"] for s in items]),
        "corners": corners,
    }


def _single(plan, noise_ms):
    lap = plan["lap"]
    status = lap["status"]
    if status == "faster" and noise_ms:
        for batch in lap["batches"]:
            if not batch["n"] or batch["required_ms"] >= 2 * noise_ms:
                continue
            wins = sum(
                round(min(g["a_ms"], g["restored_ms"]) - g["b_ms"], 6) >= 2 * noise_ms
                for g in batch["groups"]
            )
            if 4 * wins < 3 * batch["n"]:
                status = "unclear"
                break
    return {
        "setting": _setting(plan["setting"]),
        "benefits": sorted(plan["benefits"]),
        "costs": sorted(plan["costs"]),
        "unknown": sorted(plan["unknown"]),
        "risks": sorted({risk for c in plan["corners"] for risk in c["risks"]}),
        "delta_ms": lap["time_ms"],
        "status": status,
        "action": plan["action"],
        "blocked": bool(
            plan["costs"]
            or plan["action"] == "restore"
            or lap["losses"]
            or {"ambiguous", "unstable", "lap_mixed", "lap_invalid"} & set(plan["blockers"])
        ),
    }


def _shortlist(singles):
    """Give distinct parameters a slot before allocating one more dose per slider."""
    candidates = [
        d
        for d, s in singles.items()
        if not s["blocked"] and s["action"] in ("confirm", "lap", "corner") and s["benefits"]
    ]
    candidates.sort(key=lambda d: _single_priority(singles[d]))
    counts = Counter()
    order = []
    for d in candidates:
        if counts[d[0]] < 2:
            order.append((counts[d[0]], d))
            counts[d[0]] += 1
    order.sort(key=lambda p: p[0])
    return [d for _, d in order[:MAX_SINGLES]]


def _single_priority(s):
    timed = s["status"] == "faster"
    return (
        not timed,
        len(s["unknown"]),
        -len(s["benefits"]),
        s["delta_ms"]["median"] if timed else 0,
        _dose(s["setting"]),
    )


def _recheck(result, noise_ms):
    """Louder current A/A can demote a past win, never erase a warning or promote a miss."""
    if not noise_ms or 2 * noise_ms <= result["required_ms"]:
        return result
    wins = better = 0
    deltas = []
    groups = result.get("groups", ())
    if len(groups) != result["n"]:
        groups = ()
    for group in groups:
        times = group["times_ms"]
        cells = dict(zip(group["arms"][1:-1], times[1:-1], strict=True))
        full = cells[max(cells)]
        wins += round(min(times[0], times[-1]) - full, 6) >= 2 * noise_ms
        better += group["vs_best_ms"] <= -2 * noise_ms
        center = (times[0] + times[-1]) / 2
        deltas.append({mask: round(t - center, 6) for mask, t in cells.items()})
    contrasts = []
    for item in result["interactions"]:
        if item["status"] == "synergy":
            mask = item["mask"]
            required = round((1 << mask.bit_count()) * noise_ms, 6)
            status = _direction(_contrasts(deltas, mask), required) if deltas else "unclear"
            item = {**item, "status": status, "required_ms": required}
        contrasts.append(item)
    return {
        **result,
        "wins": min(result["wins"], wins),
        "better": min(result["better"], better),
        "interactions": contrasts,
    }


def _index(records, noise_ms):
    """Deduplicate by recording, and remap every arm from acquisition order to slider identity."""
    direct, arms, interactions = defaultdict(list), defaultdict(list), defaultdict(list)
    settings = {}
    seen = set()
    for row in sorted(records, key=lambda r: (r["completed"], r["id"]), reverse=True):
        result = row["result"]
        if (
            row["id"] in seen
            or not result.get("eligible")
            or result.get("demo")
            or row.get("stale")
            or row.get("enabled") is False
            or result["n"] < MIN_TRIALS
        ):
            continue
        order = [_dose(s) for s in row["settings"]]
        if len(order) not in (2, 3) or len({d[0] for d in order}) != len(order):
            continue
        seen.add(row["id"])
        for s in row["settings"]:
            settings.setdefault(_dose(s), _setting(s))
        result = _recheck(result, noise_ms)
        direct[tuple(sorted(order))].append({**row, "result": result})
        for a in result["arms"]:
            arms[_part(order, a["mask"])].append(a)
        for item in result["interactions"]:
            interactions[_part(order, item["mask"])].append(item)
    return direct, arms, {k: _interaction(v) for k, v in interactions.items()}, settings


def _assess(rows):
    """An extra slider must beat both original controls AND the best simpler alternative."""
    results = [r["result"] for r in rows]
    blockers = []
    for passed, failed, loss, noise in (
        ("wins", "losses", "lap_loss", "lap_noise"),
        ("better", "worse", "subset_loss", "subset_noise"),
    ):
        signs = {r[passed] * 4 >= 3 * r["n"] and not r[failed] for r in results}
        if any(r[failed] for r in results):
            blockers.append(loss)
        if len(signs) > 1:
            blockers.append("inconsistent")
        elif False in signs and loss not in blockers:
            blockers.append(noise)
    if rows and (len(rows) > 1 or rows[0].get("forecast")):
        frozen = rows[0].get("forecast")
        prior = (
            frozen["delta_ms"]["median"]
            if frozen
            else median(r["delta_ms"]["median"] for r in results[1:])
        )
        last = results[0]
        miss = last["delta_ms"]["median"] - prior
        if miss > max(last["required_ms"], abs(prior) / 4):
            blockers.append("calibration")
    return blockers


def _plan(key, singles, direct, arms, interactions, settings, numbers):
    rows = direct.get(key, [])
    results = [r["result"] for r in rows]
    one = [singles[d] for d in key if d in singles]
    gains = Counter(no for s in one for no in s["benefits"])
    contrasts = []
    component_loss = False
    costs = {c for r in results for c in r["costs"]}
    risks = {code for r in results for code in r["risks"]}
    subset_costs = {c for s in one for c in s["costs"]}
    subset_risks = {code for s in one for code in s["risks"]}
    for mask in range(1, 1 << len(key)):
        part = _part(key, mask)
        if part != key:
            for a in arms.get(part, ()):
                subset_costs.update(a["costs"])
                subset_risks.update(a["risks"])
                component_loss |= bool(a["losses"] or a["worse"])
        if part in interactions:
            contrasts.append({"mask": mask, **interactions[part]})
    # A subset observed inside a larger experiment is diagnostic only. Carry
    # its warnings even when this particular combination has no dedicated run.
    for a in arms.get(key, ()):
        costs.update(a["costs"])
        risks.update(a["risks"])
    coverage = set(numbers) if rows else set()
    benefits = set()
    for r in results:
        full = next(a for a in r["arms"] if a["mask"] == (1 << len(key)) - 1)
        coverage.intersection_update(c["no"] for c in full["corners"])
        benefits.update(r["benefits"])
    calibration = _calibration(rows)
    blockers = _assess(rows)
    if results and numbers - coverage:
        blockers.append("coverage")
    if risks or costs:
        blockers.append("risk")
    if subset_risks or subset_costs:
        blockers.append("subset_risk")
    if any(s["blocked"] for s in one):
        blockers.append("single")
    if any(c["status"] in ("antagonism", "mixed") for c in contrasts):
        blockers.append("antagonism")
    if component_loss:
        blockers.append("component_loss")
    if any(a["losses"] for a in arms.get(key, ())):
        blockers.append("lap_loss")
    if any(a["worse"] for a in arms.get(key, ())):
        blockers.append("subset_loss")

    if {"risk", "lap_loss", "subset_loss"} & set(blockers):
        action = "restore"
    elif blockers:
        action = "hold"
    elif results:
        action = "confirm"
    else:
        action = "probe"

    delta = _combine([r["delta_ms"] for r in results])
    margin = _combine([r["vs_best_ms"] for r in results])
    forecast = None
    if action == "confirm":
        mae = calibration["mae_ms"] or 0
        estimate = {
            **delta,
            "low": min(delta["low"], round(delta["median"] - mae, 3)),
            "high": max(delta["high"], round(delta["median"] + mae, 3)),
        }
        forecast = {"n": delta["n"], "batches": len(rows), "delta_ms": estimate}
    return {
        "settings": [settings[d] for d in key],
        "action": action,
        "blockers": list(dict.fromkeys(blockers)),
        "singles": one,
        "benefits": sorted(benefits - costs),
        "costs": sorted(costs),
        "subset_costs": sorted(subset_costs),
        "unknown": sorted(numbers - coverage),
        "risks": sorted(risks | subset_risks),
        "overlap": sorted(c for c, n in gains.items() if n > 1),
        "n": delta["n"] if delta else 0,
        "batches": len(rows),
        "ids": [r["id"] for r in rows],
        "delta_ms": delta,
        "vs_best_ms": margin,
        "interactions": contrasts,
        "forecast": forecast,
        "calibration": calibration,
    }


def _priority(plan):
    key = _key(plan["settings"])
    grade = {"confirm": 0, "probe": 1, "hold": 2, "restore": 3}[plan["action"]]
    if plan["batches"]:
        value = plan["delta_ms"]["median"] + (plan["calibration"]["mae_ms"] or 0)
        return grade, 0, value, plan["vs_best_ms"]["median"], -len(plan["benefits"]), len(key), key
    one = plan["singles"]
    timed = all(s["status"] == "faster" for s in one)
    return (
        grade,
        1,
        not timed,
        sum(len(s["unknown"]) for s in one),
        not any(item["status"] == "synergy" for item in plan["interactions"]),
        -len({c for s in one for c in s["benefits"]}),
        len(key),
        len(plan["overlap"]),
        max(s["delta_ms"]["median"] for s in one) if timed else 0,
        key,
    )


def recommend(track, records, *, noise_ms=None):
    """Independent P4 results can nominate experiments. They never predict a joint lap."""
    if track.get("demo"):
        return {"selected": None, "plans": []}
    direct, arms, interactions, settings = _index(records, noise_ms)
    singles = {_dose(p["setting"]): _single(p, noise_ms) for p in track["plans"]}
    settings.update({d: s["setting"] for d, s in singles.items()})
    numbers = {c["no"] for c in track["corners"]}
    candidates = _shortlist(singles)
    proposed = {
        tuple(sorted(doses))
        for k in (2, 3)
        for doses in combinations(candidates, k)
        if len({d[0] for d in doses}) == k
    } - direct.keys()

    def evaluate(key):
        return _plan(key, singles, direct, arms, interactions, settings, numbers)

    measured = [evaluate(k) for k in direct]
    new = sorted((evaluate(k) for k in proposed), key=_priority)
    plans = sorted(measured + new[:MAX_PROBES], key=_priority)
    selected = 0 if plans and plans[0]["action"] in ("confirm", "probe") else None
    return {"selected": selected, "plans": plans}
