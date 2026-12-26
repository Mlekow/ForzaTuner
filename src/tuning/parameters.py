"""Single-slider measurements for manual FH6 A/B/A trials.

The limits and increments are input checks in the units below. Actual slider
limits and parts availability depend on the build. A height is an absolute
in-game reading in inches, distinct from the calculator's default offset.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

_DRIVES = ("FWD", "RWD", "AWD")


@dataclass(frozen=True)
class _Slider:
    key: str
    name: str
    name_zh: str
    unit: str
    low: float
    high: float
    step: float
    drives: tuple[str, ...] = _DRIVES

    def record(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "name_zh": self.name_zh,
            "unit": self.unit,
            "min": self.low,
            "max": self.high,
            "step": self.step,
            "drives": list(self.drives),
        }


def _axles(key, name, name_zh, unit, low, high, step, *, driven=False):
    for axle, prefix, drive in (("front", "前", "FWD"), ("rear", "后", "RWD")):
        yield _Slider(
            f"{key}_{axle}",
            f"{axle.title()} {name}",
            prefix + name_zh,
            unit,
            low,
            high,
            step,
            (drive, "AWD") if driven else _DRIVES,
        )


_SLIDERS = (
    *_axles("arb", "anti-roll bar", "防倾杆", "game", 1, 65, 0.01),
    *_axles("diff_accel", "acceleration lock", "轴差速器加速锁止", "%", 0, 100, 1, driven=True),
    *_axles("diff_decel", "deceleration lock", "轴差速器减速锁止", "%", 0, 100, 1, driven=True),
    _Slider("center_rear", "Center split to rear", "中央差速器后轴分配", "%", 0, 100, 1, ("AWD",)),
    _Slider("brake_front", "Front brake force share", "前轴制动力占比", "%", 0, 100, 1),
    _Slider("brake_pressure", "Brake pressure", "制动压力", "%", 0, 200, 1),
    *_axles("pressure", "tire pressure", "轮胎压", "psi", 10, 60, 0.1),
    *_axles("camber", "camber", "轮外倾角", "°", -5, 5, 0.1),
    *_axles("toe", "toe", "轮前束角", "°", -5, 5, 0.1),
    _Slider("caster", "Front caster", "前轮主销后倾角", "°", 0, 7, 0.1),
    *_axles("spring", "spring rate", "弹簧刚度", "lb/in", 0.1, 5000, 0.1),
    *_axles("height", "ride height", "车高", "in", 0.1, 60, 0.1),
    *_axles("rebound", "rebound damping", "回弹阻尼", "game", 1, 20, 0.1),
    *_axles("bump", "bump damping", "压缩阻尼", "game", 1, 20, 0.1),
    *_axles("aero", "downforce", "轴下压力", "lb", 0, 10000, 1),
    _Slider("final_drive", "Final drive", "终传比", "ratio", 0.01, 20, 0.01),
    *(
        _Slider(f"gear_{i}", f"Gear {i} ratio", f"{i} 挡齿比", "ratio", 0.01, 20, 0.01)
        for i in range(1, 11)
    ),
)
_BY_KEY = {s.key: s for s in _SLIDERS}


def catalog(drivetrain: str | None = None) -> list[dict]:
    """Return independently editable records, optionally filtered by driven axles."""
    if drivetrain is not None and drivetrain not in _DRIVES:
        raise ValueError("Unknown drivetrain")
    return [s.record() for s in _SLIDERS if drivetrain is None or drivetrain in s.drives]


def validate_change(
    parameter: str, before: float, after: float, restored: float, drivetrain: str
) -> dict:
    """Validate the three game readings and return the matched slider metadata."""
    if not isinstance(parameter, str) or parameter not in _BY_KEY:
        raise ValueError("Unknown tuning parameter")
    slider = _BY_KEY[parameter]
    if drivetrain not in slider.drives:
        raise ValueError("Parameter unavailable for this drivetrain")
    increment = Decimal(str(slider.step))
    for value in (before, after, restored):
        if type(value) not in (int, float) or not slider.low <= value <= slider.high:
            raise ValueError(f"Expected a finite reading in [{slider.low}, {slider.high}] {slider.unit}")
        # Compare typed decimals exactly. Never round the driver's A₂ to make it match A.
        if Decimal(str(value)) % increment:
            raise ValueError(f"Use increments of {slider.step} {slider.unit}")
    if before == after:
        raise ValueError("B must change the selected slider")
    if restored != before:
        raise ValueError("The restored value must equal A")
    return slider.record()
