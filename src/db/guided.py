"""Durable, reversible P2 enrollment and prospective, per-recording calibration."""

import json
import time
from datetime import datetime

from src.tuning.effects import MIN_TRIALS, fingerprint
from src.tuning.recommendations import DOSE, check_batch, freeze
from src.tuning.validation import improvement_threshold, measured_noise

from .baselines import _open, vehicle_key
from .history import busy, estimate, reference

SCHEMA = """
CREATE TABLE IF NOT EXISTS guided_batches (
    recording TEXT PRIMARY KEY, vehicle TEXT NOT NULL, ordinal INTEGER NOT NULL,
    label TEXT NOT NULL, completed INTEGER NOT NULL, enrolled INTEGER NOT NULL,
    state TEXT NOT NULL, excluded INTEGER NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS guided_vehicle ON guided_batches(vehicle,label,state,completed);
CREATE INDEX IF NOT EXISTS guided_recent ON guided_batches(completed);
CREATE TABLE IF NOT EXISTS guided_sources (
    recording TEXT NOT NULL REFERENCES guided_batches(recording),
    source TEXT NOT NULL, visit TEXT NOT NULL, stamp TEXT,
    PRIMARY KEY(recording,source,visit)
);
CREATE INDEX IF NOT EXISTS guided_stamp ON guided_sources(stamp);
CREATE INDEX IF NOT EXISTS guided_label ON guided_sources(source,visit);
CREATE TABLE IF NOT EXISTS guided_predictions (
    recording TEXT PRIMARY KEY, reference TEXT NOT NULL, forecast TEXT NOT NULL, sources TEXT NOT NULL
);
"""


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _stamps(rows):
    return [fingerprint(v["run"]["corner"]) for v in rows if v["run"]]


def _prior(db, aa, rows, profile, *, sources=None):
    first = aa["diagnosis"]["anchor_pass"]
    if not aa["ready"] or not first:
        return None
    minimum = improvement_threshold(measured_noise(aa, aa["diagnosis"]["axis"]))
    if minimum is None:
        return None
    ref = reference(rows[first - 1]["run"], profile)
    now = time.time_ns()
    return estimate(
        db, ref, minimum_pp=minimum, skip=_stamps(rows), until=now, as_of=now, sources=sources
    )


def recommend(aa, rows, profile):
    with _open() as db:
        db.execute("BEGIN")
        return _prior(db, aa, rows, profile)


def start(recorder, plan, aa, rows, require_recommendation):
    """Freeze only a supported exact change, before the very first UDP packet.

    Keep the snapshot in SQLite, keyed to the new file, independent of the
    mutable history. Files made by older versions have no prior forecast.
    """
    started = None
    try:
        with _open() as db:
            db.execute("BEGIN IMMEDIATE")
            sources = set()
            current = _prior(db, aa, rows, plan["profile"], sources=sources)
            prior = freeze(current, plan)
            if require_recommendation and not prior:
                raise RuntimeError("Recommendation changed. Refresh the A/A report.")
            started = recorder.start(validation=plan)
            if prior:
                db.execute(
                    "INSERT INTO guided_predictions VALUES(?,?,?,?)",
                    (started["id"], plan["reference"], _dump(prior), _dump(sorted(sources))),
                )
        return started
    except Exception:
        if started:
            recorder.stop()
        raise


def _prediction(db, rid, plan, stamps):
    record = db.execute(
        "SELECT forecast,sources FROM guided_predictions WHERE recording=? AND reference=?",
        (rid, plan["reference"]),
    ).fetchone()
    if not record or not set(stamps).isdisjoint(json.loads(record[1])):
        return None
    prior = json.loads(record[0])
    return prior if all(plan[k] == prior[k] for k in DOSE) else None


def _item(data, state):
    return {**data["item"], "state": state, "enabled": state == "active"}


def _detail(db, data, state):
    effects = None
    if state != "stale":
        effects = estimate(
            db, data["reference"], minimum_pp=data["minimum_pp"], skip=data["baseline_stamps"]
        )
    item = _item(data, state)
    decision = item["decision"]
    if decision == "keep_b" and not (state == "active" and effects and freeze(effects, item["setting"])):
        decision = "hold"
    return {**item, "combined_decision": decision, "effects": effects}


def _record(db, trial, plan, aa, original, evidence, slider, result, old):
    rid, vehicle = trial.id, vehicle_key(aa["car"])
    stamps = _stamps(evidence)
    if len(stamps) != len(evidence) or len(set(stamps)) != len(stamps):
        raise ValueError("Non-independent passes")
    prior = _prediction(db, rid, plan, stamps)
    item = {
        "id": rid,
        "baseline_id": plan["baseline_id"],
        "target": plan["target"],
        "profile": plan["profile"],
        "started_at": trial.info["started_at"],
        "car": aa["car"],
        "direction": aa["direction"],
        "axis": result["axis"],
        "setting": {**slider, **result["setting"]},
        "count": result["qualified"],
        "decision": result["decision"],
        "wins": result["wins"],
        "risks": result["risks"],
        "metrics": result["metrics"],
        "forecast": prior,
        "check": check_batch(prior, result["metrics"]),
    }
    observations = [
        {k: g[k] for k in ("metrics", "risks", "win", "min_gain_pp", "drift_pp")}
        for g in result["groups"]
    ]
    # Use one matching context for the entire file. A losing group must never
    # be filtered out of an otherwise matching batch based on its outcome.
    data = {
        "item": item,
        "reference": reference(aa["anchor"], plan["profile"]),
        "observations": observations,
        "minimum_pp": result["minimum_pp"],
        "stamps": stamps,
        "baseline_stamps": _stamps(original),
    }
    payload = _dump(data)
    if old and old[0] != "stale" and old[2] == payload:
        return _detail(db, data, old[0])
    excluded = old[1] if old else 0
    state = "disabled" if excluded else "active"
    if not excluded and busy(db, vehicle, stamps, excluding=rid):
        state = "duplicate"
    completed = (
        int(datetime.fromisoformat(item["started_at"]).timestamp() * 1e9) + evidence[-1]["end_ns"]
    )
    db.execute(
        """INSERT INTO guided_batches(recording,vehicle,ordinal,label,completed,enrolled,state,excluded,payload)
           VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(recording) DO UPDATE SET
           vehicle=excluded.vehicle,ordinal=excluded.ordinal,label=excluded.label,completed=excluded.completed,
           enrolled=excluded.enrolled,state=excluded.state,payload=excluded.payload""",
        (
            rid,
            vehicle,
            aa["car"]["ordinal"],
            plan["profile"],
            completed,
            time.time_ns(),
            state,
            excluded,
            payload,
        ),
    )
    # A/A labels are dependencies, but its passes are not votes. Many retests
    # can share the original A/A file without sharing any A/B/A evidence.
    db.execute("DELETE FROM guided_sources WHERE recording=?", (rid,))
    db.executemany(
        "INSERT INTO guided_sources(recording,source,visit,stamp) VALUES(?,?,?,?)",
        [(rid, plan["baseline_id"], row["visit_id"], None) for row in original]
        + [(rid, rid, row["visit_id"], stamp) for row, stamp in zip(evidence, stamps, strict=True)],
    )
    return _detail(db, data, state)


def sync(trial, plan, aa, original, evidence, slider, result):
    """Reopening is read-only. Enroll an intact batch, including no-gain and cost outcomes."""
    eligible = (
        result["confirmed"]
        and result["integrity"]
        and result["decision"] in ("keep_b", "restore_a")
        and result["qualified"] >= MIN_TRIALS
        and result["qualified"] == len(result["groups"])
        and all(g["status"] == "accepted" for g in result["groups"])
        and not (set(result["blockers"]) - {"risk", "no_effect"})
    )
    with _open() as db:
        db.execute("BEGIN IMMEDIATE" if result["confirmed"] else "BEGIN")
        old = db.execute(
            "SELECT state,excluded,payload FROM guided_batches WHERE recording=?", (trial.id,)
        ).fetchone()
        if eligible:
            saved = _record(db, trial, plan, aa, original, evidence, slider, result, old)
            return {
                key: saved[key]
                for key in (
                    "state",
                    "enabled",
                    "profile",
                    "count",
                    "forecast",
                    "check",
                    "effects",
                    "combined_decision",
                )
            }
        state = old[0] if old else "pending"
        if result["confirmed"]:
            if old:
                db.execute("UPDATE guided_batches SET state='stale' WHERE recording=?", (trial.id,))
            state = "stale" if old else "ineligible"
        return {
            "state": state,
            "enabled": state == "active",
            "combined_decision": "restore_a" if result["decision"] == "restore_a" else "hold",
            "profile": plan["profile"],
            "count": json.loads(old[2])["item"]["count"] if old else 0,
            "forecast": None,
            "check": None,
            "effects": None,
        }


def batches(ordinal, limit):
    with _open() as db:
        rows = db.execute(
            """SELECT payload,state FROM guided_batches
                            WHERE (? IS NULL OR ordinal=?) ORDER BY completed DESC,recording DESC LIMIT ?""",
            (ordinal, ordinal, limit),
        )
        return [_item(json.loads(payload), state) for payload, state in rows]


def batch(rid, enabled=None):
    with _open() as db:
        db.execute("BEGIN" if enabled is None else "BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT vehicle,state,payload FROM guided_batches WHERE recording=?", (rid,)
        ).fetchone()
        if not row:
            return None
        vehicle, state, raw = row
        data = json.loads(raw)
        if enabled is not None:
            if state == "stale":
                raise RuntimeError("Reconfirm this recording before changing enrollment")
            if enabled and busy(db, vehicle, data["stamps"], excluding=rid):
                raise RuntimeError("A pass is active in another trial")
            wanted = "active" if enabled else "disabled"
            if wanted != state:
                state = wanted
                db.execute(
                    "UPDATE guided_batches SET state=?,excluded=?,enrolled=? WHERE recording=?",
                    (state, int(not enabled), time.time_ns(), rid),
                )
        return _detail(db, data, state)
