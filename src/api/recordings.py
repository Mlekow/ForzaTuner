"""Local-only recording controls and read-only offline review."""

import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.api.learning import attach
from src.telemetry.recording import Recorder
from src.tuning.matching import match_bends
from src.tuning.replay import CLIP_MS, open_replay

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
    except OSError as exc:
        raise HTTPException(503, "Cannot access local recording storage") from exc


class Command(BaseModel):
    action: Literal["start", "stop"]
    id: str | None = Field(default=None, max_length=32)


@router.post("/api/recordings")
def control(command: Command):
    with _actions, _errors():
        if command.action == "start":
            return recorder.start()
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
        return JSONResponse(
            replay.timeline(request.reference.model_dump() if request.reference else None)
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
