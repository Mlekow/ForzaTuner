"""Local FH6 telemetry, setup and review endpoints."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StrictBool,
    model_validator,
)

from src.api import adaptive, combo, recordings, track, validation
from src.api.evidence import Bias, Dynamics, restore_evidence
from src.api.learning import LiveLearning, attach, hydrate
from src.db import baselines, effects, guided
from src.db.database import (
    delete_tune,
    get_tune,
    init_db,
    list_trials,
    list_tunes,
    save_trial,
    save_tune,
)
from src.telemetry.listener import TelemetryListener
from src.telemetry.store import HISTORY_SECONDS, Window, store
from src.tuning.calculator import CarSpecs, calculate_full_tune
from src.tuning.corners import compare_experiment
from src.tuning.inputs import BINS, CONTEXT_MS
from src.tuning.parameters import catalog, validate_change
from src.tuning.review import review, sample_window, summary

FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "frontend")


# ── Active WebSocket connection management ───────────────────────────────────────
class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, data: dict):
        msg = json.dumps(data, ensure_ascii=False)
        dead = []
        for ws in self.active.copy():
            try:
                await ws.send_text(msg)
            except (WebSocketDisconnect, OSError, RuntimeError):
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()
listener = TelemetryListener(port=20777)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator:
    await init_db()
    learning = LiveLearning((await asyncio.to_thread(baselines.status))["revision"])
    app.state.learning = learning
    recorder = recordings.recorder

    def receive(run_id, frame):
        frozen = recorder.mark_run(run_id)
        learning.receive(run_id, frame, freeze=frozen)

    listener.on_datagram = recorder.receive
    listener.on_frame = receive
    worker = asyncio.create_task(learning.work())
    tasks = [asyncio.create_task(listener.start()), asyncio.create_task(_broadcast_loop())]
    try:
        yield
    finally:
        listener.stop()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        listener.on_frame = listener.on_datagram = None
        await asyncio.to_thread(recorder.stop)
        await learning.queue.put(None)
        await worker
        del app.state.learning


def _live_message(window: Window) -> dict:
    data = {**window.frames[-1].to_dict(), "run_id": window.run_id, "age_ms": int(window.age * 1000)}
    return {"type": "telemetry", "data": data}


async def _broadcast_loop():
    """Only send new frames. Keep the browser clock independent of UDP packet rate."""
    last = None
    while True:
        await asyncio.sleep(0.05)
        if not manager.active:
            continue
        window = store.snapshot(0)
        if window.connected and window.frames[-1] is not last:
            last = window.frames[-1]
            await manager.broadcast(_live_message(window))
        elif not window.connected and last is not None:
            last = None
            await manager.broadcast({"type": "idle"})


app = FastAPI(
    title="ForzaTuner API",
    description="Forza Horizon 6 AI Auxiliary tuning tool API",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(recordings.router)
app.include_router(validation.router)
app.include_router(track.router)
app.include_router(combo.router)
app.include_router(adaptive.router)

# Mount front-end static files
if os.path.exists(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


# ── Routing ────────────────────────────────────────────────────────


@app.get("/")
async def root():
    index = os.path.join(FRONTEND_DIR, "index.html")
    if os.path.exists(index):
        return FileResponse(index)
    return {"message": "ForzaTuner API Running", "docs": "/docs"}


@app.get("/api/status")
async def status():
    return {
        "connected": store.is_connected,
        "seconds_since_update": round(store.seconds_since_update, 1),
        "listener": listener.stats,
    }


@app.get("/api/telemetry")
async def get_telemetry():
    window = store.snapshot(0)
    data = window.frames[-1].to_dict() if window.connected else None
    return {**window.metadata(), "data": data}


Seconds = Annotated[float, Query(ge=1, le=HISTORY_SECONDS, allow_inf_nan=False)]


@app.get("/api/telemetry/summary")
def telemetry_summary(seconds: Seconds = 30):
    return summary(store.snapshot(seconds))


class CarNameUpdate(BaseModel):
    ordinal: str
    name: str


_name_lock = asyncio.Lock()


@app.post("/api/cars")
async def update_car_name(req: CarNameUpdate):
    from src.telemetry.packet import CAR_DB, CAR_DB_PATH

    async with _name_lock:
        updated = CAR_DB.copy()
        if req.name.strip():
            updated[req.ordinal] = req.name.strip()
        else:
            updated.pop(req.ordinal, None)
        try:
            target = Path(CAR_DB_PATH)
            temp = target.with_suffix(".json.tmp")
            await asyncio.to_thread(
                temp.write_text, json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temp.replace(target)
        except OSError as e:
            raise HTTPException(500, str(e)) from e
        if req.ordinal in updated:
            CAR_DB[req.ordinal] = updated[req.ordinal]
        else:
            CAR_DB.pop(req.ordinal, None)
    return {"message": "Success"}


# ── Adjustment calculation ────────────────────────────────────────────────────


class TuneRequest(BaseModel):
    weight_lbs: FiniteFloat = Field(gt=0, le=100000)
    weight_dist_front: FiniteFloat = Field(gt=0, lt=1)
    power_hp: FiniteFloat = Field(gt=0, le=100000)
    drivetrain: str = Field(pattern="(?i)^(fwd|rwd|awd)$")
    mode: Literal["track", "drift", "drag", "rally", "street"] = "track"
    car_name: str = ""


@app.post("/api/tune/calculate")
async def calculate_tune(req: TuneRequest):
    drivetrain_map = {"fwd": 0, "rwd": 1, "awd": 2}
    dt = drivetrain_map[req.drivetrain.lower()]
    specs = CarSpecs(
        weight_lbs=req.weight_lbs,
        weight_dist_front=req.weight_dist_front,
        power_hp=req.power_hp,
        drivetrain=dt,
        mode=req.mode,
    )
    result = calculate_full_tune(specs)
    return result.to_dict()


@app.get("/api/tune/analyze")
def analyze(seconds: Seconds = 10):
    return attach(review(store.snapshot(seconds)))


@app.get("/api/tune/diagnose")
def diagnose(seconds: Seconds = 15):
    return attach(review(store.snapshot(seconds), structured=True))


@app.get("/api/tune/review")
def corner_review(seconds: Seconds = 15, sample: Literal["a", "b", "c", "a2"] | None = None):
    window = sample_window(sample) if sample else store.snapshot(seconds)
    return JSONResponse(attach(review(window, trace=True, sample=sample)))


class Vehicle(BaseModel):
    ordinal: int = Field(ge=0, le=2147483647)
    name: str = Field(default="", max_length=256)
    pi: int
    drivetrain: str
    car_class: str = Field(alias="class")


class LearningSettings(BaseModel):
    label: str = Field(min_length=1, max_length=32)
    enabled: bool


class ClearBaseline(Vehicle):
    label: str = Field(min_length=1, max_length=32)


def _car():
    f = store.get_latest()
    return f.to_dict()["car"] if f and f.car_ordinal > 0 else None


@app.get("/api/learning")
def learning_status():
    current = baselines.status(_car())
    state = recordings.recorder.status()
    if state["active"] and state.get("validation"):
        current["validation_frozen"] = True
    if getattr(app.state, "learning", None) and app.state.learning.error:
        current["last"] = "error"
    return current


async def _change(label, enabled, reset=None):
    if not label.strip() or not label.isprintable():
        raise HTTPException(422, "Use a visible profile label")
    if not recordings._actions.acquire(blocking=False):
        raise HTTPException(409, "Recording controls are busy")
    try:
        state = recordings.recorder.status()
        if state["active"] and state.get("validation"):
            raise HTTPException(409, "Keep the original profile during A/B/A")
        if learner := getattr(app.state, "learning", None):
            await learner.change(label.strip(), enabled, reset)
        else:
            await asyncio.to_thread(baselines.configure, label.strip(), enabled, reset)
    except ValueError as exc:
        raise HTTPException(409, "Active profile changed") from exc
    finally:
        recordings._actions.release()
    return await asyncio.to_thread(learning_status)


@app.post("/api/learning")
async def set_learning(req: LearningSettings):
    return await _change(req.label, req.enabled)


@app.post("/api/learning/reset")
async def clear_baseline(req: ClearBaseline):
    car = _car()
    if not car or baselines.vehicle_key(car) != baselines.vehicle_key(req.model_dump(by_alias=True)):
        raise HTTPException(409, "Active vehicle changed")
    return await _change(req.label, False, car)


class LossTimes(BaseModel):
    front: int = Field(ge=0)
    rear: int = Field(ge=0)
    both: int = Field(ge=0)


Point = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


Pedal = Annotated[FiniteFloat, Field(ge=0, le=100)]
Steer = Annotated[FiniteFloat, Field(ge=-100, le=100)]
Gear = Annotated[int, Field(ge=0, le=255)]
Delay = Annotated[int, Field(ge=0, le=CONTEXT_MS)]


class Approach(BaseModel):
    brake: Pedal
    throttle: Pedal
    steer: Steer


class InputProfile(BaseModel):
    approach: Approach | None = None
    length_m: FiniteFloat = Field(gt=0)
    resolved: bool
    points: list[Point] = Field(min_length=5, max_length=5)
    brake: list[Pedal] = Field(min_length=BINS, max_length=BINS)
    throttle: list[Pedal] = Field(min_length=BINS, max_length=BINS)
    steer: list[Steer] = Field(min_length=BINS, max_length=BINS)
    gear: list[Gear] = Field(min_length=BINS, max_length=BINS)


class SlipEvent(BaseModel):
    axis: Literal["front", "rear", "both"]
    offset_ms: int = Field(ge=0)
    distance_pct: Pedal
    brake_pct: Pedal
    throttle_pct: Pedal
    steer_pct: Steer
    gear: Gear
    context_ms: Delay
    preexisting: bool
    brake_release_ms: Delay | None
    lift_ms: Delay | None


class Corner(BaseModel):
    start_ms: int
    end_ms: int
    duration_ms: int = Field(gt=0, le=60000)
    complete: bool
    clean: bool
    direction: Literal["left", "right"]
    path: tuple[Point, Point, Point]
    entry_kmh: FiniteFloat = Field(gt=0, le=2000)
    min_kmh: FiniteFloat = Field(ge=0, le=2000)
    exit_kmh: FiniteFloat = Field(gt=0, le=2000)
    loss_ms: LossTimes
    throttle_pct: FiniteFloat | None = Field(default=None, ge=0, le=100)
    brake_pct: FiniteFloat | None = Field(default=None, ge=0, le=100)
    entry_temp_c: FiniteFloat | None = None
    # Optional so old pins still support raw deltas. Missing inputs block attribution.
    bias: Bias = "none"
    dynamics: Dynamics | None = None
    travel_limit_ms: int = Field(default=0, ge=0, le=60000)
    profile: InputProfile | None = None
    event: SlipEvent | None = None
    test: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def valid_timing(self):
        if (
            self.end_ms - self.start_ms != self.duration_ms
            or sum(self.loss_ms.model_dump().values()) > self.duration_ms
        ):
            raise ValueError("Inconsistent corner duration")
        if self.event and self.event.offset_ms >= self.duration_ms:
            raise ValueError("Slip event outside corner")
        return self


class Run(BaseModel):
    car: Vehicle
    demo: bool
    run_id: str = Field(min_length=1, max_length=64)
    recorded_us: int | None = Field(None, ge=0)
    corner: Corner


class Experiment(BaseModel):
    a: Run
    b: Run
    intent: Literal["unknown", "repeat", "driver", "setup"] = "unknown"
    restored: Run | None = None

    @model_validator(mode="after")
    def check_order(self):
        if self.restored and self.intent != "setup":
            raise ValueError("A return to baseline requires a setup test")
        return self

    def runs(self):
        fields = {"a", "b", "intent"}
        if self.restored:
            fields.add("restored")
        payload = self.model_dump(by_alias=True, include=fields)
        for key in fields - {"intent"}:
            run = payload[key]
            restore_evidence(run["corner"], run["car"]["drivetrain"])
        return payload


@app.post("/api/tune/compare")
async def compare(experiment: Experiment):
    runs = await asyncio.to_thread(hydrate, experiment.runs())
    return await asyncio.to_thread(effects.enrich, runs, compare_experiment(**runs))


@app.get("/api/tune/parameters")
def sliders():
    return catalog()


class SliderTrial(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    parameter: str = Field(min_length=1, max_length=40)
    before: FiniteFloat
    after: FiniteFloat
    restored: FiniteFloat
    confirmed: StrictBool


class TrialInput(Experiment):
    change: str = Field(default="", max_length=300)
    setting: SliderTrial | None = None


@app.post("/api/trials", status_code=201)
async def add_trial(trial: TrialInput):
    runs = await asyncio.to_thread(hydrate, trial.runs())
    for key in ("a", "b", "restored"):
        if key in runs and (runs[key]["demo"] or runs[key]["run_id"].startswith("sample-")):
            raise HTTPException(422, "Do not save synthetic examples to driving history.")
        if key in runs and runs[key]["run_id"].startswith("replay-"):
            raise HTTPException(422, "Recovered recordings without original run identity are read-only.")
    comparison = compare_experiment(**runs)
    if not comparison["comparable"]:
        raise HTTPException(422, "A comparable pair is required.")
    if trial.setting:
        if trial.intent != "setup" or "restored" not in runs:
            raise HTTPException(422, "Collect A, B and a restored pass for a slider trial.")
        s = trial.setting
        try:
            meta = validate_change(s.parameter, s.before, s.after, s.restored, trial.a.car.drivetrain)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        setting = {**s.model_dump(), **{k: meta[k] for k in ("unit", "name", "name_zh")}}
        note = (
            trial.change.strip()
            or f"{meta['name_zh']} {s.before:g} → {s.after:g} → {s.restored:g} {meta['unit']}"
        )
        return await asyncio.to_thread(effects.save_measured, runs, comparison, setting, note)
    if not trial.change.strip():
        raise HTTPException(422, "A change note is required.")
    evidence = {**runs, **comparison}
    trial_id = await save_trial(trial.a.car.ordinal, trial.change.strip(), evidence)
    return {"id": trial_id}


class TrialUse(BaseModel, extra="forbid"):
    enabled: StrictBool


@app.post("/api/trials/{trial_id}/use")
def toggle_effect(trial_id: int, req: TrialUse):
    try:
        current = effects.trial_effects(trial_id, req.enabled)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if current is None:
        raise HTTPException(404, "No verified trial with this ID.")
    return current


@app.get("/api/trials/{trial_id}/effects")
def current_effect(trial_id: int):
    current = effects.trial_effects(trial_id)
    if current is None:
        raise HTTPException(404, "No verified trial with this ID.")
    return current


def _batch(recording_id, enabled=None):
    with recordings._errors():
        item = guided.batch(recording_id, enabled)
        if not item:
            raise HTTPException(404, "No guided batch with this ID")
        return item


@app.get("/api/guided")
def guided_history(
    car_ordinal: int | None = Query(None, ge=0, le=2147483647), limit: int = Query(50, ge=1, le=100)
):
    with recordings._errors():
        return guided.batches(car_ordinal, limit)


@app.get("/api/guided/{recording_id}")
def guided_detail(recording_id: str):
    return _batch(recording_id)


@app.post("/api/guided/{recording_id}")
def toggle_guided(recording_id: str, req: TrialUse):
    return _batch(recording_id, req.enabled)


@app.get("/api/trials")
async def trials(
    car_ordinal: int | None = Query(None, ge=0, le=2147483647), limit: int = Query(20, ge=1, le=100)
):
    return await list_trials(car_ordinal, limit)


# ── Adjustment history ────────────────────────────────────────────────────


class SaveTuneRequest(BaseModel):
    name: str
    car_name: str
    tune_data: dict
    specs_data: dict | None = None
    notes: str = ""


@app.post("/api/tunes")
async def api_save_tune(req: SaveTuneRequest):
    tune_id = await save_tune(req.name, req.car_name, req.tune_data, req.specs_data, req.notes)
    return {"id": tune_id, "message": "Saved successfully"}


@app.get("/api/tunes")
async def api_list_tunes(car_name: str | None = None):
    return await list_tunes(car_name)


@app.get("/api/tunes/{tune_id}")
async def api_get_tune(tune_id: int):
    tune = await get_tune(tune_id)
    if tune is None:
        raise HTTPException(404, "The tuning solution was not found")
    return tune


@app.delete("/api/tunes/{tune_id}")
async def api_delete_tune(tune_id: int):
    ok = await delete_tune(tune_id)
    if not ok:
        raise HTTPException(404, "The tuning solution was not found")
    return {"message": "Deletion successful"}


# ── WebSocket ────────────────────────────────────────────────────────


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await manager.connect(ws)
    try:
        # A reconnect may occur between the last datagram and the stale timeout.
        window = store.snapshot(0)
        if window.connected:
            await ws.send_json(_live_message(window))
        while True:
            # Stay connected and process client messages
            msg = await ws.receive_text()
            data = json.loads(msg)
            if data.get("type") == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(ws)
