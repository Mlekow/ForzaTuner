"""Local factorial journal. A prospective receipt is separate from the later result."""

import json
import time
from hashlib import sha256

from . import history
from .baselines import _open, vehicle_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS combo_plans (
    recording TEXT PRIMARY KEY, vehicle TEXT NOT NULL, label TEXT NOT NULL,
    baseline TEXT NOT NULL, started_at TEXT NOT NULL, plan TEXT NOT NULL,
    reference TEXT NOT NULL, forecast TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS combo_vehicle ON combo_plans(vehicle,label);
CREATE TABLE IF NOT EXISTS combo_batches (
    recording TEXT PRIMARY KEY REFERENCES combo_plans(recording),
    completed INTEGER NOT NULL, updated INTEGER NOT NULL,
    enabled INTEGER NOT NULL, stale INTEGER NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS combo_sources (
    recording TEXT NOT NULL REFERENCES combo_batches(recording), stamp TEXT NOT NULL,
    PRIMARY KEY (recording,stamp)
);
CREATE INDEX IF NOT EXISTS combo_stamp ON combo_sources(stamp);

-- Adaptive rounds share the immutable recording receipt and duplicate guard.
-- They never serve as independent factorial batches.
CREATE TABLE IF NOT EXISTS adaptive_attempts (
    recording TEXT PRIMARY KEY REFERENCES combo_plans(recording),
    session TEXT NOT NULL, ordinal INTEGER NOT NULL, lap INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending', cost INTEGER NOT NULL DEFAULT 0,
    UNIQUE(session,ordinal)
);
CREATE INDEX IF NOT EXISTS adaptive_lap ON adaptive_attempts(lap);
CREATE INDEX IF NOT EXISTS combo_baseline ON combo_plans(baseline);

"""


def _dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def signature(value):
    return sha256(_dump(value).encode()).hexdigest()


def reference_signature(base, entries, labels):
    # Include both the original population (even rejected slots) and the
    # full-lap controls. A later A/A edit must never lower the frozen threshold.
    return signature(
        [base.info["started_at"], labels, [(e["lap"], e["row"], e["stamps"]) for e in entries]]
    )


def _revision(db, car, profile):
    """Track mutations of all three journals without holding a lock while decoding."""
    args = vehicle_key(car), profile
    return signature(
        [
            db.execute("SELECT label,revision FROM learning_config WHERE id=1").fetchone(),
            db.execute(
                "SELECT trial_id,enabled,enrolled FROM trial_effects WHERE vehicle=? AND label=? ORDER BY trial_id",
                args,
            ).fetchall(),
            db.execute(
                "SELECT recording,state,enrolled FROM guided_batches WHERE vehicle=? AND label=? ORDER BY recording",
                args,
            ).fetchall(),
            db.execute(
                """SELECT recording,updated,enabled,stale FROM combo_batches JOIN combo_plans USING(recording)
                   WHERE vehicle=? AND label=? ORDER BY recording""",
                args,
            ).fetchall(),
        ]
    )


def revision(car, profile):
    with _open() as db:
        db.execute("BEGIN")
        return _revision(db, car, profile)


def file_state(recorder, base, trial):
    """Notice changed files without scanning hours of telemetry on every lookup."""
    result = []
    try:
        for rid in (base, trial):
            path = recorder.recording_path(rid)
            stat = path.stat()
            sidecar = path.with_suffix(".fh6raw.json")
            if sidecar.is_symlink():
                return None
            result.append([stat.st_size, stat.st_mtime_ns, sha256(sidecar.read_bytes()).hexdigest()])
    except (OSError, RuntimeError):
        return None
    return result


def batches(recorder, car, profile):
    with _open() as db:
        rows = db.execute(
            """SELECT recording,started_at,completed,enabled,stale,payload,baseline
                          FROM combo_batches JOIN combo_plans USING(recording)
                          WHERE vehicle=? AND label=? AND recording NOT IN (SELECT recording FROM adaptive_attempts)
                          ORDER BY completed DESC,recording""",
            (vehicle_key(car), profile),
        ).fetchall()
    for rid, started, completed, enabled, stale, raw, base in rows:
        item = json.loads(raw)
        stale = bool(stale or item["files"] != file_state(recorder, base, rid))
        yield {
            **item,
            "excluded": not enabled,
            "id": rid,
            "started_at": started,
            "completed": completed,
            "enabled": bool(enabled and not stale),
            "stale": bool(stale),
        }


def start(recorder, car, plan, reference, forecast, revision):
    started = None
    try:
        with _open() as db:
            db.execute("BEGIN IMMEDIATE")
            if revision != _revision(db, car, plan["profile"]):
                raise RuntimeError("History changed. Recheck the track report")
            started = recorder.start(validation=plan)
            db.execute(
                "INSERT INTO combo_plans VALUES(?,?,?,?,?,?,?,?)",
                (
                    started["id"],
                    vehicle_key(car),
                    plan["profile"],
                    plan["baseline_id"],
                    started["started_at"],
                    _dump(plan),
                    reference,
                    _dump(forecast),
                ),
            )
            if plan["kind"] == "adaptive":
                db.execute(
                    "INSERT INTO adaptive_attempts(recording,session,ordinal,lap) VALUES(?,?,?,?)",
                    (started["id"], plan["session_id"], plan["round"], plan["lap"]),
                )
        return started
    except Exception:
        if started:
            recorder.stop()
        raise


def advance(recorder, rid, plan, arm, value):
    """Preserve the original marker list independently of the exported sidecar."""
    with _open() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT plan FROM combo_plans WHERE recording=?", (rid,)).fetchone()
        if not row or row[0] != _dump(plan):
            raise RuntimeError("No matching live combination trial")
        state = recorder.mark_stage(rid, len(plan["markers"]), arm, value)
        db.execute("UPDATE combo_plans SET plan=? WHERE recording=?", (_dump(state["validation"]), rid))
        return state


def receipt(trial):
    with _open() as db:
        row = db.execute(
            """SELECT plan,started_at,reference,forecast,vehicle FROM combo_plans
                        WHERE recording=?""",
            (trial.id,),
        ).fetchone()
    if not row:
        raise ValueError("No local factorial recording receipt")
    if row[1] != trial.info["started_at"] or row[0] != _dump(trial.info.get("validation")):
        with _open() as db:
            db.execute(
                "UPDATE combo_batches SET stale=1,updated=? WHERE recording=?",
                (time.time_ns(), trial.id),
            )
        raise RuntimeError("Recording plan or markers differ from their original readings")
    return json.loads(row[0]), row[2], json.loads(row[3]), row[4]


def _reuse(db, vehicle, rid, stamps):
    if not stamps or len(stamps) != len(set(stamps)):
        return True
    # 54 stages × 80 corners can exceed SQLite's parameter limit. A previously
    # enrolled combo remains a used sample even after it leaves the ranking.
    for start in range(0, len(stamps), 400):
        group = stamps[start : start + 400]
        if history.busy(db, vehicle, group, combo_id=rid):
            return True
        marks = ",".join("?" for _ in group)
        if db.execute(
            f"""SELECT 1 FROM combo_sources s JOIN combo_plans USING(recording)
                   WHERE vehicle=? AND recording!=? AND stamp IN ({marks}) LIMIT 1""",
            (vehicle, rid, *group),
        ).fetchone():
            return True
    return False


def enroll(rid, vehicle, completed, payload, stamps, confirmed):
    """Idempotent, whole-batch admission. Reopening a report never re-enables it."""
    with _open() as db:
        db.execute("BEGIN IMMEDIATE")
        return _enroll(db, rid, vehicle, completed, payload, stamps, confirmed)


def _enroll(db, rid, vehicle, completed, payload, stamps, confirmed):
    old = db.execute(
        "SELECT enabled,stale,payload FROM combo_batches WHERE recording=?", (rid,)
    ).fetchone()
    raw = _dump(payload)
    if not payload["result"]["eligible"] or (old and old[2] != raw):
        if old:
            db.execute(
                "UPDATE combo_batches SET stale=1,updated=? WHERE recording=?", (time.time_ns(), rid)
            )
        return "stale" if old else "invalid"
    if old and not old[1]:
        return "active" if old[0] else "excluded"
    if not confirmed:
        return "stale" if old else "preview"
    if _reuse(db, vehicle, rid, stamps):
        return "duplicate"
    if old:
        db.execute("UPDATE combo_batches SET stale=0,updated=? WHERE recording=?", (time.time_ns(), rid))
        return "active" if old[0] else "excluded"
    db.execute("INSERT INTO combo_batches VALUES(?,?,?,1,0,?)", (rid, completed, time.time_ns(), raw))
    db.executemany("INSERT INTO combo_sources VALUES(?,?)", ((rid, s) for s in stamps))
    return "active"


def toggle(recorder, rid, enabled):
    with _open() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT vehicle,enabled,stale,payload,baseline FROM combo_batches JOIN combo_plans
                          USING(recording) WHERE recording=? AND recording NOT IN (SELECT recording FROM adaptive_attempts)""",
            (rid,),
        ).fetchone()
        if not row:
            raise FileNotFoundError
        if enabled and (row[2] or json.loads(row[3])["files"] != file_state(recorder, row[4], rid)):
            raise RuntimeError("Combination baseline has changed")
        if enabled != bool(row[1]):
            if enabled:
                stamps = [
                    s for (s,) in db.execute("SELECT stamp FROM combo_sources WHERE recording=?", (rid,))
                ]
                if _reuse(db, row[0], rid, stamps):
                    raise RuntimeError("A lap is already in use")
            db.execute(
                "UPDATE combo_batches SET enabled=?,updated=? WHERE recording=?",
                (int(enabled), time.time_ns(), rid),
            )
    return {"id": rid, "enabled": enabled, "excluded": not enabled, "stale": bool(row[2])}
