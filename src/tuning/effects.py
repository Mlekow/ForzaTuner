"""Empirical single-slider effects from measured, matched A/B/A triplets.

All outcome changes are B minus the midpoint of the two A passes. Do not
infer a per-click slope, pool different start values or discard bad outcomes.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from hashlib import sha256
from statistics import median

from .corners import compare_runs
from .measurement import response_delta
from .priorities import repeated_pattern

ARMS = ("a", "b", "restored")
MIN_TRIALS = 3
METRICS = ("target_pp", "other_pp", "both_pp", "exit_kmh", "min_kmh", "q_pct", "beta_deg")
NOTES = {
    "inactive": (
        "症状出现前缺少该挡位或相应踏板操作的证据，仅保存日志。",
        "No evidence of the selected gear or relevant pedal use up to symptom onset. Journal only.",
    ),
    "used": ("本组已纳入效果统计。", "Included in slider history."),
    "preview": (
        "单组观测。保存时需填一项改动并核对还原值。",
        "One observation. Record one slider and verify restoration to learn.",
    ),
    "demo": ("合成示例，不写入实测库。", "Synthetic example, excluded from measured history."),
    "unknown": (
        "没有可核对的原始弯道摘要，仅保存日志。",
        "Missing or expired receiver data. Journal only.",
    ),
    "mismatch": (
        "提交的读数与接收器记录不符，仅保存日志。",
        "Submitted evidence differs from the recorded pass. Journal only.",
    ),
    "order": ("三趟采集顺序不符，仅保存日志。", "Capture order must be A, B, then restored A."),
    "profile": (
        "三趟的配置名称不一致，无法隔离单项效果。",
        "All three passes need the same base profile.",
    ),
    "conditions": (
        "驾驶条件、操作或还原基准有差异，仅保存日志。",
        "Inputs, conditions or return baseline differ. Journal only.",
    ),
    "baseline": (
        "两次 A 未能复现同一轴、挡位和原因，暂不学习。",
        "The original symptom, gear and cause did not repeat on both A passes.",
    ),
    "reuse": (
        "已有试验使用了其中一趟，本组不重复计数。",
        "A pass already contributes to another trial. No additional vote.",
    ),
    "unverified": (
        "尚未确认只有一项改动且已恢复原值，仅保存日志。",
        "Single change and restoration not confirmed. Journal only.",
    ),
}


def _canonical(x):
    # Browser JSON round trips can turn 0.0 (including negative zero) into 0.
    if isinstance(x, dict):
        return {k: _canonical(v) for k, v in x.items()}
    if isinstance(x, (tuple, list)):
        return [_canonical(v) for v in x]
    if type(x) in (int, float):
        return float(x) if x else 0
    return x


def fingerprint(c):
    """Bind inputs and measured outputs to a receiver summary without storing the route twice."""
    fields = (
        "start_ms",
        "end_ms",
        "duration_ms",
        "complete",
        "clean",
        "direction",
        "path",
        "entry_kmh",
        "min_kmh",
        "exit_kmh",
        "loss_ms",
        "throttle_pct",
        "brake_pct",
        "entry_temp_c",
        "profile",
        "event",
        "bias",
        "travel_limit_ms",
        "test",
    )
    data = {k: c.get(k) for k in fields}
    d = c.get("dynamics") or {}
    m = d.get("motion") or {}
    data.update(
        spin=d.get("power_slip_ms"),
        before=m.get("before"),
        after=m.get("after"),
        motion_reason=m.get("reason"),
        motion_axis=m.get("axis"),
        residual=m.get("max_residual_ms2"),
        inside=(d.get("wheels") or {}).get("inside"),
        wheel_ms=(d.get("wheels") or {}).get("durations_ms"),
    )
    raw = json.dumps(_canonical(data), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def mark(observation, reason):
    zh, en = NOTES[reason]
    return {**observation, "eligible": reason == "used", "code": reason, "reason": en, "reason_zh": zh}


def engaged(parameter, corners):
    """Do not credit a slider activated only after the original symptom.

    Treat pedal use as an exposure screen, never as proof of applied torque.
    """
    onset = corners[0]["event"]["distance_pct"]
    for c in corners:
        p = c["profile"]
        end = int(onset * len(p["gear"]) / 100) + 1
        if parameter.startswith("gear_") and int(parameter[5:]) not in p["gear"][:end]:
            return False
        if parameter.startswith("brake_") and max(p["approach"]["brake"], *p["brake"][:end]) < 5:
            return False
        if (parameter.startswith("diff_accel_") or parameter == "center_rear") and max(
            p["throttle"][:end]
        ) < 20:
            return False
        if parameter.startswith("diff_decel_") and min(p["throttle"][:end]) >= 20:
            return False
    return True


def _share(c, axis):
    return 100 * c["loss_ms"][axis] / c["duration_ms"]


def _delta(values):
    a, b, r = values
    return round(b - (a + r) / 2, 2)


def risks_for(corners, axis, q, beta):
    """Check costs even if the main endpoint did not improve."""
    a, b, r = corners
    other = "rear" if axis == "front" else "front"
    flags = []
    for name, code in ((other, "other"), ("both", "both")):
        if _share(b, name) - min(_share(a, name), _share(r, name)) >= 5:
            flags.append(code)
    if b["exit_kmh"] < max(a["exit_kmh"], r["exit_kmh"]) - 2:
        flags.append("exit")
    if b["min_kmh"] < max(a["min_kmh"], r["min_kmh"]) - 3:
        flags.append("min_speed")
    if b["dynamics"]["motion"]["state"] == "conflict":
        flags.append("motion")
    if _share(b, axis) - max(_share(a, axis), _share(r, axis)) >= 5:
        flags.append("worse")
    prior, trial, last = [(c.get("dynamics") or {}).get("power_slip_ms") or {} for c in corners]
    if any(
        ms >= 120 and k in prior and k in last and max(prior[k], last[k]) < 120
        for k, ms in trial.items()
    ):
        flags.append("spin")
    if (
        b.get("travel_limit_ms", 0) >= 200
        or b.get("test") == "travel"
        or (b.get("dynamics") or {}).get("cause") in ("extension", "compression", "travel")
    ):
        flags.append("travel")
    if q is not None and beta is not None:
        if q >= 12 and beta >= 1:
            flags.append("rotation")
        if q <= -12 and axis == "front":
            flags.append("push")
    return flags


def observe(runs, result, grids=None):
    """One bracketed contrast. Exclusions remain auditable in the journal."""
    a, b, r = [runs[k] for k in ARMS]
    corners = [p["corner"] for p in (a, b, r)]
    axis = corners[0].get("bias")
    out = {"axis": None, "drift_pp": None, "metrics": None, "risks": [], "win": False}
    if axis not in ("front", "rear") or not all(c.get("dynamics") for c in corners):
        return mark(out, "baseline")
    other = "rear" if axis == "front" else "front"
    event = corners[0].get("event")
    q, beta = (None, None)
    if grids and event and all(grids):
        q, beta = response_delta(grids, event["distance_pct"])
    metrics = {
        k: _delta([_share(c, name) for c in corners])
        for k, name in (("target_pp", axis), ("other_pp", other), ("both_pp", "both"))
    }
    metrics.update(
        exit_kmh=_delta([c["exit_kmh"] for c in corners]),
        min_kmh=_delta([c["min_kmh"] for c in corners]),
        q_pct=q,
        beta_deg=beta,
    )
    original, trial, restored = [_share(c, axis) for c in corners]
    drift = abs(restored - original)
    risks = risks_for(corners, axis, q, beta)
    out.update(axis=axis, metrics=metrics, drift_pp=round(drift, 2), risks=risks)
    check = result.get("return_check") or {}
    if check.get("status") not in ("candidate", "tradeoff", "worse", "no_signal", "motion"):
        return mark(out, "conditions")
    aa = compare_runs(a, r, "repeat")
    if (
        not aa["comparable"]
        or not aa["attribution"]["matched"]
        or not repeated_pattern(corners[0], corners[2], aa["delta"])
    ):
        return mark(out, "baseline")
    # Both controls must be beaten by at least five points AND the observed drift.
    out["win"] = (
        check["status"] == "candidate"
        and min(original, restored) - trial >= max(5, drift)
        and not risks
        and q is not None
        and beta is not None
    )
    return mark(out, "demo" if a["demo"] else "preview")


def comparable_reference(reference, past):
    """Require the same symptom and input profile across *experiments* too."""
    x, y = reference["corner"], past["corner"]
    if not x.get("event") or not y.get("event"):
        return False
    if (x.get("benchmark") or {}).get("label") != (y.get("benchmark") or {}).get("label"):
        return False
    if x["direction"] != y["direction"] or x["bias"] != y["bias"]:
        return False
    # Historical comparison has no driver-order meaning. Check time ordering separately.
    pair = compare_runs(
        {**past, "run_id": "reference", "recorded_us": None},
        {**reference, "run_id": "query", "recorded_us": None},
        "setup",
    )
    return bool(
        pair["comparable"] and pair["attribution"]["matched"] and repeated_pattern(x, y, pair["delta"])
    )


def _range(items):
    values = [v for v in items if v is not None]
    if not values:
        return None
    return {
        "n": len(values),
        "median": round(median(values), 2),
        "low": min(values),
        "high": max(values),
    }


def _group(rows):
    setting = rows[0]["setting"]
    count = len(rows)
    harms = sum(bool(row["observation"]["risks"]) for row in rows)
    risks = Counter(code for row in rows for code in row["observation"]["risks"])
    wins = sum(row["observation"]["win"] for row in rows)
    metrics = {key: _range(row["observation"]["metrics"][key] for row in rows) for key in METRICS}
    # A recorded cost blocks endorsement at this dose. No-effect passes still count.
    status = "hold" if harms else "learning"
    observed = (metrics["q_pct"] or {}).get("n", 0)
    if count >= MIN_TRIALS and observed >= MIN_TRIALS:
        status = (
            "recommend"
            if (not harms and wins * 4 >= count * 3 and metrics["target_pp"]["median"] <= -5)
            else "hold"
        )
    return {
        **{k: setting[k] for k in ("parameter", "name", "name_zh", "unit", "before", "after")},
        "delta": round(setting["after"] - setting["before"], 5),
        "status": status,
        "n": count,
        "wins": wins,
        "harms": harms,
        "risks": dict(risks),
        "metrics": metrics,
        "ids": [r["id"] for r in rows],
    }


def summarize(rows, axis, label, *, demo=False):
    """Rank only exact tested endpoints. The ranges describe observations, not confidence."""
    by_change = defaultdict(list)
    for row in rows:
        s = row["setting"]
        by_change[s["parameter"], s["before"], s["after"]].append(row)
    if not by_change:
        return None
    groups = [_group(group) for group in by_change.values()]
    groups.sort(
        key=lambda g: (
            {"recommend": 0, "hold": 1, "learning": 2}[g["status"]],
            g["metrics"]["target_pp"]["median"],
            -g["n"],
            g["parameter"],
            g["before"],
            g["after"],
        )
    )
    status = groups[0]["status"]
    zh, en = {
        "recommend": (
            "仅在当前值与原值一致时，优先复试首项。变化取历史中位数，区间是实测最小至最大值。",
            "Retest the first option only from its recorded start. Medians and ranges summarize observed changes.",
        ),
        "hold": (
            "有副作用或改善不稳定，先保留原设定。",
            "Keep the original setup. Costs or inconsistent gains limit the evidence.",
        ),
        "learning": (
            "目前仅展示实测变化。每种改法至少需三组趟次独立且可核对车身响应的复测，暂不预测。",
            "Observed trials only. Collect at least three non-overlapping triplets with local motion coverage for one exact change before estimating.",
        ),
    }[status]
    return {
        "status": status,
        "axis": axis,
        "minimum": MIN_TRIALS,
        "demo": demo,
        "label": label,
        "groups": groups,
        "advice_zh": zh,
        "advice": en,
    }


def check_forecast(estimate, setting, metrics):
    """Evaluate a previously supported value using a new held-out triplet."""
    for group in (estimate or {}).get("groups", []):
        if group["status"] != "recommend" or any(
            group[k] != setting[k] for k in ("parameter", "before", "after")
        ):
            continue
        target = group["metrics"]["target_pp"]
        exit_kmh = group["metrics"]["exit_kmh"]["median"]
        return {
            "n": group["n"],
            "target_pp": target["median"],
            "exit_kmh": exit_kmh,
            "error_pp": round(metrics["target_pp"] - target["median"], 2),
            "error_kmh": round(metrics["exit_kmh"] - exit_kmh, 2),
            "in_range": target["low"] <= metrics["target_pp"] <= target["high"],
        }
    return None


def demo_effects():
    """Two illustrative dose groups for demo A, isolated from real drives."""
    rows = []
    for after, changes in [
        (29, [(-8, 0.4, 1), (-10, 0.8, 2), (-12, 0.6, 1)]),
        (28, [(-13, -2.6, 6), (-16, -3.1, 8), (-14, -2.8, 7)]),
    ]:
        for target, exit_speed, other in changes:
            risk = ["other", "exit"] if after == 28 else []
            rows.append(
                {
                    "id": -(len(rows) + 1),
                    "setting": {
                        "parameter": "arb_front",
                        "before": 30,
                        "after": after,
                        "name": "Front anti-roll bar",
                        "name_zh": "前防倾杆",
                        "unit": "game",
                    },
                    "observation": {
                        "win": not risk,
                        "risks": risk,
                        "metrics": {
                            "target_pp": target,
                            "exit_kmh": exit_speed,
                            "other_pp": other,
                            "both_pp": 0,
                            "min_kmh": 0.3,
                            "q_pct": 6 if after == 29 else 9,
                            "beta_deg": 0.2,
                        },
                    },
                }
            )
    return summarize(rows, "front", "Demo", demo=True)
