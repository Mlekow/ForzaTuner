"""
Tuning the calculation engine
Based on community-validated physics formulas,Calculate Forza Horizon 6 Basic values ​​for various adjustments
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field
from enum import IntEnum


class DrivetrainType(IntEnum):
    FWD = 0
    RWD = 1
    AWD = 2


class TuningMode(str):
    TRACK = "track"
    DRIFT = "drift"
    DRAG = "drag"
    RALLY = "rally"
    STREET = "street"


# Target natural frequencies (Hz) for different purposes
FREQUENCY_PRESETS: dict[str, tuple[float, float]] = {
    # (front axle Hz, rear axle Hz)
    TuningMode.TRACK:  (2.8, 3.0),
    TuningMode.DRIFT:  (3.2, 2.6),  # Soft at the back and hard at the front, easy to flick the tail
    TuningMode.DRAG:   (2.2, 3.5),  # Soft squatting in the front, hard grip in the rear
    TuningMode.RALLY:  (2.0, 2.2),  # Overall soft and absorbs bumps
    TuningMode.STREET: (2.4, 2.6),
}


@dataclass
class CarSpecs:
    """Vehicle basic specifications (Adjustment calculation input)"""
    weight_lbs: float          # Curb weight (lbs)
    weight_dist_front: float   # Front axle weight ratio (0.0~1.0)
    power_hp: float            # Horsepower (HP)
    drivetrain: int            # DrivetrainType
    mode: str = TuningMode.TRACK

    @property
    def weight_dist_rear(self) -> float:
        return 1.0 - self.weight_dist_front

    @property
    def front_weight(self) -> float:
        return self.weight_lbs * self.weight_dist_front

    @property
    def rear_weight(self) -> float:
        return self.weight_lbs * self.weight_dist_rear


@dataclass
class TuneResult:
    """Complete tuning suggestion results"""
    # Spring (lb/in)
    spring_front: float = 0.0
    spring_rear: float = 0.0

    # Shock Absorber - Rebound
    rebound_front: float = 0.0
    rebound_rear: float = 0.0
    # Shock Absorber - Compression
    bump_front: float = 0.0
    bump_rear: float = 0.0

    # Anti-roll bar (1.0~65.0 Forza standard)
    arb_front: float = 0.0
    arb_rear: float = 0.0

    # Body height (mm, relative to game default)
    ride_height_front: float = 0.0
    ride_height_rear: float = 0.0

    # Positioning angle (degrees)
    camber_front: float = 0.0
    camber_rear: float = 0.0
    toe_front: float = 0.0
    toe_rear: float = 0.0

    # Differential lock rate (%)
    diff_accel: float = 0.0
    diff_decel: float = 0.0

    # Source specification
    specs: CarSpecs | None = None
    mode: str = TuningMode.TRACK
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "suspension": {
                "spring_front_lbin": round(self.spring_front, 1),
                "spring_rear_lbin": round(self.spring_rear, 1),
                "rebound_front": round(self.rebound_front, 1),
                "rebound_rear": round(self.rebound_rear, 1),
                "bump_front": round(self.bump_front, 1),
                "bump_rear": round(self.bump_rear, 1),
                "arb_front": round(self.arb_front, 1),
                "arb_rear": round(self.arb_rear, 1),
                "ride_height_front_mm": round(self.ride_height_front, 0),
                "ride_height_rear_mm": round(self.ride_height_rear, 0),
            },
            "alignment": {
                "camber_front": round(self.camber_front, 1),
                "camber_rear": round(self.camber_rear, 1),
                "toe_front": round(self.toe_front, 2),
                "toe_rear": round(self.toe_rear, 2),
            },
            "differential": {
                "accel_lock_pct": round(self.diff_accel, 0),
                "decel_lock_pct": round(self.diff_decel, 0),
            },
            "mode": self.mode,
            "notes": self.notes,
        }


def calc_spring_rate(
    weight_lbs: float,
    weight_dist_front: float,
    mode: str = TuningMode.TRACK,
) -> tuple[float, float]:
    """
    Spring stiffness calculation
    Formula: K = (Hz² × M) / 19.56
    K Unit: lb/in
    """
    freq_f, freq_r = FREQUENCY_PRESETS.get(mode, FREQUENCY_PRESETS[TuningMode.TRACK])
    front_w = weight_lbs * weight_dist_front
    rear_w = weight_lbs * (1.0 - weight_dist_front)
    spring_f = (freq_f ** 2 * front_w) / 19.56
    spring_r = (freq_r ** 2 * rear_w) / 19.56
    return spring_f, spring_r


def calc_dampers(
    weight_dist_front: float,
    spring_front: float,
    spring_rear: float,
) -> tuple[float, float, float, float]:
    """
    Shock Absorber Calculation (Rebound + compression)
    Rebound formula: Front = 19 * front% + 0.5 / Rear = 19 * rear% + 1.0
    compression = Rebound × 0.65
    Return: (front_rebound, rear_rebound, front_bump, rear_bump)
    """
    f_pct = weight_dist_front
    r_pct = 1.0 - weight_dist_front
    fr = 19.0 * f_pct + 0.5
    rr = 19.0 * r_pct + 1.0
    fb = fr * 0.65
    rb = rr * 0.65
    # Forza interface range is 1.0~20.0, clamp is required
    clamp = lambda v: max(1.0, min(20.0, v))
    return clamp(fr), clamp(rr), clamp(fb), clamp(rb)


def calc_arb(
    weight_dist_front: float,
    drivetrain: int,
    mode: str = TuningMode.TRACK,
) -> tuple[float, float]:
    """
    Anti-roll bar calculation (Forza Range 1.0~65.0)
    Baseline value:According to weight distribution ratio,Fine-tuning based on drive type
    """
    f_pct = weight_dist_front
    r_pct = 1.0 - weight_dist_front

    # Datum scaling to Forza range (medium stiffness ~30 datum points)
    base = 30.0
    arb_f = base * (f_pct / 0.5)  # Normalized to 50% center
    arb_r = base * (r_pct / 0.5)

    # Driver type correction
    if drivetrain == DrivetrainType.FWD:
        arb_f *= 0.85  # The front wheels of the front drive have already received the driving force, softening the front anti-roll
        arb_r *= 1.10
    elif drivetrain == DrivetrainType.RWD:
        arb_r *= 0.90  # The rear wheel of rear drive is easy to spin, so soften the rear anti-roll
    # AWD does not correct

    # Pattern correction
    if mode == TuningMode.DRIFT:
        arb_f *= 1.20
        arb_r *= 0.75
    elif mode == TuningMode.DRAG:
        arb_f *= 1.30
        arb_r *= 1.30

    clamp = lambda v: max(1.0, min(65.0, v))
    return clamp(arb_f), clamp(arb_r)


def calc_alignment(
    weight_dist_front: float,
    drivetrain: int,
    mode: str = TuningMode.TRACK,
) -> tuple[float, float, float, float]:
    """
    Positioning angle calculation
    Return: (camber_front, camber_rear, toe_front, toe_rear) unit:Spend
    """
    # Camber angle: Negative value improves cornering grip
    camber_f = -1.5
    camber_r = -1.0

    # Toe angle: positive = toe-in, negative = toe-out
    toe_f = 0.0   # Front wheels usually have zero toe angle
    toe_r = 0.1   # The rear wheels are slightly tucked in to improve linear stability.

    if mode == TuningMode.DRIFT:
        camber_f = -2.5
        camber_r = -1.5
        toe_f = -0.2   # The front wheels are bundled out to make cornering easier
        toe_r = 0.2
    elif mode == TuningMode.DRAG:
        camber_f = 0.0
        camber_r = 0.0
        toe_f = 0.0
        toe_r = 0.0
    elif mode == TuningMode.RALLY:
        camber_f = -1.0
        camber_r = -0.5

    return camber_f, camber_r, toe_f, toe_r


def calc_differential(
    drivetrain: int,
    power_hp: float,
    mode: str = TuningMode.TRACK,
) -> tuple[float, float]:
    """
    Differential lock rate (%)
    Return: (accel_lock, decel_lock)
    """
    if drivetrain == DrivetrainType.FWD:
        accel = 60.0
        decel = 0.0
    elif drivetrain == DrivetrainType.RWD:
        # The greater the horsepower, the higher the acceleration lock (to prevent wheel differential)
        accel = min(85.0, 50.0 + power_hp / 50.0)
        decel = 25.0
    else:  # AWD
        accel = 55.0
        decel = 20.0

    if mode == TuningMode.DRIFT and drivetrain == DrivetrainType.RWD:
        accel = 100.0
        decel = 0.0
    elif mode == TuningMode.DRAG:
        accel = 100.0
        decel = 0.0

    return accel, decel


def calculate_full_tune(specs: CarSpecs) -> TuneResult:
    """
    Calculation of complete basic tuning recommendations based on vehicle specifications
    """
    result = TuneResult(specs=specs, mode=specs.mode)
    notes = []

    # spring
    sf, sr = calc_spring_rate(
        specs.weight_lbs, specs.weight_dist_front, specs.mode
    )
    result.spring_front = sf
    result.spring_rear = sr

    # shock absorber
    rf, rr, bf, br = calc_dampers(specs.weight_dist_front, sf, sr)
    result.rebound_front = rf
    result.rebound_rear = rr
    result.bump_front = bf
    result.bump_rear = br

    # Anti-roll bar
    af, ar = calc_arb(specs.weight_dist_front, specs.drivetrain, specs.mode)
    result.arb_front = af
    result.arb_rear = ar

    # Vehicle height (median value in the game, players need to fine-tune themselves)
    result.ride_height_front = 0.0
    result.ride_height_rear = 0.0

    # Positioning angle
    cf, cr, tf, tr = calc_alignment(
        specs.weight_dist_front, specs.drivetrain, specs.mode
    )
    result.camber_front = cf
    result.camber_rear = cr
    result.toe_front = tf
    result.toe_rear = tr

    # Differential
    da, dd = calc_differential(specs.drivetrain, specs.power_hp, specs.mode)
    result.diff_accel = da
    result.diff_decel = dd

    # Automatically generate notes
    if specs.weight_dist_front > 0.60:
        notes.append("The front center of gravity is larger,It is recommended to soften the front springs and harden the rear anti-roll bars")
    if specs.weight_dist_front < 0.40:
        notes.append("rear center of gravity (Center/rear engine),Pay special attention to the problem of rear wheel overheating")
    if specs.power_hp > 700 and specs.drivetrain == DrivetrainType.RWD:
        notes.append("High-power rear-wheel drive vehicle,It is recommended to start with a lower differential acceleration lock rate.")
    if specs.mode == TuningMode.DRIFT:
        notes.append("Drift adjustment:The front anti-roll bar is stiff,The rear anti-roll bar is on the soft side;Helps control flick angle")

    notes.append("The above are basic reference values.It is recommended to use real-time suspension telemetry in-game for fine-tuning")
    result.notes = notes

    return result
