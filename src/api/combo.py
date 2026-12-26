"""Prospective multi-slider trials. The receiver supplies all timing and measurements."""

from datetime import datetime

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import Field

from src.api import recordings as rec
from src.api import track
from src.api.validation import Review, StrictRequest
from src.db import aa, baselines, combos
from src.tuning import combinations, factorial
from src.tuning.combo_context import baseline_exposed, context, exposed
from src.tuning.parameters import validate_change
from src.tuning.recommendations import DOSE
from src.tuning.replay import open_replay
from src.tuning.track_measure import extract_laps

router = APIRouter(prefix="/api")


class Change(StrictRequest):
    parameter: str = Field(min_length=1, max_length=48)
    before: float
    after: float


class Start(StrictRequest):
    lap: int = Field(ge=0)
    settings: list[Change] = Field(min_length=2, max_length=3)
    blocks: int = Field(default=3, ge=3, le=6)
    confirmed: bool
    require_recommendation: bool = False


class Advance(StrictRequest):
    expected: int = Field(ge=1, lt=54)
    value: list[float] = Field(min_length=2, max_length=3)


class Toggle(StrictRequest):
    enabled: bool


def _settings(changes, drive):
    if len({c.parameter for c in changes}) != len(changes):
        raise ValueError("Each slider must occur exactly once")
    result = []
    for c in sorted(changes, key=lambda x: x.parameter):
        record = validate_change(c.parameter, c.before, c.after, c.before, drive)
        result.append(
            {
                **c.model_dump(),
                **{k: record[k] for k in ("name", "name_zh", "unit")},
                "delta": round(c.after - c.before, 5),
            }
        )
    return result


def _readings(settings, arm):
    return [s["after" if arm & (1 << j) else "before"] for j, s in enumerate(settings)]


def _signature(base, entries, labels):
    # Include both the original population (even rejected slots) and the
    # full-lap controls. A later A/A edit must never lower the frozen threshold.
    return combos.signature(
        [base.info["started_at"], labels, [(e["lap"], e["row"], e["stamps"]) for e in entries]]
    )


def _supported(plan, settings):
    def key(items):
        return sorted(tuple(s[k] for k in DOSE) for s in items)

    return any(
        p["action"] in ("probe", "confirm") and key(p["settings"]) == key(settings)
        for p in plan["plans"]
    )


@router.post("/recordings/{recording_id}/combo/start")
def start(recording_id: str, request: Start):
    with track._analysis, rec._errors():
        if not request.confirmed:
            raise ValueError("Confirm current A readings and unchanged conditions")
        if rec.recorder.status()["active"]:
            raise RuntimeError("A recording is already active")
        base = track._base(recording_id)
        template, _ = track._select(base, track.Route(lap=request.lap))
        settings = _settings(request.settings, base.segments[template["segment"]].car["drivetrain"])
        experiment = {}
        report = track._review(base, track.Route(lap=request.lap, confirmed=True), experiment=experiment)
        prior = report["combo"]
        if not prior["baseline"]["ready"]:
            raise RuntimeError("Require repeatable A/A laps with valid corner measurements")
        if not baseline_exposed(experiment["entries"], prior["baseline"], settings):
            raise ValueError("The selected lap lacks the gear or pedal input for this test")
        if request.require_recommendation and not _supported(prior, settings):
            raise RuntimeError("Combination changed. Refresh the track report")
        plan = {
            "kind": "factorial",
            "baseline_id": base.id,
            "lap": request.lap,
            "settings": settings,
            "blocks": request.blocks,
            "profile": report["profile"],
            "schedule": factorial.schedule(len(settings), request.blocks),
            "markers": [{"arm": 0, "ns": 0, "value": _readings(settings, 0)}],
        }
        forecast = combinations.freeze(prior, settings)
        signature = _signature(base, experiment["entries"], experiment["labels"])
        with rec._evidence_lock, rec._actions:
            if (
                aa.labels(base.id) != experiment["labels"]
                or baselines.status()["label"] != plan["profile"]
            ):
                raise RuntimeError("Reference changed. Review the original baseline")
            return combos.start(
                rec.recorder, report["car"], plan, signature, forecast, experiment["version"]
            )


@router.post("/recordings/{recording_id}/combo/next")
def advance(recording_id: str, request: Advance):
    with rec._actions, rec._errors():
        state = rec.recorder.status()
        plan = state.get("validation") or {}
        if (
            not state["active"]
            or state["id"] != recording_id
            or plan.get("kind") != "factorial"
            or len(plan["markers"]) != request.expected
            or request.expected >= len(plan["schedule"])
        ):
            raise RuntimeError("No matching next stage")
        if baselines.status()["label"] != plan["profile"]:
            raise RuntimeError("Profile changed")
        arm = plan["schedule"][request.expected]
        if request.value != _readings(plan["settings"], arm):
            raise ValueError("Verify all slider readings before this stage")
        return combos.advance(rec.recorder, recording_id, plan, arm, request.value)


def _problems(base, trial, plan, entries, rows, labels, reference):
    if not rec.capture_quality(base)[0] or not rec.capture_quality(trial)[0]:
        yield "integrity"
    if base.info.get("profile") != plan["profile"] or not track._same_profile(entries, plan["profile"]):
        yield "profile_mismatch"
    if reference != _signature(base, entries, labels):
        yield "baseline_changed"
    start = datetime.fromisoformat(trial.info["started_at"])
    if (start - datetime.fromisoformat(base.info["started_at"])).total_seconds() * 1000 <= base.info[
        "duration_ms"
    ]:
        yield "chronology"
    ends = {s.run_id: s.end_ms for s in base.segments}
    if any(s.run_id in ends and s.start_ms <= ends[s.run_id] for s in trial.segments):
        yield "overlap"
    if any(not exposed(e["lap"], s["parameter"]) for e in rows for s in plan["settings"]):
        yield "unengaged"
    if plan["markers"][-1]["ns"] > trial.info["elapsed_ms"] * 1_000_000 or any(
        m["value"] != _readings(plan["settings"], m["arm"]) for m in plan["markers"]
    ):
        yield "marker"


def _review(recording_id, confirmed):
    trial = open_replay(rec.recorder, recording_id)
    plan, reference, forecast, vehicle = combos.receipt(trial)
    base = track._base(plan["baseline_id"])
    profile = plan["profile"]
    if profile != baselines.status()["label"]:
        raise RuntimeError("Select the original profile")
    template, indices = track._select(base, track.Route(lap=plan["lap"]))
    labels = aa.labels(base.id)
    refs = track._references(base, indices, labels, profile)
    car = refs[0]["car"]
    if vehicle != baselines.vehicle_key(car):
        raise RuntimeError("Reference vehicle changed")
    entries = extract_laps(base, track._laps(base), labels, template, refs)
    rows = extract_laps(trial, track._laps(trial), aa.labels(trial.id), template, refs)
    files = combos.file_state(rec.recorder, base.id, trial.id)
    issues = list(_problems(base, trial, plan, entries, rows, labels, reference))
    settings = plan["settings"]
    result = factorial.measure(entries, rows, plan["markers"], len(settings), plan["blocks"])
    if files is None:
        issues.append("integrity")
    if issues:
        for group in result["groups"]:
            group.update(delta_ms=None, best_mask=None, vs_best_ms=None, interaction_ms=None)
        result.update(
            eligible=False,
            n=0,
            arms=[],
            interactions=[],
            delta_ms=None,
            vs_best_ms=None,
            benefits=[],
            costs=[],
            risks=[],
            wins=0,
            losses=0,
            better=0,
            worse=0,
            reasons=sorted(set(issues + result["reasons"])),
        )
    stamps = [s for e in rows for s in e["stamps"]]
    check = combinations.check(forecast, result)
    payload = {
        "settings": settings,
        "result": result,
        "route": context(template, refs, result, entries),
        "forecast": forecast,
        "check": check,
        "source": combos.signature(stamps),
        "files": files,
    }
    completed = (
        int(datetime.fromisoformat(trial.info["started_at"]).timestamp() * 1e9)
        + trial.info["duration_ms"] * 1_000_000
    )
    state = combos.enroll(recording_id, vehicle, completed, payload, stamps, confirmed)
    accepted = state in ("active", "excluded")
    return {
        "schema": "forzatuner-combo-v1",
        "recording_id": trial.id,
        "car": car,
        **plan,
        "started_at": trial.info["started_at"],
        "result": result,
        "state": state,
        "enabled": state == "active",
        "stale": state == "stale",
        "forecast": forecast,
        "check": check if accepted else None,
    }


@router.post("/recordings/{recording_id}/combo")
def review(recording_id: str, request: Review):
    with track._analysis, rec._evidence_lock, rec._errors():
        return JSONResponse(_review(recording_id, request.confirmed))


@router.post("/combo/{recording_id}")
def toggle(recording_id: str, request: Toggle):
    with rec._evidence_lock, rec._errors():
        return combos.toggle(rec.recorder, recording_id, request.enabled)
