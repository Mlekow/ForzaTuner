"""
Real-time Handling Analyzer v2 — Precise Diagnosis
- Filters game paused frames (is_race_on==0 / timestamp frozen)
- Separates driving phases: braking / cornering / acceleration / neutral
- Detects: understeer/oversteer, longitudinal slip/lockup, camber deviation,
        front/rear tire temperature imbalance, high-speed instability, suspension travel anomalies
- Each suggestion contains measured numerical values
"""
from __future__ import annotations
import math
import statistics
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.telemetry.packet import TelemetryData

# ── Threshold Constants ──────────────────────────────────────────────────────────
SPEED_MIN_MS          = 5.0    # m/s (~18 km/h), ignore below this
SLIP_ANGLE_PEAK       = 8.0    # degrees, lower bound of peak slip angle for front/rear tires
SLIP_ANGLE_CRITICAL   = 12.0   # degrees, beyond peak, grip drops sharply
UNDERSTEER_RATIO_WARN = 0.20   # 20% of cornering frames show understeer → warning
UNDERSTEER_RATIO_CRIT = 0.40   # 40% → critical
OVERSTEER_RATIO_WARN  = 0.15
OVERSTEER_RATIO_CRIT  = 0.35
US_OS_FRONT_REAR_RATIO = 1.3   # Ratio of front/rear slip angle

SLIP_RATIO_SPIN_WARN  = 0.12   # Longitudinal slip ratio, acceleration spin warning
SLIP_RATIO_SPIN_CRIT  = 0.25   # critical
SLIP_RATIO_LOCK_WARN  = -0.12  # Braking lockup warning
SLIP_RATIO_LOCK_CRIT  = -0.25

TIRE_TEMP_WARM        = 50.0   # °C, below this is considered cold, ignore
TIRE_TEMP_WARN        = 90.0   # °C, overheating warning
TIRE_TEMP_CRIT        = 110.0  # °C, severe overheating
CAMBER_DIFF_WARN      = 12.0   # °C, inside/outside temp diff, camber deviation warning
CAMBER_DIFF_CRIT      = 20.0   # °C, severe
FRONT_REAR_TEMP_DIFF  = 15.0   # °C, front/rear axle average temp diff

SUSP_LOW              = 0.10   # Suspension travel compression limit
SUSP_HIGH             = 0.90   # Suspension travel extension limit
SUSP_LOW_RATIO        = 0.05   # Over 5% time at limit → report
SUSP_HIGH_RATIO       = 0.05
SUSP_ASYM_DIFF        = 0.15   # Coaxial left/right travel diff threshold

HIGH_SPEED_MS         = 50.0   # m/s (~180 km/h), high speed threshold
YAW_OSCILLATION_WARN  = 0.08   # rad/s, high speed yaw oscillation threshold

LATERAL_G_CORNER      = 0.30   # g, lateral G above this is cornering
ACCEL_THRESHOLD       = 76     # 0-255, throttle pedal above this is accelerating
BRAKE_THRESHOLD       = 51     # 0-255, brake pedal above this is braking


# ── Data Structures ─────────────────────────────────────────────────────────

@dataclass
class HandlingIssue:
    severity: str        # "info" | "warning" | "critical"
    category: str        # See category list below
    phase: str           # "braking" | "cornering" | "acceleration" | "general"
    message: str         # User-facing description
    suggestion: str      # Suggestion with specific numerical values
    metric: dict = field(default_factory=dict)  # Raw measured values for AI reference


@dataclass
class PhaseBreakdown:
    total: int = 0
    cornering: int = 0
    braking: int = 0
    acceleration: int = 0
    neutral: int = 0
    paused_filtered: int = 0   # Number of filtered paused frames


@dataclass
class HandlingReport:
    issues: list[HandlingIssue]
    overall_score: int        # 0-100
    summary: str
    phase_breakdown: PhaseBreakdown = field(default_factory=PhaseBreakdown)

    def to_dict(self) -> dict:
        pb = self.phase_breakdown
        return {
            "overall_score": self.overall_score,
            "summary": self.summary,
            "phase_breakdown": {
                "total_active_frames": pb.total,
                "cornering": pb.cornering,
                "braking": pb.braking,
                "acceleration": pb.acceleration,
                "neutral": pb.neutral,
                "paused_filtered": pb.paused_filtered,
            },
            "issues": [
                {
                    "severity": i.severity,
                    "category": i.category,
                    "phase": i.phase,
                    "message": i.message,
                    "suggestion": i.suggestion,
                    "metric": i.metric,
                }
                for i in self.issues
            ],
        }


# ── Utility Functions ─────────────────────────────────────────────────────────

def _deg(rad: float) -> float:
    return math.degrees(rad)


def _safe_avg(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def _safe_max(vals: list[float]) -> float:
    return max(vals) if vals else 0.0


def _pct(count: int, total: int) -> float:
    return count / total if total > 0 else 0.0


# ── Phase 1: Filter Paused Frames ───────────────────────────────────────────────

def _filter_paused(frames: list["TelemetryData"]) -> tuple[list["TelemetryData"], int]:
    """
    Filter invalid frames generated when the game is paused:
    1. is_race_on == 0: menu/pause screen
    2. Consecutive identical timestamps: clock frozen
    3. Extremely low speed (< SPEED_MIN_MS): stationary/slow
    Returns (active frames list, filtered count)
    """
    filtered_count = 0
    active: list["TelemetryData"] = []
    prev_ts: int | None = None

    for f in frames:
        # Condition 1: race not on
        if f.is_race_on == 0:
            filtered_count += 1
            continue

        # Condition 2: timestamp frozen
        if prev_ts is not None and f.timestamp_ms == prev_ts:
            filtered_count += 1
            continue

        # Condition 3: speed too low
        if f.speed_ms < SPEED_MIN_MS:
            filtered_count += 1
            prev_ts = f.timestamp_ms
            continue

        prev_ts = f.timestamp_ms
        active.append(f)

    return active, filtered_count


# ── Phase 2: Driving Phase Classification ─────────────────────────────────────────────

def _classify_phase(f: "TelemetryData") -> str:
    """
    Classify frames by driving input and motion state:
    - braking: brake pedal > 20%
    - acceleration: throttle > 30% and lateral G is low (straight line acceleration)
    - cornering: lateral G > 0.3g
    - neutral: others
    """
    if f.brake > BRAKE_THRESHOLD:
        return "braking"
    lat_g = abs(f.g_force_lateral)
    if f.accel > ACCEL_THRESHOLD and lat_g < LATERAL_G_CORNER:
        return "acceleration"
    if lat_g > LATERAL_G_CORNER:
        return "cornering"
    return "neutral"


# ── Phase 3: Detectors ─────────────────────────────────────────────────

def _detect_understeer(
    cornering: list["TelemetryData"],
) -> HandlingIssue | None:
    """Understeer: Front slip angle significantly greater than rear during cornering"""
    if not cornering:
        return None

    us_frames = [
        f for f in cornering
        if (abs(_deg(f.tire_slip_angle.front_avg())) > SLIP_ANGLE_PEAK
            and abs(_deg(f.tire_slip_angle.front_avg()))
            > abs(_deg(f.tire_slip_angle.rear_avg())) * US_OS_FRONT_REAR_RATIO)
    ]
    ratio = _pct(len(us_frames), len(cornering))
    if ratio < UNDERSTEER_RATIO_WARN:
        return None

    front_slips = [abs(_deg(f.tire_slip_angle.front_avg())) for f in us_frames]
    rear_slips  = [abs(_deg(f.tire_slip_angle.rear_avg()))  for f in us_frames]
    avg_front   = _safe_avg(front_slips)
    avg_rear    = _safe_avg(rear_slips)
    max_front   = _safe_max(front_slips)

    sev = "critical" if ratio > UNDERSTEER_RATIO_CRIT else "warning"
    degree = "Noticeable" if ratio < UNDERSTEER_RATIO_CRIT else "Severe"

    suggestion = (
        f"Understeer detected in {ratio:.0%} of {len(cornering)} cornering frames\n"
        f"Avg front slip angle {avg_front:.1f}° (peak {max_front:.1f}°), rear {avg_rear:.1f}°\n"
        "→ Priority: Soften front ARB by 4~6 clicks (most direct)\n"
        "→ Secondary: Reduce front spring stiffness by 5~8%\n"
        "→ Fine-tune: Increase front negative camber by 0.3°\n"
        "→ Verify: Re-analyze, target understeer_ratio < 15%"
    )
    return HandlingIssue(
        severity=sev, category="understeer", phase="cornering",
        message=f"{degree} understeer ({ratio:.0%} frames affected)",
        suggestion=suggestion,
        metric={
            "understeer_ratio": round(ratio, 3),
            "avg_front_slip_deg": round(avg_front, 1),
            "avg_rear_slip_deg": round(avg_rear, 1),
            "peak_front_slip_deg": round(max_front, 1),
            "cornering_frames": len(cornering),
            "affected_frames": len(us_frames),
        },
    )


def _detect_oversteer(
    cornering: list["TelemetryData"],
) -> HandlingIssue | None:
    """Oversteer: Rear slip angle significantly greater than front during cornering"""
    if not cornering:
        return None

    os_frames = [
        f for f in cornering
        if (abs(_deg(f.tire_slip_angle.rear_avg())) > SLIP_ANGLE_PEAK
            and abs(_deg(f.tire_slip_angle.rear_avg()))
            > abs(_deg(f.tire_slip_angle.front_avg())) * US_OS_FRONT_REAR_RATIO)
    ]
    ratio = _pct(len(os_frames), len(cornering))
    if ratio < OVERSTEER_RATIO_WARN:
        return None

    rear_slips  = [abs(_deg(f.tire_slip_angle.rear_avg()))  for f in os_frames]
    front_slips = [abs(_deg(f.tire_slip_angle.front_avg())) for f in os_frames]
    avg_rear    = _safe_avg(rear_slips)
    avg_front   = _safe_avg(front_slips)
    max_rear    = _safe_max(rear_slips)

    # Distinguish entry oversteer vs exit oversteer
    entry_os = [f for f in os_frames if f.accel < 30]   # Lift-off / braking entry
    exit_os  = [f for f in os_frames if f.accel > 100]  # Acceleration exit

    if len(entry_os) > len(exit_os):
        phase_note = "Mainly occurs on corner entry (lift-off/braking)"
        extra_sug  = "→ Increase rear rebound damping, or soften rear ARB\n"
    else:
        phase_note = "Mainly occurs on corner exit acceleration"
        extra_sug  = "→ Increase differential accel lock by 10~15% (RWD), or soften rear ARB\n"

    sev = "critical" if ratio > OVERSTEER_RATIO_CRIT else "warning"
    suggestion = (
        f"Oversteer detected in {ratio:.0%} of {len(cornering)} cornering frames, {phase_note}\n"
        f"Avg rear slip angle {avg_rear:.1f}° (peak {max_rear:.1f}°), front {avg_front:.1f}°\n"
        "→ Priority: Soften rear ARB by 3~6 clicks\n"
        f"{extra_sug}"
        "→ Secondary: Reduce rear spring stiffness by 5%\n"
        "→ Verify: Re-analyze, target oversteer_ratio < 10%"
    )
    return HandlingIssue(
        severity=sev, category="oversteer", phase="cornering",
        message=f"{'Severe' if ratio > OVERSTEER_RATIO_CRIT else 'Noticeable'} oversteer ({ratio:.0%} frames affected, {phase_note})",
        suggestion=suggestion,
        metric={
            "oversteer_ratio": round(ratio, 3),
            "avg_rear_slip_deg": round(avg_rear, 1),
            "avg_front_slip_deg": round(avg_front, 1),
            "peak_rear_slip_deg": round(max_rear, 1),
            "entry_oversteer_frames": len(entry_os),
            "exit_oversteer_frames": len(exit_os),
            "cornering_frames": len(cornering),
        },
    )


def _detect_longitudinal_slip(
    accel_frames: list["TelemetryData"],
    brake_frames: list["TelemetryData"],
) -> list[HandlingIssue]:
    """Detect acceleration spin and braking lockup (longitudinal slip ratio)"""
    issues: list[HandlingIssue] = []

    # ── Acceleration Spin ────────────────────────────────────────────────────
    if accel_frames:
        # Max absolute slip ratio of 4 wheels (usually driven wheels)
        spin_frames = [
            f for f in accel_frames
            if max(
                abs(f.tire_slip_ratio.fl), abs(f.tire_slip_ratio.fr),
                abs(f.tire_slip_ratio.rl), abs(f.tire_slip_ratio.rr),
            ) > SLIP_RATIO_SPIN_WARN
        ]
        ratio = _pct(len(spin_frames), len(accel_frames))
        if ratio > 0.10:
            avg_slip = _safe_avg([
                max(abs(f.tire_slip_ratio.fl), abs(f.tire_slip_ratio.fr),
                    abs(f.tire_slip_ratio.rl), abs(f.tire_slip_ratio.rr))
                for f in spin_frames
            ])
            sev = "critical" if ratio > 0.35 else "warning"
            issues.append(HandlingIssue(
                severity=sev, category="tire_slip", phase="acceleration",
                message=f"Tire spin during acceleration ({ratio:.0%} time, avg slip {avg_slip:.2f})",
                suggestion=(
                    f"Driven wheel spin detected in {ratio:.0%} of {len(accel_frames)} acceleration frames\n"
                    f"Avg longitudinal slip ratio {avg_slip:.2f} (Ideal < 0.12)\n"
                    "→ Increase diff acceleration lock by 10~15% (reduce single wheel spin)\n"
                    "→ Increase driven wheel negative camber by 0.2~0.3°\n"
                    "→ Check if tire width matches horsepower"
                ),
                metric={
                    "spin_ratio": round(ratio, 3),
                    "avg_slip_ratio": round(avg_slip, 3),
                    "accel_frames": len(accel_frames),
                    "spin_frames": len(spin_frames),
                },
            ))

    # ── Braking Lockup ────────────────────────────────────────────────────
    if brake_frames:
        lock_frames = [
            f for f in brake_frames
            if min(
                f.tire_slip_ratio.fl, f.tire_slip_ratio.fr,
                f.tire_slip_ratio.rl, f.tire_slip_ratio.rr,
            ) < SLIP_RATIO_LOCK_WARN
        ]
        ratio = _pct(len(lock_frames), len(brake_frames))
        if ratio > 0.10:
            avg_slip = _safe_avg([
                min(f.tire_slip_ratio.fl, f.tire_slip_ratio.fr,
                    f.tire_slip_ratio.rl, f.tire_slip_ratio.rr)
                for f in lock_frames
            ])
            sev = "critical" if ratio > 0.30 else "warning"
            issues.append(HandlingIssue(
                severity=sev, category="tire_slip", phase="braking",
                message=f"Wheel lockup during braking ({ratio:.0%} time)",
                suggestion=(
                    f"Wheel lockup in {ratio:.0%} of {len(brake_frames)} braking frames\n"
                    f"Avg slip ratio {avg_slip:.2f} (Ideal > -0.12)\n"
                    "→ Check brake bias (front/rear distribution) in Forza\n"
                    "→ Brake in a straight line before turning\n"
                    "→ Stiffening front bump damping can reduce excessive front dive"
                ),
                metric={
                    "lockup_ratio": round(ratio, 3),
                    "avg_slip_ratio": round(avg_slip, 3),
                    "brake_frames": len(brake_frames),
                    "lockup_frames": len(lock_frames),
                },
            ))

    return issues


def _detect_tire_temperature(
    active: list["TelemetryData"],
) -> list[HandlingIssue]:
    """
    Tire temperature diagnosis:
    1. Single wheel overheating
    2. Coaxial L/R temp diff (camber deviation)
    3. Front/Rear axle temp imbalance
    """
    issues: list[HandlingIssue] = []

    # Only consider frames where tires are warmed up
    warm_frames = [f for f in active if (
        f.tire_temp.fl > TIRE_TEMP_WARM and f.tire_temp.fr > TIRE_TEMP_WARM
    )]
    if not warm_frames:
        return issues

    # ── 1. Single Wheel Overheating ─────────────────────────────────────────────────
    wheel_labels = [("fl", "Front Left"), ("fr", "Front Right"), ("rl", "Rear Left"), ("rr", "Rear Right")]
    for attr, label in wheel_labels:
        temps = [getattr(f.tire_temp, attr) for f in warm_frames]
        avg_t = _safe_avg(temps)
        max_t = _safe_max(temps)
        if max_t < TIRE_TEMP_WARN:
            continue

        sev = "critical" if max_t > TIRE_TEMP_CRIT else "warning"
        issues.append(HandlingIssue(
            severity=sev, category="tire_heat", phase="general",
            message=f"{label} tire {'severely ' if sev=='critical' else ''}overheating (avg {avg_t:.0f}°C, peak {max_t:.0f}°C)",
            suggestion=(
                f"{label} tire avg {avg_t:.0f}°C (peak {max_t:.0f}°C), ideal < 90°C\n"
                "→ Load is concentrated on this axle, check L/R temp diff (see below)\n"
                "→ Soften spring on this axle by 3~5% (reduce lateral load concentration)\n"
                "→ Check if camber on this wheel is too extreme"
            ),
            metric={"avg_temp": round(avg_t, 1), "max_temp": round(max_t, 1), "wheel": attr},
        ))

    # ── 2. Coaxial L/R Temp Diff ────────────────────
    front_diff = abs(
        _safe_avg([f.tire_temp.fl for f in warm_frames]) -
        _safe_avg([f.tire_temp.fr for f in warm_frames])
    )
    rear_diff = abs(
        _safe_avg([f.tire_temp.rl for f in warm_frames]) -
        _safe_avg([f.tire_temp.rr for f in warm_frames])
    )

    for diff, axle_label, hot_attr, cool_attr, hot_lbl, cool_lbl in [
        (front_diff, "Front Axle", "fl", "fr", "Front Left", "Front Right"),
        (rear_diff,  "Rear Axle", "rl", "rr", "Rear Left", "Rear Right"),
    ]:
        if diff < CAMBER_DIFF_WARN:
            continue
        hot_avg  = _safe_avg([getattr(f.tire_temp, hot_attr)  for f in warm_frames])
        cool_avg = _safe_avg([getattr(f.tire_temp, cool_attr) for f in warm_frames])
        if hot_avg < cool_avg:
            hot_lbl, cool_lbl = cool_lbl, hot_lbl
            hot_avg, cool_avg = cool_avg, hot_avg

        sev = "critical" if diff > CAMBER_DIFF_CRIT else "warning"
        issues.append(HandlingIssue(
            severity=sev, category="tire_balance", phase="general",
            message=f"{axle_label} L/R temp diff {diff:.0f}°C ({hot_lbl} is hotter)",
            suggestion=(
                f"{axle_label} L/R temp diff {diff:.0f}°C: {hot_lbl} {hot_avg:.0f}°C vs {cool_lbl} {cool_avg:.0f}°C\n"
                "Large difference indicates this side bears more lateral load, possibly:\n"
                f"→ Track has mainly {'right' if 'Left' in hot_lbl else 'left'} corners\n"
                "→ Ride height or camber is asymmetrical\n"
                "→ If caused by track layout, this is normal and needs no special adjustment"
            ),
            metric={"axle": axle_label, "diff_c": round(diff, 1), "hot_wheel": hot_lbl, "hot_avg": round(hot_avg, 1)},
        ))

    # ── 3. Front/Rear Axle Temp Imbalance ────────────────────────────────────────────
    front_avg = _safe_avg([
        (f.tire_temp.fl + f.tire_temp.fr) / 2 for f in warm_frames
    ])
    rear_avg = _safe_avg([
        (f.tire_temp.rl + f.tire_temp.rr) / 2 for f in warm_frames
    ])
    fa_diff = front_avg - rear_avg

    if abs(fa_diff) > FRONT_REAR_TEMP_DIFF:
        hot_axle  = "Front Axle" if fa_diff > 0 else "Rear Axle"
        cool_axle = "Rear Axle" if fa_diff > 0 else "Front Axle"
        hot_val   = front_avg if fa_diff > 0 else rear_avg
        cool_val  = rear_avg  if fa_diff > 0 else front_avg

        if fa_diff > 0:
            cause = "Braking force concentrated on front, or front springs too soft (heavy load on turn-in)"
            fix   = "→ Check if brake bias is too far forward\n→ Slightly stiffen front ARB"
        else:
            cause = "Typical of high-power RWD, or rear springs too soft"
            fix   = "→ Reduce diff accel lock slightly (reduce wheelspin heat)\n→ Slightly stiffen rear springs"

        issues.append(HandlingIssue(
            severity="warning", category="tire_balance", phase="general",
            message=f"F/R temp imbalance ({hot_axle} {hot_val:.0f}°C vs {cool_axle} {cool_val:.0f}°C, diff {abs(fa_diff):.0f}°C)",
            suggestion=f"F/R temp diff {abs(fa_diff):.0f}°C ({hot_axle} hotter)\nCause: {cause}\n{fix}",
            metric={"front_avg_c": round(front_avg, 1), "rear_avg_c": round(rear_avg, 1), "diff_c": round(abs(fa_diff), 1)},
        ))

    return issues


def _detect_suspension(
    active: list["TelemetryData"],
) -> list[HandlingIssue]:
    """Suspension travel: Bottoming out, asymmetry"""
    issues: list[HandlingIssue] = []
    n = len(active)
    if n == 0:
        return issues

    wheel_pairs = [
        ("fl", "fr", "Front Axle"),
        ("rl", "rr", "Rear Axle"),
    ]
    all_wheels = [("fl", "Front Left"), ("fr", "Front Right"), ("rl", "Rear Left"), ("rr", "Rear Right")]

    # ── Single Wheel Limits ─────────────────────────────────────────────────────
    for attr, label in all_wheels:
        travels = [getattr(f.suspension_travel, attr) for f in active]
        bot = sum(1 for t in travels if t < SUSP_LOW)
        top = sum(1 for t in travels if t > SUSP_HIGH)
        bot_r = _pct(bot, n)
        top_r = _pct(top, n)

        if bot_r > SUSP_LOW_RATIO:
            sev = "critical" if bot_r > 0.15 else "warning"
            issues.append(HandlingIssue(
                severity=sev, category="suspension", phase="cornering",
                message=f"{label} suspension frequently bottoming out ({bot_r:.0%} time < 10% travel)",
                suggestion=(
                    f"{label} suspension at compression limit for {bot_r:.0%} of time\n"
                    "→ Priority: Raise ride height on this side by 3~5mm\n"
                    "→ Secondary: Stiffen spring rate on this wheel by 5~8%\n"
                    "→ Avoid: Lowering car too much for looks at the cost of travel"
                ),
                metric={"bottom_ratio": round(bot_r, 3), "wheel": attr},
            ))

        if top_r > SUSP_HIGH_RATIO:
            issues.append(HandlingIssue(
                severity="info", category="suspension", phase="general",
                message=f"{label} suspension frequently topping out ({top_r:.0%} time > 90% travel)",
                suggestion=(
                    f"{label} suspension at extension limit for {top_r:.0%} of time, tire may lift\n"
                    "→ Lower ride height on this side slightly\n"
                    "→ Or soften springs (increase travel margin)"
                ),
                metric={"top_ratio": round(top_r, 3), "wheel": attr},
            ))

    # ── Coaxial L/R Asymmetry ───────────────────────────────────────────────
    for l_attr, r_attr, axle_label in wheel_pairs:
        l_avgs = [getattr(f.suspension_travel, l_attr) for f in active]
        r_avgs = [getattr(f.suspension_travel, r_attr) for f in active]
        diff   = abs(_safe_avg(l_avgs) - _safe_avg(r_avgs))

        if diff > SUSP_ASYM_DIFF:
            issues.append(HandlingIssue(
                severity="info", category="suspension", phase="general",
                message=f"{axle_label} L/R suspension travel asymmetric (avg diff {diff:.0%})",
                suggestion=(
                    f"{axle_label} L/R suspension avg travel diff {diff:.0%}\n"
                    "If track is not cambered, it could be:\n"
                    "→ Ride height is asymmetric (check game settings)\n"
                    "→ Track has predominantly one-sided corners (normal)"
                ),
                metric={"axle": axle_label, "avg_diff": round(diff, 3)},
            ))

    return issues


def _detect_high_speed_instability(
    active: list["TelemetryData"],
) -> HandlingIssue | None:
    """High speed instability: Yaw rate oscillation when v > 180km/h"""
    hs_frames = [f for f in active if f.speed_ms > HIGH_SPEED_MS]
    if len(hs_frames) < 20:
        return None

    yaw_rates = [abs(f.angular_velocity_z) for f in hs_frames]
    avg_yaw   = _safe_avg(yaw_rates)
    max_yaw   = _safe_max(yaw_rates)

    # Yaw rate should be relatively stable at high speeds; large oscillation means instability
    try:
        yaw_std = statistics.stdev(yaw_rates)
    except statistics.StatisticsError:
        return None

    if yaw_std < YAW_OSCILLATION_WARN:
        return None

    avg_speed_kmh = _safe_avg([f.speed_kmh for f in hs_frames])

    return HandlingIssue(
        severity="warning", category="high_speed", phase="general",
        message=f"High speed instability (avg speed {avg_speed_kmh:.0f} km/h, yaw rate std dev {yaw_std:.3f} rad/s)",
        suggestion=(
            f"Significant yaw rate oscillation (σ={yaw_std:.3f}) at {avg_speed_kmh:.0f} km/h\n"
            "→ Stiffen front springs by 5~8% (enhance high-speed front stability)\n"
            "→ Lower ride height slightly (lower center of gravity)\n"
            "→ Increase rear toe-in by 0.1~0.2° (stabilize straight line driving)\n"
            "→ Check if F/R ARB are stiff enough (reduce roll-induced steering)"
        ),
        metric={
            "high_speed_frames": len(hs_frames),
            "avg_speed_kmh": round(avg_speed_kmh, 1),
            "yaw_rate_std": round(yaw_std, 4),
            "yaw_rate_avg": round(avg_yaw, 4),
            "yaw_rate_max": round(max_yaw, 4),
        },
    )


# ── Main Entry ───────────────────────────────────────────────────────────

def analyze_telemetry(frames: list["TelemetryData"]) -> HandlingReport:
    """
    Full handling analysis: filter paused frames → classify phases → run detectors → score → report
    """
    if not frames:
        return HandlingReport(
            issues=[], overall_score=100,
            summary="No telemetry data, please drive normally in-game before analysis",
        )

    # ── Step 1: Filter paused/low-speed frames ──────────────────────────────────────
    active, paused_count = _filter_paused(frames)

    if not active:
        return HandlingReport(
            issues=[HandlingIssue(
                severity="info", category="general", phase="general",
                message=f"All {len(frames)} frames are paused/low-speed (filtered)",
                suggestion="Please drive normally in-game (speed > 18 km/h) then analyze again",
                metric={"total_frames": len(frames), "paused_filtered": paused_count},
            )],
            overall_score=100,
            summary="Game paused or car stationary, no valid driving data",
            phase_breakdown=PhaseBreakdown(paused_filtered=paused_count),
        )

    # ── Step 2: Driving Phase Classification ─────────────────────────────────────────
    phase_pairs             = [(f, _classify_phase(f)) for f in active]
    cornering_frames        = [f for f, p in phase_pairs if p == "cornering"]
    braking_frames          = [f for f, p in phase_pairs if p == "braking"]
    acceleration_frames     = [f for f, p in phase_pairs if p == "acceleration"]
    neutral_frames          = [f for f, p in phase_pairs if p == "neutral"]


    pb = PhaseBreakdown(
        total=len(active),
        cornering=len(cornering_frames),
        braking=len(braking_frames),
        acceleration=len(acceleration_frames),
        neutral=len(neutral_frames),
        paused_filtered=paused_count,
    )

    # ── Step 3: Run Detectors ─────────────────────────────────────────────
    issues: list[HandlingIssue] = []
    penalty = 0

    # Understeer / Oversteer (cornering frames only)
    if (us := _detect_understeer(cornering_frames)):
        issues.append(us)
        penalty += int(us.metric.get("understeer_ratio", 0) * 45)

    if (os_ := _detect_oversteer(cornering_frames)):
        issues.append(os_)
        penalty += int(os_.metric.get("oversteer_ratio", 0) * 45)

    # Longitudinal slip/lockup
    for slip_issue in _detect_longitudinal_slip(acceleration_frames, braking_frames):
        issues.append(slip_issue)
        penalty += 12 if slip_issue.severity == "warning" else 22

    # Tire temperature
    for temp_issue in _detect_tire_temperature(active):
        issues.append(temp_issue)
        penalty += 8 if temp_issue.severity == "warning" else 18

    # Suspension travel
    for susp_issue in _detect_suspension(active):
        issues.append(susp_issue)
        penalty += {"info": 3, "warning": 10, "critical": 20}.get(susp_issue.severity, 5)

    # High speed instability
    if (hs := _detect_high_speed_instability(active)):
        issues.append(hs)
        penalty += 15

    # ── Step 4: Scoring and Summary ───────────────────────────────────────────
    score = max(0, 100 - penalty)

    crit_count = sum(1 for i in issues if i.severity == "critical")
    warn_count = sum(1 for i in issues if i.severity == "warning")

    if not issues:
        summary = f"Good vehicle behavior ({len(active)} active frames, {paused_count} paused frames filtered)"
    elif score >= 80:
        summary = f"Overall good performance, {warn_count} minor issues can be optimized"
    elif score >= 55:
        summary = f"Detected {warn_count} warnings{' and ' + str(crit_count) + ' critical issues' if crit_count else ''}, recommend tuning adjustments"
    elif score >= 30:
        summary = f"{crit_count} critical issues need priority handling, systemic tuning required"
    else:
        summary = "Poor handling behavior, recommend systematic tuning starting from ARB and springs"

    if paused_count > 0:
        summary += f" (Filtered {paused_count} paused frames)"

    return HandlingReport(
        issues=sorted(issues, key=lambda i: {"critical": 0, "warning": 1, "info": 2}[i.severity]),
        overall_score=score,
        summary=summary,
        phase_breakdown=pb,
    )


# ── Utility: Structured Diagnosis Summary (for MCP get_handling_diagnosis) ──────

def build_structured_diagnosis(report: HandlingReport) -> dict:
    """
    Converts HandlingReport to a structured diagnosis dictionary,
    easy for AI to reference numbers for precise suggestions.
    """
    issues_by_cat: dict[str, list] = {}
    for issue in report.issues:
        issues_by_cat.setdefault(issue.category, []).append(issue)

    def _first_metric(cat: str) -> dict:
        return issues_by_cat[cat][0].metric if cat in issues_by_cat else {}

    def _first_sev(cat: str) -> str | None:
        return issues_by_cat[cat][0].severity if cat in issues_by_cat else None

    # Top 3 suggestions (sorted by severity)
    top_recs = [i.suggestion.split("\n")[0] for i in report.issues[:3]]

    pb = report.phase_breakdown
    return {
        "overall_score": report.overall_score,
        "summary": report.summary,
        "phase_breakdown": {

            "total_active_frames": pb.total,
            "cornering": pb.cornering,
            "braking": pb.braking,
            "acceleration": pb.acceleration,
            "paused_filtered": pb.paused_filtered,
        },
        "understeer": {
            "detected": "understeer" in issues_by_cat,
            **_first_metric("understeer"),
            "severity": _first_sev("understeer"),
        },
        "oversteer": {
            "detected": "oversteer" in issues_by_cat,
            **_first_metric("oversteer"),
            "severity": _first_sev("oversteer"),
        },
        "wheelspin": {
            "detected": any(
                i.phase == "acceleration" for i in issues_by_cat.get("tire_slip", [])
            ),
            **next(
                (i.metric for i in issues_by_cat.get("tire_slip", []) if i.phase == "acceleration"),
                {},
            ),
        },
        "lockup": {
            "detected": any(
                i.phase == "braking" for i in issues_by_cat.get("tire_slip", [])
            ),
            **next(
                (i.metric for i in issues_by_cat.get("tire_slip", []) if i.phase == "braking"),
                {},
            ),
        },
        "tire_heat": {
            "issues": [
                {"wheel": i.metric.get("wheel"), "avg_c": i.metric.get("avg_temp"),
                 "max_c": i.metric.get("max_temp"), "severity": i.severity}
                for i in issues_by_cat.get("tire_heat", [])
            ],
        },
        "tire_balance": {
            "issues": [i.metric for i in issues_by_cat.get("tire_balance", [])],
        },
        "suspension": {
            "bottoming": [
                i.metric.get("wheel") for i in report.issues
                if i.category == "suspension" and "bottom" in i.metric
            ],
            "topping": [
                i.metric.get("wheel") for i in report.issues
                if i.category == "suspension" and "top" in i.metric
            ],
        },
        "high_speed_instability": {
            "detected": "high_speed" in issues_by_cat,
            **_first_metric("high_speed"),
        },
        "top_recommendations": top_recs,
        "all_issues_count": len(report.issues),
    }


# ── Self-test (Run directly via python src/tuning/analyzer.py) ────────────────────

if __name__ == "__main__":
    import json
    from dataclasses import dataclass as dc

    # Mock TelemetryData with simplest structure
    @dc
    class MockWheel:
        fl: float = 0.0; fr: float = 0.0; rl: float = 0.0; rr: float = 0.0
        def front_avg(self): return (self.fl + self.fr) / 2
        def rear_avg(self):  return (self.rl + self.rr) / 2

    @dc
    class MockFrame:
        is_race_on: int = 1
        timestamp_ms: int = 1000
        speed_ms: float = 30.0
        speed_kmh: float = 108.0
        accel: int = 0
        brake: int = 0
        g_force_lateral: float = 0.5
        g_force_longitudinal: float = 0.0
        angular_velocity_z: float = 0.02
        tire_slip_angle: MockWheel = None
        tire_slip_ratio: MockWheel = None
        tire_temp: MockWheel = None
        suspension_travel: MockWheel = None
        def __post_init__(self):
            if self.tire_slip_angle is None:
                self.tire_slip_angle = MockWheel(fl=0.18, fr=0.18, rl=0.10, rr=0.10)
            if self.tire_slip_ratio is None:
                self.tire_slip_ratio = MockWheel()
            if self.tire_temp is None:
                self.tire_temp = MockWheel(fl=95.0, fr=92.0, rl=75.0, rr=73.0)
            if self.suspension_travel is None:
                self.suspension_travel = MockWheel(fl=0.50, fr=0.50, rl=0.50, rr=0.50)

    # Mock: 60 normal cornering frames + 10 paused frames
    frames = []
    for i in range(60):
        f = MockFrame(timestamp_ms=1000 + i * 16)
        frames.append(f)
    # Add paused frames
    for i in range(10):
        frames.append(MockFrame(is_race_on=0, timestamp_ms=2000))

    report = analyze_telemetry(frames)
    diag   = build_structured_diagnosis(report)
    print(json.dumps(diag, ensure_ascii=False, indent=2))
    print(f"\\nOverall Score: {report.overall_score} | Paused Filtered: {report.phase_breakdown.paused_filtered} frames")
