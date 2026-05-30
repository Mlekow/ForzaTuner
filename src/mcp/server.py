"""
FastMCP Server — Forza Tuner MCP Toolset
Provides AI assisted tuning via Gemini CLI
"""
from __future__ import annotations
import sys
import os

# Ensure src directory is in path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from fastmcp import FastMCP
from src.telemetry.store import store
from src.tuning.calculator import CarSpecs, calculate_full_tune, TuningMode
from src.tuning.analyzer import analyze_telemetry
from src.db.database import save_tune, list_tunes, get_tune
from src.tuning.analyzer import analyze_telemetry, build_structured_diagnosis

mcp = FastMCP(
    name="ForzaTuner",
    instructions="""
You are a professional race car tuning engineer AI assistant for Forza Horizon 6, mastering real racing engineering knowledge.
Communicate with the user in English. All suggestions must include specific numerical values.

═══════════════════════════════════════════════
【Core Physical Knowledge】
═══════════════════════════════════════════════

▌Spring Rate and Natural Frequency
Formula: K = f² × M / 19.56 (K=lb/in, M=lb, f=Hz)
Target frequency: Track Front 2.8/Rear 3.0Hz, Rally Front 2.0/Rear 2.2Hz, Drift Front 3.2/Rear 2.6Hz
Principle: Rear axle frequency should be 10~20% higher than front (reduce body pitch)
Diagnosis: Front spring too stiff → Understeer; Rear spring too stiff → Oversteer

▌Damper Theory
Bump ≈ Rebound × 0.65 (Standard ratio)
Rebound too soft → Poor bounce control; Bump too stiff → Tire bounces off ground losing grip
Forza Formula: Front Rebound = 19 × front weight % + 0.5, Rear Rebound = 19 × rear weight % + 1.0

▌Anti-Roll Bar (ARB)
ARB does not affect straights, only lateral load transfer during cornering
Stiffer front ARB → Increases front axle load transfer → Understeer
Stiffer rear ARB → Increases rear axle load transfer → Oversteer
ARB is the most direct handling balance adjustment tool, prioritize it for balancing

▌Camber Angle
Ideal: Inner/outer tire temperature difference < 10°C
Inner overheating → Camber too large (too negative) → Reduce by 0.3°; Outer overheating → Insufficient camber → Increase by 0.3°
General track: Front -1.5° / Rear -1.0°

▌Tire Slip Angle
Front > Rear → Understeer; Rear > Front → Oversteer
Peak is around 8~12°, grip drops sharply beyond this

▌Differential
RWD High Accel Lock → Stable corner exit but understeers; Low → Agile but high HP easily spins
Drift: Accel 100% / Decel 0%; Track RWD: Accel 50~70% / Decel 20~30%

═══════════════════════════════════════════════
【Diagnostic Workflow】
═══════════════════════════════════════════════

When receiving a tuning request, you must follow this order:
1. **System Availability Self-Check (SOP)**:
   - Call `get_live_telemetry()` to get status, verify if `connected` is True.
   - If disconnected or failed, **try to fix it yourself**: Use `run_command` to check port 8000 and 20777 status, if API service is down, run `uv run uvicorn src.api.server:app --port 8000` to restart it.
   - Check if data is coming in. If no data but service is normal, check system defenses (Loopback limits) and prompt user.
   - Proceed with diagnosis only after confirming everything is fine!
2. Call `analyze_handling()` or `get_handling_diagnosis()` to get latest diagnostic report.
3. Locate the root cause based on data (see Diagnostic Tree).
4. Provide suggestions with specific numerical values.

Understeer Diagnostic Tree:
→ Front slip angle > 8° AND Front > Rear × 1.3
  Priority check: Front ARB → Front Spring → Front Camber → Diff Accel Lock
  Fix order: Soften Front ARB (3~8 units) → Lower Front Spring (5~10%) → Increase Front Negative Camber (0.3°)

Oversteer Diagnostic Tree:
→ Rear slip angle > 8° AND Rear > Front × 1.3
  Priority check: Rear ARB → Rear Spring → Rear Camber → Diff Accel Lock
  Fix order: Soften Rear ARB (3~8 units) → Lower Rear Spring (5~8%) → Lower Diff Accel Lock

Suspension Travel Diagnosis:
→ Normalized travel ideal range 0.20~0.80
→ < 0.10: Spring too soft or ride height too low → Stiffen spring or raise ride height
→ > 0.90: ARB too soft or large overall roll → Stiffen ARB or raise ride height

Tire Temperature Diagnosis:
→ > 100°C: Overheating warning, analyze cause
→ Inner/Outer temp diff > 10°C: Camber issue
→ Front/Rear temp diff large: Weight distribution or braking issue

═══════════════════════════════════════════════
【Response Guidelines】
═══════════════════════════════════════════════

✅ Must do:
- Provide specific numerical values ("Adjust front spring from 692 to 630 lb/in")
- Explain physical reasoning (why tune it this way)
- Suggest maximum 2~3 changes per iteration
- Explain verification method (which metric to observe after tuning)

❌ Forbidden:
- Only stating direction ("soften springs") without specific values
- Suggesting more than 5 parameter changes simultaneously
- Giving differential suggestions without distinguishing drivetrain type
- Directly diagnosing high-speed fishtailing as a rear ARB issue (should check front springs first)
""",
)


# ═══════════════════════════════════════════════════════════════════════
# TOOLS
# ═══════════════════════════════════════════════════════════════════════

import urllib.request
import urllib.error
import json

def _fetch_api(endpoint: str, default: dict) -> dict:
    url = f"http://127.0.0.1:8000{endpoint}"
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=3.0) as response:
            return json.loads(response.read().decode('utf-8'))
    except Exception as e:
        default["error_detail"] = str(e)
        return default

@mcp.tool()
def get_live_telemetry() -> dict:
    """
    Get current real-time telemetry data snapshot.
    Includes: speed, RPM, suspension travel, tire slip angle, tire temp, G-force, driving inputs, etc.
    Returns connection status description if game is not running or Data Out is disabled.
    """
    default = {
        "connected": False,
        "message": "Failed to connect to ForzaTuner API service. Please verify if uvicorn src.api.server:app is running!",
    }
    data = _fetch_api("/api/telemetry", default)
    if not data.get("connected"):
        return {
            "connected": False,
            "message": "API service is running, but game data not received yet. Please verify:\n"
                       "1. Game is running\n"
                       "2. Settings > HUD and Gameplay > Data Out is ON\n"
                       "3. IP: 127.0.0.1, Port: 20777",
            "error_detail": data.get("error_detail", "")
        }
    res = data.get("data", {})
    res["connected"] = True
    return res

@mcp.tool()
def calculate_baseline_tune(
    weight_lbs: float,
    weight_dist_front: float,
    power_hp: float,
    drivetrain: str,
    mode: str = "track",
) -> dict:
    """
    Calculate complete baseline tuning suggestions based on vehicle parameters.

    Parameters:
        weight_lbs: Vehicle curb weight (lbs). e.g., 3200.0
        weight_dist_front: Front axle weight ratio (0.0~1.0). e.g., 0.54 means 54% front
        power_hp: Engine horsepower (HP). e.g., 650.0
        drivetrain: Drivetrain type, "fwd" / "rwd" / "awd"
        mode: Tuning purpose, "track" / "drift" / "drag" / "rally" / "street"

    Returns complete suspension, ARB, alignment, differential tuning suggestions and notes.
    """
    drivetrain_map = {"fwd": 0, "rwd": 1, "awd": 2}
    dt_int = drivetrain_map.get(drivetrain.lower(), 1)

    valid_modes = {TuningMode.TRACK, TuningMode.DRIFT, TuningMode.DRAG, TuningMode.RALLY, TuningMode.STREET}
    if mode not in valid_modes:
        mode = TuningMode.TRACK

    specs = CarSpecs(
        weight_lbs=weight_lbs,
        weight_dist_front=weight_dist_front,
        power_hp=power_hp,
        drivetrain=dt_int,
        mode=mode,
    )
    result = calculate_full_tune(specs)
    return result.to_dict()

@mcp.tool()
def analyze_handling(seconds: float = 10.0) -> dict:
    """
    Analyze telemetry data for the last N seconds to diagnose vehicle handling issues.
    Automatically filters game paused frames (is_race_on=0 or frozen timestamp frames).
    """
    seconds = max(5.0, min(60.0, seconds))
    default = {"overall_score": 100, "summary": "API service not started or connection failed"}
    return _fetch_api(f"/api/tune/analyze?seconds={seconds}", default)

@mcp.tool()
def get_handling_diagnosis(seconds: float = 15.0) -> dict:
    """
    Get complete structured handling diagnosis in a single call.
    """
    seconds = max(5.0, min(60.0, seconds))
    default = {"overall_score": 100, "summary": "API service not started or connection failed"}
    return _fetch_api(f"/api/tune/diagnose?seconds={seconds}", default)

@mcp.tool()
def get_suspension_status() -> dict:
    """
    Get current 4-wheel suspension travel status analysis.
    """
    telemetry = get_live_telemetry()
    if not telemetry.get("connected"):
        return {"error": telemetry.get("message", "No telemetry data")}

    def status(val: float) -> str:
        if val < 0.10:
            return "Compression limit (needs stiffer springs or higher ride height)"
        if val < 0.20:
            return "Low (stiffen springs slightly)"
        if val <= 0.80:
            return "✓ Normal"
        if val <= 0.90:
            return "High (soften springs slightly)"
        return "Extension limit (needs softer springs or lower ride height)"

    susp = telemetry.get("suspension", {})
    if not susp:
        return {"error": "Failed to get suspension data"}

    return {
        "speed_kmh": telemetry.get("motion", {}).get("speed_kmh", 0),
        "suspension_travel": {
            "fl": {"value": round(susp.get("fl", 0), 3), "percent": f"{susp.get('fl', 0):.0%}", "status": status(susp.get("fl", 0))},
            "fr": {"value": round(susp.get("fr", 0), 3), "percent": f"{susp.get('fr', 0):.0%}", "status": status(susp.get("fr", 0))},
            "rl": {"value": round(susp.get("rl", 0), 3), "percent": f"{susp.get('rl', 0):.0%}", "status": status(susp.get("rl", 0))},
            "rr": {"value": round(susp.get("rr", 0), 3), "percent": f"{susp.get('rr', 0):.0%}", "status": status(susp.get("rr", 0))},
        },
        "advice": "Ideal travel range: 40%~60% when stationary, not below 10% during cornering",
    }


@mcp.tool()
async def save_tune_to_history(
    name: str,
    car_name: str,
    tune_data: dict,
    specs_data: dict | None = None,
    notes: str = "",
) -> dict:
    """
    Save tuning preset to local history record.

    Parameters:
        name: Tuning preset name (custom)
        car_name: Vehicle name
        tune_data: Tuning data dictionary (from calculate_baseline_tune)
        specs_data: Vehicle specs dictionary (optional)
        notes: Notes description
    """
    tune_id = await save_tune(name, car_name, tune_data, specs_data, notes)
    return {"success": True, "id": tune_id, "message": f"Tuning preset '{name}' saved (ID: {tune_id})"}


@mcp.tool()
async def get_tune_history(car_name: str | None = None) -> dict:
    """
    Query historical tuning preset list.

    Parameters:
        car_name: Filter by vehicle name (optional, fuzzy match). If omitted, returns recent 50.
    """
    tunes = await list_tunes(car_name)
    return {
        "count": len(tunes),
        "tunes": [
            {
                "id": t["id"],
                "name": t["name"],
                "car_name": t["car_name"],
                "mode": t["mode"],
                "created_at": t["created_at"],
            }
            for t in tunes
        ],
    }


@mcp.tool()
async def get_tune_detail(tune_id: int) -> dict:
    """
    Get complete tuning preset details for a specific ID.

    Parameters:
        tune_id: Tuning preset ID (from get_tune_history)
    """
    import json
    tune = await get_tune(tune_id)
    if tune is None:
        return {"error": f"Tuning preset ID={tune_id} not found"}
    result = dict(tune)
    result["tune_data"] = json.loads(tune["tune_json"])
    return result


# ═══════════════════════════════════════════════════════════════════════
# RESOURCES
# ═══════════════════════════════════════════════════════════════════════

@mcp.resource("telemetry://live")
def telemetry_live() -> dict:
    """Current real-time telemetry data (same as get_live_telemetry)"""
    return get_live_telemetry()


@mcp.resource("telemetry://summary")
def telemetry_summary() -> dict:
    """Telemetry statistics summary for the last 30 seconds"""
    frames = store.get_history(30.0)
    if not frames:
        return {"message": "No data available"}

    speeds = [f.speed_kmh for f in frames]
    rpms = [f.current_rpm for f in frames if f.current_rpm > 0]
    front_slips = [abs(f.tire_slip_angle.front_avg()) for f in frames]
    rear_slips = [abs(f.tire_slip_angle.rear_avg()) for f in frames]

    return {
        "sample_count": len(frames),
        "duration_seconds": 30,
        "speed_kmh": {
            "avg": round(sum(speeds) / len(speeds), 1),
            "max": round(max(speeds), 1),
        },
        "rpm": {
            "avg": round(sum(rpms) / len(rpms), 0) if rpms else 0,
            "max": round(max(rpms), 0) if rpms else 0,
        },
        "tire_slip_angle_deg": {
            "front_avg": round(sum(front_slips) / len(front_slips), 2),
            "rear_avg": round(sum(rear_slips) / len(rear_slips), 2),
        },
        "connected": store.is_connected,
    }


@mcp.resource("tuning://history")
async def tuning_history() -> dict:
    """List of all saved tuning presets"""
    tunes = await list_tunes()
    return {"count": len(tunes), "tunes": tunes}


if __name__ == "__main__":
    mcp.run()
