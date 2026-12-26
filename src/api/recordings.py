"""Local-only recording controls and read-only offline review."""

import sqlite3
import threading
from contextlib import contextmanager
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from src.api.learning import attach
from src.db import aa, baselines, guided
from src.telemetry.recording import Recorder
from src.tuning.aa_targets import suggest_targets
from src.tuning.matching import match_bends
from src.tuning.priorities import CHECKS, repeat_setting
from src.tuning.repeatability import analyze_aa
from src.tuning.replay import CLIP_MS, open_replay
from src.tuning.visits import discover_visits

router = APIRouter()
recorder = Recorder(Path(__file__).resolve().parents[2] / "data" / "recordings")
_actions = threading.Lock()


@contextmanager
def _errors():
    try:
        yield
    except FileNotFoundError as exc:
        raise HTTPException(404, "Recording not found") from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(503, "Cannot access local A/A annotations or baseline") from exc
    except OSError as exc:
        raise HTTPException(503, "Cannot access local recording storage") from exc


class Command(BaseModel):
    action: Literal["start", "stop"]
    id: str | None = Field(default=None, max_length=32)


@router.post("/api/recordings")
def control(command: Command):
    with _actions, _errors():
        if command.action == "start":
            return recorder.start(profile=baselines.status()["label"])
        if not command.id or command.id != recorder.status()["id"]:
            raise HTTPException(409, "Recording changed")
        return recorder.stop()


@router.get("/api/recordings/status")
def recording_status():
    return recorder.status()


@router.get("/api/recordings")
def recordings():
    with _errors():
        return recorder.list_recordings()


class Geometry(BaseModel):
    car: dict
    demo: bool
    run_id: str = Field(min_length=1, max_length=64)
    recorded_us: int | None = Field(None, ge=0)
    corner: dict


class Search(BaseModel):
    reference: Geometry
    candidates: list[Geometry] = Field(max_length=512)


@router.post("/api/tune/match")
def find_visits(search: Search):
    return match_bends(search.reference.model_dump(), [c.model_dump() for c in search.candidates])


class IndexRequest(BaseModel):
    reference: Geometry | None = None


@router.post("/api/recordings/{recording_id}/index")
def timeline(recording_id: str, request: IndexRequest):
    with _errors():
        replay = open_replay(recorder, recording_id)
        reference = request.reference.model_dump() if request.reference else None
        if replay.info.get("validation") is not None:
            return JSONResponse(replay.timeline(reference))
        return JSONResponse(
            {**replay.timeline(reference), "aa_targets": suggest_targets(replay, reference)}
        )


@router.get("/api/recordings/{recording_id}/review")
def playback(
    recording_id: str,
    segment: int = Query(0, ge=0),
    offset_ms: int = Query(0, ge=0),
    duration_ms: int = Query(15000, ge=1, le=CLIP_MS),
):
    with _errors():
        clip = open_replay(recorder, recording_id).clip(segment, offset_ms, duration_ms)
        # Decode + serialize off the UDP event loop. Never feed playback to live learning.
        if not clip["run_id"].startswith("replay-"):
            attach(clip)
        return JSONResponse(clip)


class AARequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target: int = Field(ge=0)
    confirmed: StrictBool = False


class Annotation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["normal", "push", "loose", "mixed", "uncertain"]
    phase: Literal["entry", "mid", "exit", "unknown"] = "unknown"
    severity: int = Field(default=0, ge=0, le=5)
    note: str = Field(default="", max_length=240)
    disturbed: StrictBool = False


class LabelRequest(AARequest):
    visit_id: str = Field(min_length=1, max_length=80)
    label: Annotation | None


_scan_lock = threading.Lock()
# Serialize annotation edits with admission so an older review cannot undo
# a correction. Does not run on the UDP thread or block ordinary playback.
_evidence_lock = threading.Lock()


@lru_cache(maxsize=2)
def _discover(replay, target):
    return discover_visits(replay, target)


def _visit_keys(replay, visits, target):
    # Anchor labels to original detected intervals, even for split passages.
    # With no detected interval a crossing time depends on the target planes.
    used = set()
    for v in visits:
        if v["fragments"]:
            first, last = v["fragments"][0], v["fragments"][-1]
            a, b = replay.bends[first], replay.bends[last]
            stamp = f"{a[0]}.{a[1]['start_ms']}-{b[0]}.{b[1]['end_ms']}"
        else:
            stamp = f"t{target}.p{v['offset_ms']}"
        prefix = f"{v['segment']}.{stamp}"
        key, i = prefix, 1
        while key in used:
            i += 1
            key = f"{prefix}.{i}"
        used.add(key)
        yield key


def capture_quality(replay):
    meta = replay.info
    recovered = any(s.run_id.startswith("replay-") for s in replay.segments)
    integrity = not (
        recovered or meta["incomplete"] or meta["dropped"] or meta["error"] or replay.invalid
    )
    return integrity, {
        "incomplete": meta["incomplete"],
        "dropped": meta["dropped"],
        "invalid": replay.invalid,
        "ignored": replay.ignored,
        "recovered": recovered,
    }


def annotated_visits(replay, rows, target, request):
    recording_id = replay.id
    keys = list(_visit_keys(replay, rows, target))
    _, quality = capture_quality(replay)
    recovered = quality["recovered"]
    if isinstance(request, LabelRequest):
        if recovered or quality["incomplete"]:
            raise RuntimeError("Recovered recordings are read only")
        if request.visit_id not in keys:
            raise ValueError("Visit not found in this recording and target")
        aa.annotate(
            recording_id, request.visit_id, request.label.model_dump() if request.label else None
        )

    notes = {} if recovered else aa.labels(recording_id)
    # Only the scan is cached. Refresh annotations and frozen baseline verdicts
    # so a correction, completed worker job or reset takes effect immediately.
    visits = deepcopy(rows)
    history = {}
    for key, v in zip(keys, visits, strict=True):
        v["visit_id"] = key
        v["label"] = notes.get(key)
        run = v["run"]
        if run and not run["run_id"].startswith("replay-"):
            rid, c = run["run_id"], run["corner"]
            if rid not in history:
                history[rid] = baselines.lookup(rid, run["car"])
            result = history[rid].get((c["start_ms"], c["end_ms"]))
            if result:
                c["benchmark"] = result

    return visits


def describe_visits(analysis, visits):
    for source, v in zip(visits, analysis["visits"], strict=True):
        v["visit_id"] = source.get("visit_id")
        v["label_scope"] = "passage" if v["fragments"] else "template"
    for record in [analysis.get("diagnosis", {}), *analysis["visits"]]:
        if record.get("cause") in CHECKS:
            record["cause_zh"] = CHECKS[record["cause"]][0]


def aa_evidence(replay, request):
    if replay.info.get("validation") is not None:
        raise ValueError("A tuning trial cannot serve as an unchanged baseline")
    with _scan_lock:
        rows = _discover(replay, request.target)
    visits = annotated_visits(replay, rows, request.target, request)
    integrity, quality = capture_quality(replay)
    analysis = analyze_aa(visits, confirmed=request.confirmed, integrity=integrity)
    describe_visits(analysis, visits)
    seg, bend = replay.bends[request.target]
    return {
        "schema": "forzatuner-aa-v1",
        "recorded_profile": replay.info.get("profile"),
        "recording_id": replay.id,
        "target_index": request.target,
        "car": replay.segments[seg].car,
        "direction": bend["direction"],
        "capture": quality,
        **analysis,
    }, visits


def profiles(rows):
    return {
        b["label"]
        for v in rows
        if v["run"] and (b := v["run"]["corner"].get("benchmark")) and b.get("label")
    }


def _aa_report(recording_id, request):
    replay = open_replay(recorder, recording_id)
    report, rows = aa_evidence(replay, request)
    report.update(effects=None, probe=None, profile_mismatch=False)
    if report["ready"]:
        profile = baselines.status()["label"]
        report["profile_mismatch"] = report["recorded_profile"] not in (None, profile) or bool(
            profiles(rows) - {profile}
        )
        if not report["profile_mismatch"]:
            report["effects"] = guided.recommend(report, rows, profile)
            if not report["effects"]:
                first = report["diagnosis"]["anchor_pass"] - 1
                a, b = (v["run"]["corner"] for v in rows[first : first + 2])
                report["probe"] = repeat_setting(a, b, report["car"]["drivetrain"])
    return JSONResponse(report)


@router.post("/api/recordings/{recording_id}/aa")
def repeatability(recording_id: str, request: AARequest):
    with _errors():
        return _aa_report(recording_id, request)


@router.post("/api/recordings/{recording_id}/aa/label")
def label_visit(recording_id: str, request: LabelRequest):
    with _evidence_lock, _errors():
        return _aa_report(recording_id, request)
