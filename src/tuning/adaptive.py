"""Deterministic, bounded search over prospective lap duels.

A point is the ordered vector of actual readings, including unchanged sliders.
Only fresh, complete duels can promote a point. P4/P5 may guide the search or
veto an unsafe dose, but cannot donate votes or an estimated combined time.
"""

from decimal import Decimal
from math import isfinite
from statistics import median

from .parameters import catalog


def _changes(a, point):
    return frozenset((i, v) for i, v in enumerate(point) if v != a[i])


def _grid(settings):
    sliders = {s["key"]: s for s in catalog()}
    keys = [s["parameter"] for s in settings]
    if len(settings) not in (2, 3) or len(set(keys)) != len(settings):
        raise ValueError("Use two or three distinct sliders")
    steps = []
    for item in settings:
        if item["parameter"] not in sliders:
            raise ValueError("Unknown slider")
        spec = sliders[item["parameter"]]
        step = Decimal(str(spec["step"]))
        steps.append(step)
        for v in (item["before"], item["after"]):
            if (
                type(v) not in (int, float)
                or not spec["min"] <= v <= spec["max"]
                or Decimal(str(v)) % step
            ):
                raise ValueError("Invalid reading")
        if item["before"] == item["after"]:
            raise ValueError("Empty slider interval")
    return steps


def _mid(a, b, step):
    """Round half a change towards its starting point on the game grid."""
    start, end = Decimal(str(a)), Decimal(str(b))
    return float(start + ((end - start) / step // 2) * step)


def _history(settings, a, limit, steps, prior):
    # Never project an out-of-scope combination onto the remaining coordinates.
    axes = {s["parameter"]: i for i, s in enumerate(settings)}

    def project(items):
        point = list(a)
        for item in items:
            i = axes.get(item["parameter"])
            v = item["after"]
            if (
                i is None
                or item["before"] != a[i]
                or point[i] != a[i]
                or not min(a[i], limit[i]) <= v <= max(a[i], limit[i])
                or a[i] == v
                or Decimal(str(v)) % steps[i]
            ):
                return None
            point[i] = v
        return tuple(point)

    joint, singles, veto = [], [], set()
    for p in prior:
        point = project(p["settings"])
        if point and point != a:
            key = _changes(a, point)
            if (
                p["action"] not in ("confirm", "probe")
                or p.get("blockers")
                or p.get("costs")
                or p.get("risks")
                or p.get("subset_costs")
            ):
                veto.add(key)
            else:
                (joint if len(key) > 1 else singles).append(point)
        for s in p.get("singles", ()):
            one = project([s["setting"]])
            if one:
                if s.get("blocked") or s.get("costs") or s.get("risks") or s.get("action") == "restore":
                    veto.add(_changes(a, one))
                elif s.get("benefits"):
                    singles.append(one)
    return joint, singles, veto


def _points(a, limit, steps, best, failed, joint, singles):
    """Start from historical proposals, then shrink or change one coordinate."""
    if failed:
        last, outcome, margin = failed[-1]
        # Only contract a promising move once. Repeated halving on the same
        # diagonal could exhaust the entire search without changing axes.
        if outcome == "futile" and margin < 0 and len(failed) == 1:
            yield tuple(_mid(x, y, h) for x, y, h in zip(best, last, steps, strict=True)), "refine"
    for point in joint:
        yield point, "history_seed"
    if best == a:
        if not failed:
            yield limit, "manual_seed"
        for point in singles:
            yield point, "history_seed"

    # When a combination has costs, isolate its sliders. After a promotion,
    # vary one slider at a time around the incumbent, trying other axes before
    # returning to a failed direction. Endpoints and midpoints stay in bounds.
    def move(i, value):
        return best[:i] + (value,) + best[i + 1 :]

    if best == a:
        for i, v in enumerate(limit):
            yield move(i, v), "simplify"
    else:
        for end in (a, limit):
            for i, v in enumerate(end):
                yield move(i, _mid(best[i], v, steps[i])), "refine"
        for point in singles:
            yield point, "history_seed"
        for end in (a, limit):
            for i, v in enumerate(end):
                yield move(i, v), "simplify" if end == a else "refine"
    yield tuple(_mid(x, y, h) for x, y, h in zip(a, limit, steps, strict=True)), "refine"
    for i, v in enumerate(limit):
        yield move(i, _mid(a[i], v, steps[i])), "refine"


def _order(best, a, groups):
    if best == a:
        return [0, 2, 0]
    return [0, 2, 1, 0] if groups % 2 else [0, 1, 2, 0]


def _grade(result, order, required, noise, best_ms):
    times = result["times_ms"]
    t = times[order.index(2)]
    if 1 in order and (
        result["incumbent_costs"]
        or result["incumbent_risks"]
        or result["incumbent_ms"] >= 0
        or round(abs(result["incumbent_ms"] - best_ms), 6) >= 2 * noise
    ):
        return "incumbent"
    if result["costs"] or result["risks"]:
        return "cost"
    # A large user target cannot mask a significant loss.
    if round(t - max(times[0], times[-1]), 6) >= 2 * noise or (
        1 in order and result["margin_ms"] >= 2 * noise
    ):
        return "loss"
    if round(min(times[0], times[-1]) - t, 6) >= required and result["margin_ms"] <= -required:
        return "win"
    return "unclear"


def plan(settings, prior, rounds, *, budget, target_ms, noise_ms, spent_extra=0):
    """Replay in order with frozen inputs. Never pool trials across candidates.

    Require at least three wins against both A laps and any incumbent, within
    four attempts. One miss forces a fourth group; two make promotion impossible.
    Reject harm immediately. Stop at a local plateau or before spending laps
    on a challenge that cannot be confirmed within the remaining budget.
    """
    if (
        type(budget) is not int
        or budget < 0
        or type(spent_extra) is not int
        or spent_extra < 0
        or not all(type(v) in (int, float) and isfinite(v) for v in (target_ms, noise_ms))
        or target_ms < 0
        or noise_ms <= 0
    ):
        raise ValueError("Invalid budget, target or baseline")
    steps = _grid(settings)
    a = tuple(s["before"] for s in settings)
    limit = tuple(s["after"] for s in settings)
    joint, singles, veto = _history(settings, a, limit, steps, prior)
    required = max(2 * noise_ms, target_ms)
    best, best_ms = a, 0
    best_stats = {"best_groups": 0, "best_wins": 0, "best_range_ms": None}
    tried, ids = {a}, set()
    failed, deltas = [], []
    wins = 0
    last = None
    spent = spent_extra + sum(len(row["order"]) for row in rounds)
    remaining = max(0, budget - spent)

    def report(status, reason, needed=0):
        run = status == "run"
        pause = status == "pause"
        full = (4 - len(deltas)) * len(order) if run else 0
        return {
            "status": status,
            "reason": reason,
            "last": last,
            "best": list(a if pause else best),
            "best_delta_ms": 0 if pause else best_ms,
            **({"best_groups": 0, "best_wins": 0, "best_range_ms": None} if pause else best_stats),
            "candidate": list(candidate) if run else None,
            "order": order if run else [],
            "laps": len(order) if run else 0,
            "min_laps": needed if run else 0,
            "max_laps": min(full, remaining // len(order) * len(order)) if run else 0,
            "full_laps": full,
            "needed_laps": needed,
            "spent": spent,
            "remaining": remaining,
            "budget": budget,
            "required_ms": required,
            "groups": len(deltas),
            "wins": wins,
        }

    for index in range(len(rounds) + 1):
        if not deltas:
            if len(failed) >= len(a) + 1:
                return report("stop", "plateau")
            for candidate, reason in _points(a, limit, steps, best, failed, joint, singles):
                if candidate not in tried and not any(key <= _changes(a, candidate) for key in veto):
                    break
            else:
                return report("stop", "blocked" if not ids else "exhausted")
        else:
            reason = "repeat" if len(deltas) == wins else "tiebreak"
        order = _order(best, a, len(deltas))
        if index == len(rounds):
            needed = (3 - wins) * len(order)
            if remaining < needed:
                return report("stop", "budget", needed)
            return report("run", reason, needed)

        row = rounds[index]
        r = row["result"]
        if (
            not r["eligible"]
            or not row["id"]
            or row["id"] in ids
            or row["order"] != order
            or tuple(row["incumbent"]) != best
            or tuple(row["candidate"]) != candidate
        ):
            last = "history"
            return report("pause", last)
        ids.add(row["id"])
        last = _grade(r, order, required, noise_ms, best_ms)
        if last == "incumbent":
            return report("pause", last)
        deltas.append(r["delta_ms"])
        wins += last == "win"
        if last in ("cost", "loss"):
            if last == "cost" or r["delta_ms"] >= 2 * noise_ms:
                veto.add(_changes(a, candidate))
        elif wins == 3:
            last = "promote"
        elif len(deltas) - wins >= 2:
            last = "futile"
        else:
            continue

        tried.add(candidate)
        if last == "promote":
            best, best_ms = candidate, round(median(deltas), 6)
            best_stats = {
                "best_groups": len(deltas),
                "best_wins": wins,
                "best_range_ms": [min(deltas), max(deltas)],
            }
            failed.clear()
        else:
            failed.append((candidate, last, median(deltas) - best_ms))
        deltas, wins = [], 0
