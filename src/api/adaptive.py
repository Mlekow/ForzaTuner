"""Short prospective comparisons. Only local raw measurements can advance a search."""

from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import Field

from src.api import combo, planning, track
from src.api import recordings as rec
from src.api.validation import Review, StrictRequest
from src.db import aa, baselines, combos, searches
from src.tuning import duel
from src.tuning.combo_context import baseline_exposed
from src.tuning.replay import open_replay
from src.tuning.track_measure import extract_laps

router = APIRouter(prefix="/api/recordings")


class Proposal(StrictRequest):
    lap: int = Field(ge=0)
    settings: list[combo.Change] = Field(min_length=2, max_length=3)
    budget: int = Field(default=36, ge=9, le=120)
    target_ms: int = Field(default=0, ge=0, le=10000)
    confirmed: bool


class Start(Proposal):
    token: str = Field(pattern="^[0-9a-f]{64}$")


class Resume(StrictRequest):
    session_id: str = Field(pattern="^[0-9a-f]{32}$")
    token: str = Field(pattern="^[0-9a-f]{64}$")
    confirmed: bool


def _reference(rid, lap):
    base = track._base(rid)
    experiment = {}
    report = track._review(base, track.Route(lap=lap, confirmed=True), experiment=experiment)
    return base, report, experiment


def _find(sessions, key):
    for session in sessions:
        if session["id"] == key:
            return session
    raise RuntimeError("Review this search with its original vehicle, lap and profile")


def _prepare(rid, request):
    if not request.confirmed:
        raise ValueError("Confirm baseline readings and fixed conditions")
    resume = isinstance(request, Resume)
    lap = searches.template(request.session_id, rid) if resume else request.lap
    _, report, experiment = _reference(rid, lap)
    control = report["combo"]["baseline"]
    if not control["ready"]:
        raise RuntimeError("Require a repeatable full-lap A/A reference")
    if resume:
        session = _find(report["combo"]["adaptive"], request.session_id)
    else:
        settings = combo._settings(request.settings, report["car"]["drivetrain"])
        session = planning.preview(
            report, experiment["reference"], settings, request.budget, request.target_ms
        )
    if not baseline_exposed(experiment["entries"], control, session["settings"]):
        raise ValueError("A required gear or pedal input is missing")
    return report, experiment, session


@router.post("/{recording_id}/adaptive/plan")
def preview(recording_id: str, request: Proposal):
    with track._analysis, rec._errors():
        return JSONResponse(_prepare(recording_id, request)[2])


def _readings(plan, arm):
    if arm == 0:
        return [s["before"] for s in plan["settings"]]
    return plan["incumbent" if arm == 1 else "candidate"]


@router.post("/{recording_id}/adaptive/start")
def start(recording_id: str, request: Start | Resume):
    with track._analysis, rec._errors():
        if rec.recorder.status()["active"]:
            raise RuntimeError("A recording is already active")
        report, experiment, session = _prepare(recording_id, request)
        decision = session["plan"]
        if session["token"] != request.token or decision["status"] != "run":
            raise RuntimeError("Next comparison changed or paused. Refresh the track report")
        plan = {
            "kind": "adaptive",
            "baseline_id": recording_id,
            "lap": session["lap"],
            "profile": report["profile"],
            "session_id": session["id"] or uuid4().hex,
            "round": len(session["attempts"]) + 1,
            "config": session["config"],
            "settings": session["settings"],
            "incumbent": decision["best"],
            "candidate": decision["candidate"],
            "schedule": decision["order"],
            "required_ms": decision["required_ms"],
            "reason": decision["reason"],
        }
        plan["markers"] = [{"arm": 0, "value": _readings(plan, 0), "ns": 0}]
        with rec._evidence_lock, rec._actions:
            if (
                aa.labels(recording_id) != experiment["labels"]
                or baselines.status()["label"] != plan["profile"]
            ):
                raise RuntimeError("Baseline changed. Repeat preview")
            return combos.start(
                rec.recorder, report["car"], plan, experiment["reference"], None, experiment["version"]
            )


@router.post("/{recording_id}/adaptive/next")
def advance(recording_id: str, request: combo.Advance):
    with rec._actions, rec._errors():
        state = rec.recorder.status()
        plan = state.get("validation") or {}
        if (
            not state["active"]
            or state["id"] != recording_id
            or plan.get("kind") != "adaptive"
            or request.expected != len(plan["markers"])
            or request.expected >= len(plan["schedule"])
            or baselines.status()["label"] != plan["profile"]
        ):
            raise RuntimeError("No matching next comparison stage")
        arm = plan["schedule"][request.expected]
        if request.value != _readings(plan, arm):
            raise ValueError("Verify every current slider reading")
        return combos.advance(rec.recorder, recording_id, plan, arm, request.value)


def _review(rid, confirmed, *, discard=False):
    trial = open_replay(rec.recorder, rid)
    plan, reference, _, vehicle = combos.receipt(trial)
    if plan["kind"] != "adaptive":
        raise ValueError("Choose a short comparison recording")
    if plan["profile"] != baselines.status()["label"]:
        raise RuntimeError("Select the original profile")
    base, report, exp = _reference(plan["baseline_id"], plan["lap"])
    if baselines.vehicle_key(report["car"]) != vehicle:
        raise RuntimeError("Reference vehicle changed")
    session = _find(report["combo"]["adaptive"], plan["session_id"])
    entries = exp["entries"]
    rows = extract_laps(trial, track._laps(trial), aa.labels(rid), exp["template"], exp["refs"])
    files = combos.file_state(rec.recorder, base.id, rid)
    problems = list(
        combo._problems(
            base,
            trial,
            plan,
            entries,
            rows,
            exp["labels"],
            reference,
            lambda _, arm: _readings(plan, arm),
        )
    )
    if files is None:
        problems.append("integrity")
    result = duel.measure(entries, rows, plan["markers"], plan["schedule"])
    if problems:
        result.update(
            eligible=False,
            delta_ms=None,
            margin_ms=None,
            incumbent_ms=None,
            reasons=sorted(set(result["reasons"] + problems)),
            benefits=[],
            costs=[],
            risks=[],
            corners=[],
            incumbent_costs=[],
            incumbent_risks=[],
            incumbent_corners=[],
            relative_costs=[],
            relative_risks=[],
        )
    stamps = [s for e in rows for s in e["stamps"]]
    completed = (
        int(datetime.fromisoformat(trial.info["started_at"]).timestamp() * 1e9)
        + trial.info["duration_ms"] * 1_000_000
    )
    payload = {"files": files, "result": result, "source": combos.signature(stamps)}
    # Never advance a pending challenger after any supporting recording or prior changed.
    if session["stale"] and session["pending_id"] == rid:
        if discard:
            raise RuntimeError("The search is stale")
        state = "stale"
    else:
        state = searches.finish(
            rid,
            vehicle,
            completed,
            payload,
            stamps,
            confirmed=confirmed,
            discard=discard,
            laps=len(rows),
        )
        session = _find(planning.sessions(report, exp["reference"]), plan["session_id"])
        if session["stale"]:
            state = "stale"
    if discard:
        return session
    return {
        "schema": "forzatuner-adaptive-v1",
        "recording_id": rid,
        "car": report["car"],
        **plan,
        "started_at": trial.info["started_at"],
        "result": result,
        "state": state,
        "session": session,
    }


@router.post("/{recording_id}/adaptive")
def review(recording_id: str, request: Review):
    with track._analysis, rec._evidence_lock, rec._errors():
        return JSONResponse(_review(recording_id, request.confirmed))


@router.post("/{recording_id}/adaptive/discard")
def discard(recording_id: str, request: Review):
    with track._analysis, rec._evidence_lock, rec._errors():
        if not request.confirmed:
            raise ValueError("Confirm that the round was disturbed")
        return JSONResponse(_review(recording_id, False, discard=True))
