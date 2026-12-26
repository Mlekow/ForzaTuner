"""Guided single-slider validation using two local raw recordings.

The first file supplies the pre-test A/A noise and spatial gates. The second
contains immutable, monotonic phase marks recorded *before* each pass.
"""

import json
from bisect import bisect_right
from datetime import datetime
from functools import lru_cache
from hashlib import sha256
from itertools import pairwise
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from src.api import recordings as rec
from src.db import baselines, guided
from src.tuning.effects import ARMS, fingerprint
from src.tuning.parameters import validate_change
from src.tuning.replay import open_replay
from src.tuning.validation import analyze_aba
from src.tuning.validation_source import validation_visits

router = APIRouter(prefix="/api/recordings")
MAX_STAGES = 300


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Start(StrictRequest):
    target: int = Field(ge=0)
    parameter: str = Field(min_length=1, max_length=48)
    before: float
    after: float
    confirmed: bool
    require_recommendation: bool = False


class Advance(StrictRequest):
    expected: int = Field(ge=1, lt=MAX_STAGES)
    value: float


class Marker(StrictRequest):
    arm: Literal["a", "b", "restored"]
    ns: int = Field(ge=0)
    value: float


class Plan(StrictRequest):
    baseline_id: str = Field(pattern="^[a-f0-9]{32}$")
    target: int = Field(ge=0)
    parameter: str
    before: float
    after: float
    profile: str
    reference: str = Field(pattern="^[a-f0-9]{64}$")
    markers: list[Marker] = Field(min_length=1, max_length=MAX_STAGES)


class Review(StrictRequest):
    confirmed: bool = False


class Note(Review):
    visit_id: str = Field(min_length=1, max_length=80)
    label: rec.Annotation | None


def _baseline(replay, target):
    report, rows = rec.aa_evidence(replay, rec.AARequest(target=target, confirmed=True))
    # Reuse the exact dominant A/A pattern (including the proposed test).
    first = report["diagnosis"]["anchor_pass"]
    anchor = rows[first - 1]["run"] if first else None
    return {**report, "anchor": anchor}, rows


def _signature(aa, rows):
    # Bind the pre-trial population, labels, observed variation and diagnosis.
    # A subsequent exclusion cannot lower the bar after seeing B.
    data = {k: aa[k] for k in ("recording_id", "target_index", "diagnosis", "metrics", "ready")}
    data["selection"] = [
        [
            v["visit_id"],
            v["label"],
            v["status"],
            v["reasons"],
            fingerprint(row["run"]["corner"]) if row["run"] else None,
        ]
        for v, row in zip(aa["visits"], rows, strict=True)
    ]
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


@router.post("/{recording_id}/aba/start")
def start_trial(recording_id: str, request: Start):
    with rec._evidence_lock, rec._actions, rec._errors():
        if not request.confirmed:
            raise ValueError("Verify the unchanged A/A setup first")
        if rec.recorder.status()["active"]:
            raise RuntimeError("A recording is already active")
        replay = open_replay(rec.recorder, recording_id)
        report, rows = _baseline(replay, request.target)
        if not report["ready"] or not report["anchor"] or report["metrics"]["gate_ms"]["n"] < 5:
            raise RuntimeError("Recheck A/A readiness before recording a trial")
        validate_change(
            request.parameter, request.before, request.after, request.before, report["car"]["drivetrain"]
        )
        profile = baselines.status()["label"]
        if report["recorded_profile"] not in (None, profile) or rec.profiles(rows) - {profile}:
            raise RuntimeError("Select the original A/A car profile")
        plan = Plan(
            baseline_id=recording_id,
            target=request.target,
            profile=profile,
            reference=_signature(report, rows),
            parameter=request.parameter,
            before=request.before,
            after=request.after,
            markers=[Marker(ns=0, arm="a", value=request.before)],
        )
        return guided.start(
            rec.recorder, plan.model_dump(), report, rows, request.require_recommendation
        )


@router.post("/{recording_id}/aba/next")
def next_stage(recording_id: str, request: Advance):
    with rec._actions, rec._errors():
        state = rec.recorder.status()
        if state["id"] != recording_id or not state["active"] or not state.get("validation"):
            raise RuntimeError("No matching active validation")
        plan = Plan.model_validate(state["validation"])
        if baselines.status()["label"] != plan.profile:
            raise RuntimeError("Car profile changed")
        if len(plan.markers) != request.expected:
            raise RuntimeError("Validation stage changed")
        arm = ARMS[request.expected % 3]
        if request.value != (plan.after if arm == "b" else plan.before):
            raise ValueError("Confirm the actual game reading before entering this stage")
        return rec.recorder.mark_stage(recording_id, request.expected, arm, request.value)


@lru_cache(maxsize=2)
def _discover(base, target, trial):
    return validation_visits(base, target, trial)


def _assign(plan, rows):
    # Preserve each stage even if the driver missed a turn or crossed twice.
    # Count mismatches block inference. Never shift the next A into an empty slot.
    marks = plan.markers
    times = [m.ns for m in marks]
    if times[0] != 0 or any(a >= b for a, b in pairwise(times)):
        raise ValueError("Non-monotonic stage markers")
    issues = []
    buckets = [[] for _ in marks]
    for row in rows:
        i = bisect_right(times, row["arrival_ns"]) - 1
        if i < 0 or i != bisect_right(times, row["end_ns"]) - 1:
            row["reasons"].append("marker")
            issues.append("marker")
        buckets[max(0, i)].append(row)
    stages = []
    evidence = []
    for i, (mark, bucket) in enumerate(zip(marks, buckets, strict=True)):
        if mark.arm != ARMS[i % 3] or mark.value != (plan.after if mark.arm == "b" else plan.before):
            issues.append("phase")
        stages.append({**mark.model_dump(), "no": i + 1, "count": len(bucket)})
        if len(bucket) != 1:
            issues.append("counts")
        if not bucket:
            evidence.append({"phase": mark.arm, "run": None, "visit_id": None, "reasons": ["counts"]})
            continue
        row = bucket[0]
        if len(bucket) > 1:
            row["reasons"].append("counts")
        row["phase"] = mark.arm
        evidence.append(row)
    return evidence, stages, buckets, issues


def _provenance(base, trial, original, rows, profile):
    start = datetime.fromisoformat(base.info["started_at"])
    elapsed = (datetime.fromisoformat(trial.info["started_at"]) - start).total_seconds() * 1000
    if elapsed <= base.info["duration_ms"]:
        yield "chronology"
    if base.info.get("profile") not in (None, profile) or rec.profiles(original + rows) - {profile}:
        yield "profile_mismatch"
    # Stopping a recording need not reset the live run ID. Compare game
    # intervals for shared runs, and reject copied evidence under a new ID.
    ends = {s.run_id: s.end_ms for s in base.segments}
    if any(s.run_id in ends and s.start_ms <= ends[s.run_id] for s in trial.segments):
        yield "overlap"
    seen = {fingerprint(v["run"]["corner"]) for v in original if v["run"]}
    for row in rows:
        if row["run"]:
            stamp = fingerprint(row["run"]["corner"])
            if stamp in seen:
                yield "duplicate"
                return
            seen.add(stamp)


def _review(recording_id, request):
    trial = open_replay(rec.recorder, recording_id)
    plan = Plan.model_validate(trial.info.get("validation"))
    if plan.baseline_id == recording_id:
        raise ValueError("Use a separate A/A recording")
    base = open_replay(rec.recorder, plan.baseline_id)
    aa, original = _baseline(base, plan.target)
    slider = validate_change(
        plan.parameter, plan.before, plan.after, plan.before, aa["car"]["drivetrain"]
    )
    integrity, quality = rec.capture_quality(trial)
    with rec._scan_lock:
        cached = _discover(base, plan.target, trial)
    edit = None
    if isinstance(request, Note):
        edit = rec.LabelRequest(target=plan.target, visit_id=request.visit_id, label=request.label)
    rows = rec.annotated_visits(trial, cached, f"{base.id}.{plan.target}", edit)
    evidence, stages, buckets, issues = _assign(plan, rows)
    if _signature(aa, original) != plan.reference:
        issues.append("baseline_changed")
    issues.extend(_provenance(base, trial, original, rows, plan.profile))
    # Restoration is a recorded reading, not a value copied from the plan.
    restored = plan.markers[-1].value if plan.markers[-1].arm == "restored" else None
    if restored != plan.before:
        issues.append("incomplete")
    if plan.markers[-1].ns > trial.info["elapsed_ms"] * 1_000_000:
        issues.append("marker")
    setting = {
        "parameter": plan.parameter,
        "before": plan.before,
        "after": plan.after,
        "restored": restored,
    }
    result = analyze_aba(
        aa,
        evidence,
        setting=setting if restored == plan.before else None,
        confirmed=request.confirmed,
        integrity=integrity,
        issues=issues,
    )
    if "baseline_changed" in issues:
        # Never present a post-trial recalibration as the original decision threshold.
        result.update(noise={}, minimum_pp=None, axis=None)
        for group in result["groups"]:
            group["required_pp"] = None
    rec.describe_visits(result, evidence)
    # Make all passes available for audit, including extras in ambiguous stages.
    for stage, bucket in zip(stages, buckets, strict=True):
        stage["passages"] = [
            {
                k: v.get(k)
                for k in (
                    "index",
                    "segment",
                    "offset_ms",
                    "arrival_ns",
                    "end_ns",
                    "gate_start_ns",
                    "gate_end_ns",
                    "visit_id",
                    "reasons",
                    "label",
                )
            }
            for v in bucket
        ]
    result["library"] = guided.sync(trial, plan.model_dump(), aa, original, evidence, slider, result)
    return JSONResponse(
        {
            **result,
            "schema": "forzatuner-aba-v1",
            "recording_id": recording_id,
            "setting": setting,
            "reference": plan.reference,
            "stages": stages,
            "observed": len(rows),
            "capture": quality,
            "slider": slider,
            "baseline": {
                key: aa[key]
                for key in (
                    "recording_id",
                    "target_index",
                    "direction",
                    "car",
                    "qualified",
                    "count",
                    "ready",
                    "blockers",
                    "diagnosis",
                )
            },
        }
    )


@router.post("/{recording_id}/aba")
def review_trial(recording_id: str, request: Review):
    with rec._evidence_lock, rec._errors():
        return _review(recording_id, request)


@router.post("/{recording_id}/aba/label")
def annotate_trial(recording_id: str, request: Note):
    with rec._evidence_lock, rec._errors():
        return _review(recording_id, request)
