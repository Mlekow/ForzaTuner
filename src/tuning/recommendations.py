"""Rank exact, matched slider changes and audit predictions on later recordings.

The caller selects verified, independent observations for a vehicle, profile
and corner. Each eligible triplet counts in the effect estimate. A guided
recording gets at most one forecast check, even if it contains many triplets.
"""

from __future__ import annotations

from collections import defaultdict
from statistics import median

from .effects import MIN_TRIALS, _group, _range

DOSE = ("parameter", "before", "after")
ADVICE = {
    "recommend": (
        "仅在当前原值一致时优先复试首项。预计变化取实测中位数，排序考虑波动和复测误差。",
        "Retest the first choice from its recorded start. Ranking discounts variability and prior errors.",
    ),
    "hold": (
        "暂用原值。先核对代价、波动和最近复测结果。",
        "Keep the original setting. Check costs, variation and the latest retest.",
    ),
    "learning": (
        "仅展示历史观测。每种改法至少需三组能核对局部车身响应的独立复测。",
        "Observed changes only. Each change needs at least three independent trials with local motion.",
    ),
}


def _dose(setting):
    return tuple(setting[k] for k in DOSE)


def freeze(estimate, setting):
    """Copy one exact prediction at recording start. Never infer an untested step."""
    if not estimate or estimate.get("demo"):
        return None
    for g in estimate["groups"]:
        if g["status"] != "recommend" or _dose(g) != _dose(setting):
            continue
        target = g["metrics"]["target_pp"]
        return {
            **{k: g[k] for k in DOSE},
            "n": g["n"],
            "target_pp": target["median"],
            "exit_kmh": g["metrics"]["exit_kmh"]["median"],
            "low": target["low"],
            "high": target["high"],
        }
    return None


def check_batch(forecast, metrics):
    """Compare an entire P2 report's medians with its pre-recording forecast."""
    if not forecast or not metrics:
        return None
    actual = (metrics.get("target_pp") or {}).get("median")
    speed = (metrics.get("exit_kmh") or {}).get("median")
    if actual is None or speed is None:
        return None
    return {
        **{k: forecast[k] for k in ("n", "target_pp", "exit_kmh")},
        "actual_pp": actual,
        "actual_kmh": speed,
        "error_pp": round(actual - forecast["target_pp"], 3),
        "error_kmh": round(speed - forecast["exit_kmh"], 3),
        "in_range": forecast["low"] <= actual <= forecast["high"],
    }


def _wins(obs, minimum):
    """A stricter current noise limit may demote a win but never promote a loss."""
    m = obs["metrics"]
    if not obs["win"] or obs["risks"] or m["q_pct"] is None or m["beta_deg"] is None:
        return False
    if minimum <= 5:
        return True  # Both P2 and verified manual wins already clear this floor.
    if obs.get("min_gain_pp") is not None:
        return obs["min_gain_pp"] >= minimum
    a, r = obs.get("vs_a_pp"), obs.get("vs_restored_pp")
    if a is not None and r is not None:
        return max(a, r) <= -minimum
    # Manual history stores the contrast to the midpoint and |A₂ − A₁|.
    drift = obs.get("drift_pp")
    return drift is not None and round(m["target_pp"] + abs(drift) / 2, 3) <= -minimum


def _batch_check(rows):
    # A missing or inconsistent snapshot cannot be reconstructed from today's library.
    prior = rows[0].get("forecast")
    if (
        len(rows) < MIN_TRIALS
        or not prior
        or _dose(prior) != _dose(rows[0]["setting"])
        or any(row.get("forecast") != prior for row in rows)
    ):
        return None
    metrics = {
        k: {"median": round(median(row["observation"]["metrics"][k] for row in rows), 3)}
        for k in ("target_pp", "exit_kmh")
    }
    return check_batch(prior, metrics)


def _calibration(checks):
    n = len(checks)
    return {
        "n": n,
        "mae_pp": round(sum(abs(c["error_pp"]) for c in checks) / n, 3) if n else None,
        "bias_pp": round(sum(c["error_pp"] for c in checks) / n, 3) if n else None,
        "mae_kmh": round(sum(abs(c["error_kmh"]) for c in checks) / n, 3) if n else None,
        "in_range": sum(c["in_range"] for c in checks),
        "last": checks[0] if n else None,
    }


def _summarize(rows, minimum):
    # Input is newest first. The latest full recording must stand on its own,
    # even when enough earlier successes would hide a failed retest.
    batches = defaultdict(list)
    original_wins = 0
    adjusted = []
    for row in rows:
        obs = row["observation"]
        original_wins += obs["win"]
        item = {**row, "observation": {**obs, "win": _wins(obs, minimum)}}
        adjusted.append(item)
        if row.get("batch"):
            batches[row["batch"]].append(item)
    g = _group(adjusted)
    checks = [_batch_check(batch) for batch in batches.values()]
    calibration = _calibration([c for c in checks if c])
    obs = [row["observation"] for row in adjusted]
    ms = [o["metrics"] for o in obs]
    g["metrics"]["gate_ms"] = _range(m.get("gate_ms") for m in ms)
    target = g["metrics"]["target_pp"]["median"]
    spread = round(median(abs(m["target_pp"] - target) for m in ms), 3)
    # This priority score is a heuristic discount in pp, not a confidence limit.
    # Scale by error relative to the effect size. One large miss should not
    # permanently zero the score after a later independent confirmation.
    gain = max(0, -target)
    mae = calibration["mae_pp"] or 0
    score = round(max(0, gain - spread) * gain / (gain + mae), 3) if gain else 0
    blockers = []
    if g["harms"]:
        blockers.append("risk")
    if len(rows) < MIN_TRIALS or any(len(batch) < MIN_TRIALS for batch in batches.values()):
        blockers.append("sample")
    elif sum(m["q_pct"] is not None and m["beta_deg"] is not None for m in ms) < MIN_TRIALS:
        blockers.append("motion")
    else:
        if original_wins * 4 < len(rows) * 3:
            blockers.append("wins")
        if -target < minimum or (original_wins > g["wins"] and g["wins"] * 4 < len(rows) * 3):
            blockers.append("noise")
        if batches:
            latest = next(iter(batches.values()))
            if sum(row["observation"]["win"] for row in latest) * 4 < len(latest) * 3:
                blockers.append("batch")
            expected = checks[0]["target_pp"] if checks[0] else target
            actual = median(row["observation"]["metrics"]["target_pp"] for row in latest)
            # Test only the newest batch here. Older misses remain in the error
            # discount, but a successful independent rerun can restore eligibility.
            if actual - expected > max(minimum, -expected / 4):
                blockers.append("calibration")
        if -target >= minimum and round(-target - spread, 3) < minimum and "calibration" not in blockers:
            blockers.append("calibration")
    status = "recommend"
    if blockers:
        status = "learning" if set(blockers) <= {"sample", "motion"} else "hold"
    return {
        **g,
        "status": status,
        "guided": sum(map(len, batches.values())),
        "batches": len(batches),
        "spread_pp": spread,
        "score": score,
        "calibration": calibration,
        "blockers": blockers,
    }


def rank(rows, axis, label, minimum_pp=5):
    """Rank only exact endpoints, never mixing raw samples across doses."""
    by_dose = defaultdict(list)
    for row in sorted(rows, key=lambda r: (r.get("completed", 0), str(r["id"])), reverse=True):
        by_dose[_dose(row["setting"])].append(row)
    if not by_dose:
        return None
    minimum = max(5, minimum_pp)
    groups = [_summarize(group, minimum) for group in by_dose.values()]
    groups.sort(
        key=lambda g: (
            {"recommend": 0, "hold": 1, "learning": 2}[g["status"]],
            -g["score"],
            -g["batches"],
            -g["n"],
            _dose(g),
        )
    )
    status = groups[0]["status"]
    zh, en = ADVICE[status]
    return {
        "status": status,
        "axis": axis,
        "minimum": MIN_TRIALS,
        "minimum_pp": minimum,
        "demo": False,
        "label": label,
        "groups": groups,
        "advice_zh": zh,
        "advice": en,
    }
