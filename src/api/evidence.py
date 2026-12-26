"""Validate compact local review summaries. Never accept a caller's tuning step."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from src.tuning.dynamics import WINDOW_MS, explain, response_state

Bias = Literal["front", "rear", "both", "none", "mixed"]


class Means(BaseModel):
    speed_kmh: FiniteFloat = Field(gt=0, le=2000)
    steer_pct: FiniteFloat = Field(ge=-100, le=100)
    yaw_dps: FiniteFloat = Field(gt=0)
    curvature: FiniteFloat = Field(gt=0)
    beta_deg: FiniteFloat = Field(ge=-90, le=90)
    lat_g: FiniteFloat = Field(ge=0)


class Motion(BaseModel):
    axis: Bias
    before: Means | None
    after: Means | None
    reason: Literal["coverage", "quality", "slip", "motion"] | None
    max_residual_ms2: FiniteFloat | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def consistent_windows(self):
        if self.reason is None and (not self.before or not self.after or self.max_residual_ms2 is None):
            raise ValueError("Missing motion windows")
        return self


class WheelEvidence(BaseModel):
    inside: Literal["fl", "fr", "rl", "rr"]
    durations_ms: dict[str, Annotated[int, Field(ge=0, le=WINDOW_MS)]] = Field(max_length=18)

    @model_validator(mode="after")
    def channels(self):
        names = {
            "power",
            "braking",
            "inner",
            "both",
            "brake_slip",
            "long_slip",
            "other_slip",
            "wheel_speed",
            "shift",
        }
        names.update(f"{w}_{k}" for w in ("fl", "fr", "rl", "rr") for k in ("compressed", "extended"))
        if self.durations_ms.keys() != names:
            raise ValueError("Unexpected wheel evidence channels")
        return self


class Dynamics(BaseModel):
    motion: Motion
    wheels: WheelEvidence | None
    power_slip_ms: (
        dict[
            Literal["front_inner", "front_both", "rear_inner", "rear_both"],
            Annotated[int, Field(ge=0, le=60000)],
        ]
        | None
    ) = None


def restore_evidence(corner: dict, drivetrain: str):
    """Re-evaluate decisions from measurements. Legacy pins keep their raw deltas."""
    data = corner.get("dynamics")
    if not data:
        return
    axis = corner.get("bias")
    m = data["motion"]
    e = corner.get("event")
    w = data["wheels"]
    if axis != m["axis"] or axis not in ("front", "rear") or not e or e["axis"] != axis or not w:
        m.update(state="unavailable", reason="slip")
        data["wheels"] = None
    else:
        w["driven"] = drivetrain in (("FWD", "AWD") if axis == "front" else ("RWD", "AWD"))
        if m["reason"] is not None:
            m["state"] = "unavailable"
        elif (
            not corner["complete"]
            or not corner["clean"]
            or e["preexisting"]
            or min(e["offset_ms"], corner["duration_ms"] - e["offset_ms"]) < WINDOW_MS
            or m["before"]["steer_pct"] < 5
            or abs(m["after"]["speed_kmh"] / m["before"]["speed_kmh"] - 1) > 0.12
        ):
            m.update(state="unavailable", reason="quality")
        else:
            m["state"] = response_state(m["before"], m["after"], axis)
    explain(corner, data)
