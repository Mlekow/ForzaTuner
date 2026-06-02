"""
FastAPI REST + WebSocket Serve
Provides real-time telemetry push and tuning APIs to the front end
"""
from __future__ import annotations
import asyncio
import json
import sys
import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

from src.telemetry.store import store
from src.telemetry.listener import TelemetryListener
from src.tuning.calculator import CarSpecs, calculate_full_tune, TuningMode
from src.tuning.analyzer import analyze_telemetry
from src.db.database import init_db, save_tune, list_tunes, get_tune, delete_tune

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
        for ws in self.active:
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()
listener = TelemetryListener(port=20777)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator:
    await init_db()
    # Start telemetry listener
    asyncio.create_task(listener.start())
    # Start the WebSocket broadcast task
    asyncio.create_task(_broadcast_loop())
    yield
    listener.stop()


async def _broadcast_loop():
    """every 50ms Broadcast the latest telemetry data once to all WebSockets Client """
    while True:
        await asyncio.sleep(0.05)  # ~20 FPS push
        if manager.active and store.is_connected:
            t = store.get_latest()
            if t:
                await manager.broadcast({"type": "telemetry", "data": t.to_dict()})


# ── Application examples ─────────────────────────────────────────────────────
app = FastAPI(
    title="ForzaTuner API",
    description="Forza Horizon 6 AI Auxiliary tuning tool API",
    version="1.0.0",
    lifespan=lifespan,
)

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
    t = store.get_latest()
    if t is None:
        return {"connected": False, "data": None}
    return {"connected": store.is_connected, "data": t.to_dict()}


class CarNameUpdate(BaseModel):
    ordinal: str
    name: str

@app.post("/api/cars")
async def update_car_name(req: CarNameUpdate):
    from src.telemetry.packet import CAR_DB, CAR_DB_PATH
    if not req.name.strip():
        # Remove custom override if empty
        if req.ordinal in CAR_DB:
            del CAR_DB[req.ordinal]
    else:
        CAR_DB[req.ordinal] = req.name.strip()
        
    try:
        with open(CAR_DB_PATH, 'w', encoding='utf-8') as f:
            json.dump(CAR_DB, f, ensure_ascii=False, indent=2)
    except Exception as e:
        raise HTTPException(500, str(e))
    return {"message": "Success"}



# ── Adjustment calculation ────────────────────────────────────────────────────

class TuneRequest(BaseModel):
    weight_lbs: float
    weight_dist_front: float
    power_hp: float
    drivetrain: str  # fwd / rwd / awd
    mode: str = "track"
    car_name: str = ""


@app.post("/api/tune/calculate")
async def calculate_tune(req: TuneRequest):
    drivetrain_map = {"fwd": 0, "rwd": 1, "awd": 2}
    dt = drivetrain_map.get(req.drivetrain.lower(), 1)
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
async def analyze(seconds: float = 10.0):
    frames = store.get_history(seconds)
    report = analyze_telemetry(frames)
    return report.to_dict()


@app.get("/api/tune/diagnose")
async def diagnose(seconds: float = 15.0):
    from src.tuning.analyzer import build_structured_diagnosis
    frames = store.get_history(seconds)
    report = analyze_telemetry(frames)
    return build_structured_diagnosis(report)


# ── Adjustment history ────────────────────────────────────────────────────

class SaveTuneRequest(BaseModel):
    name: str
    car_name: str
    tune_data: dict
    specs_data: dict | None = None
    notes: str = ""


@app.post("/api/tunes")
async def api_save_tune(req: SaveTuneRequest):
    tune_id = await save_tune(
        req.name, req.car_name, req.tune_data, req.specs_data, req.notes
    )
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
        while True:
            # Stay connected and process client messages
            msg = await ws.receive_text()
            data = json.loads(msg)
            if data.get("type") == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        manager.disconnect(ws)
