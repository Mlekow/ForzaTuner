"""Evidence-first handling heuristics for the FH6 Data Out stream."""

from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass, field
from itertools import pairwise

from src.telemetry.packet import TelemetryData

from .corners import (
    LATERAL_G_CORNER,
    MAX_GAP_MS,
    SPEED_MIN_MS,
    TESTS,
    find_corners,
    pedal,
)

WHEELS = ("fl", "fr", "rl", "rr")
MIN_ACTIVE_MS = 1000


@dataclass
class HandlingIssue:
    severity: str
    category: str
    phase: str
    message: str
    suggestion: str
    metric: dict = field(default_factory=dict)


@dataclass
class PhaseBreakdown:
    total: int = 0
    cornering: int = 0
    braking: int = 0
    acceleration: int = 0
    neutral: int = 0
    paused_filtered: int = 0


@dataclass
class HandlingReport:
    issues: list[HandlingIssue]
    overall_score: int | None
    summary: str
    phase_breakdown: PhaseBreakdown = field(default_factory=PhaseBreakdown)
    status: str = "ready"
    active_ms: int = 0
    corners: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        result = asdict(self)
        pb = result["phase_breakdown"]
        pb["total_active_frames"] = pb.pop("total")
        return result


def _phase(f: TelemetryData) -> str:
    if abs(f.g_force_lateral) >= LATERAL_G_CORNER:
        return "cornering"
    return {"brake": "braking", "power": "acceleration", "coast": "neutral"}[pedal(f)]


def _active(f: TelemetryData) -> bool:
    return bool(f.is_race_on and f.speed_ms >= SPEED_MIN_MS)


def _corner_issues(corners: list[dict]) -> list[HandlingIssue]:
    issues = []
    clean = [c for c in corners if c["clean"] and c["complete"]]
    duration = sum(c["duration_ms"] for c in clean)
    for side, category in (("front", "understeer"), ("rear", "oversteer")):
        matches = [c for c in clean if c["bias"] == side]
        if not matches:
            continue
        worst = max(matches, key=lambda c: c["loss_ms"][side])
        ratio = sum(c["loss_ms"][side] for c in clean) / duration
        issues.append(
            HandlingIssue(
                "critical" if ratio >= 0.4 else "warning",
                category,
                "cornering",
                f"Possible {category}: {side} slip dominates for {ratio:.0%} of clean corner time.",
                worst["suggestion"],
                {
                    category + "_ratio": round(ratio, 3),
                    "corner_count": len(matches),
                    "cornering_frames": sum(c["frames"] for c in clean),
                    "worst_start_ms": worst["start_ms"],
                    "motion_state": worst["dynamics"]["motion"]["state"],
                    "hypothesis": worst["dynamics"]["cause"],
                    "priorities": worst["dynamics"]["priorities"],
                    "phase": worst["phase"],
                    "front_slip_norm": worst["front_slip"],
                    "rear_slip_norm": worst["rear_slip"],
                },
            )
        )
    if any(c["bias"] in ("both", "mixed") for c in clean):
        issues.append(
            HandlingIssue(
                "warning",
                "mixed_slip",
                "cornering",
                "Both axles or alternating axles show high slip.",
                TESTS["both"] if any(c["bias"] == "both" for c in clean) else TESTS["repeat"],
            )
        )
    return issues


def _longitudinal(active: list[TelemetryData]) -> list[HandlingIssue]:
    issues = []
    for phase, key in (("acceleration", "spin_ratio"), ("braking", "lockup_ratio")):
        samples = [f for f in active if _phase(f) == phase and not f.hand_brake]
        if len(samples) < 10:
            continue

        def peak(f, phase=phase):
            wheels = WHEELS
            if phase == "acceleration":
                wheels = {0: WHEELS[:2], 1: WHEELS[2:]}.get(f.drivetrain, WHEELS)
            return max(abs(getattr(f.tire_slip_ratio, w)) for w in wheels)

        slips = [v for f in samples if (v := peak(f)) > 1.0]
        ratio = len(slips) / len(samples)
        if len(slips) >= 3 and ratio > 0.1:
            issues.append(
                HandlingIssue(
                    "warning",
                    "tire_slip",
                    phase,
                    f"High normalized longitudinal slip in {ratio:.0%} of straight {phase} samples.",
                    (
                        "Try a slower throttle ramp in the same gear."
                        if phase == "acceleration"
                        else "Repeat with a more progressive brake application. Check ABS before inferring lockup."
                    ),
                    {
                        key: round(ratio, 3),
                        "avg_slip_norm": round(statistics.mean(slips), 3),
                        "affected_frames": len(slips),
                        "samples": len(samples),
                    },
                )
            )
    return issues


def _chassis(active: list[TelemetryData]) -> list[HandlingIssue]:
    issues = []
    temps = {}
    for wheel in WHEELS:
        travel = [getattr(f.suspension_travel, wheel) for f in active]
        for key, hits, label in (
            ("bottom_ratio", sum(t > 0.90 for t in travel), "compression"),
            ("top_ratio", sum(t < 0.10 for t in travel), "extension"),
        ):
            ratio = hits / len(active)
            if ratio > 0.05 and hits >= 3:
                issues.append(
                    HandlingIssue(
                        "warning" if key == "bottom_ratio" else "info",
                        "suspension",
                        "general",
                        f"{wheel.upper()} near full {label} in {ratio:.0%} of samples.",
                        (
                            "Check kerbs and travel near slip onset. Compare a repeat on smooth pavement."
                            if key == "bottom_ratio"
                            else "Check for unloading over crests and on inside wheels."
                        ),
                        {"wheel": wheel, key: round(ratio, 3)},
                    )
                )
        readings = [getattr(f.tire_temp, wheel) for f in active if getattr(f.tire_temp, wheel) > 0]
        if not readings:
            continue
        avg = temps[wheel] = statistics.mean(readings)
        if avg >= 120:
            issues.append(
                HandlingIssue(
                    "info",
                    "tire_heat",
                    "general",
                    f"{wheel.upper()} mean tire temperature {avg:.1f} °C.",
                    "Compare the same compound after warm-up. Check sustained slip before changing setup.",
                    {"wheel": wheel, "avg_temp": round(avg, 1), "max_temp": round(max(readings), 1)},
                )
            )

    if len(temps) == 4 and min(temps.values()) >= 50:
        fl, fr, rl, rr = (temps[w] for w in WHEELS)
        for pair, diff in (
            ("FL/FR", fl - fr),
            ("RL/RR", rl - rr),
            ("Front/Rear", (fl + fr - rl - rr) / 2),
        ):
            if abs(diff) >= 15:
                issues.append(
                    HandlingIssue(
                        "info",
                        "tire_balance",
                        "general",
                        f"{pair} mean difference {diff:+.1f} °C.",
                        "Check route bias and repeat. One temperature per wheel cannot diagnose camber.",
                        {"pair": pair, "diff_c": round(diff, 1)},
                    )
                )
    fast = [f for f in active if f.speed_ms > 50 and abs(f.steer) < 10 and abs(f.g_force_lateral) < 0.2]
    if len(fast) >= 20:
        yaw_std = statistics.pstdev(f.angular_velocity_y for f in fast)
        if yaw_std >= 0.08:
            issues.append(
                HandlingIssue(
                    "warning",
                    "high_speed",
                    "general",
                    f"Variable yaw rate at speed (σ {yaw_std:.3f} rad/s).",
                    "Check steering corrections and bumps on a repeat straight before adjusting alignment.",
                    {"yaw_rate_std": round(yaw_std, 4), "high_speed_frames": len(fast)},
                )
            )
    return issues


def analyze_telemetry(frames: list[TelemetryData]) -> HandlingReport:
    # The store already slices by car and clock. Also filter directly supplied fixtures.
    unique = [f for i, f in enumerate(frames) if not i or f.timestamp_ms != frames[i - 1].timestamp_ms]
    active = [f for f in unique if _active(f)]
    ms = sum(
        b.timestamp_ms - a.timestamp_ms
        for a, b in pairwise(unique)
        if _active(a) and _active(b) and 0 < b.timestamp_ms - a.timestamp_ms <= MAX_GAP_MS
    )
    pb = PhaseBreakdown(total=len(active), paused_filtered=len(frames) - len(active))
    for frame in active:
        phase = _phase(frame)
        setattr(pb, phase, getattr(pb, phase) + 1)
    if ms < MIN_ACTIVE_MS or len(active) < 12:
        return HandlingReport(
            [],
            None,
            "Need at least 1 s and 12 moving samples above 18 km/h.",
            pb,
            "insufficient" if frames else "empty",
            ms,
        )
    corners = find_corners(unique)
    issues = _corner_issues(corners) + _longitudinal(active) + _chassis(active)
    weights = {"critical": 20, "warning": 10, "info": 0}
    issues.sort(key=lambda i: -weights[i.severity])
    # Retain the legacy score as a heuristic only when there is a full, clean bend.
    scored = any(c["complete"] and c["clean"] for c in corners)
    score = max(0, 100 - sum(weights[i.severity] for i in issues)) if scored else None
    summary = (
        f"{len(corners)} corner segments, {len(issues)} observations from {ms / 1000:.1f} s of driving."
    )
    if not scored:
        summary += " Need a clean, complete bend for a handling score."
    return HandlingReport(issues, score, summary, pb, "ready" if scored else "limited", ms, corners)


def build_structured_diagnosis(report: HandlingReport) -> dict:
    """Same evidence as the web view, with category lookups for MCP clients."""
    out = report.to_dict()
    issues = out.pop("issues")

    def detected(category, phase=None):
        for i in issues:
            if i["category"] == category and (phase is None or i["phase"] == phase):
                return {"detected": True, "severity": i["severity"], **i["metric"]}
        return {"detected": False}

    def metrics(category):
        return [dict(i["metric"], severity=i["severity"]) for i in issues if i["category"] == category]

    susp = metrics("suspension")
    return {
        **out,
        "understeer": detected("understeer"),
        "oversteer": detected("oversteer"),
        "wheelspin": detected("tire_slip", "acceleration"),
        "lockup": detected("tire_slip", "braking"),
        "high_speed_instability": detected("high_speed"),
        "tire_heat": {
            "issues": [
                {
                    "wheel": m["wheel"],
                    "avg_c": m["avg_temp"],
                    "max_c": m["max_temp"],
                    "severity": m["severity"],
                }
                for m in metrics("tire_heat")
            ]
        },
        "tire_balance": {"issues": metrics("tire_balance")},
        "suspension": {
            "bottoming": [m["wheel"] for m in susp if "bottom_ratio" in m],
            "topping": [m["wheel"] for m in susp if "top_ratio" in m],
        },
        "top_recommendations": list(dict.fromkeys(i["suggestion"] for i in issues))[:3],
        "all_issues_count": len(issues),
    }
