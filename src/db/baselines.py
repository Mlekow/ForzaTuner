"""Local, bounded response summaries. One transaction per completed bend."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager

from src.tuning.effects import fingerprint
from src.tuning.learning import MAX_BENDS, evaluate, extract, prepare_history
from src.tuning.measurement import motion_grid

from . import database

SCHEMA = """
CREATE TABLE IF NOT EXISTS learning_config (
    id INTEGER PRIMARY KEY CHECK (id=1), enabled INTEGER NOT NULL, label TEXT NOT NULL,
    revision INTEGER NOT NULL
);
INSERT OR IGNORE INTO learning_config VALUES(1,1,'default',0);
CREATE TABLE IF NOT EXISTS response_bends (
    id INTEGER PRIMARY KEY,
    vehicle TEXT NOT NULL, label TEXT NOT NULL,
    run TEXT NOT NULL, start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL,
    verdict TEXT NOT NULL, points TEXT,
    UNIQUE(run,start_ms,end_ms)
);
CREATE INDEX IF NOT EXISTS response_history ON response_bends(vehicle,label,id);
"""


@contextmanager
def _open():
    db = sqlite3.connect(database.DB_PATH, timeout=3)
    try:
        with db:
            yield db
    finally:
        db.close()


def vehicle_key(car):
    return json.dumps([car[k] for k in ("ordinal", "class", "pi", "drivetrain")], separators=(",", ":"))


def _config(db):
    return db.execute("SELECT enabled,label,revision FROM learning_config WHERE id=1").fetchone()


def status(car=None):
    with _open() as db:
        db.execute("BEGIN")
        enabled, label, version = _config(db)
        answer = {
            "enabled": bool(enabled),
            "label": label,
            "revision": version,
            "car": car,
            "stored": 0,
            "last": None,
            "profiles": [],
        }
        if not car:
            return answer
        key = vehicle_key(car)
        profiles = db.execute(
            """SELECT label,count(points) FROM response_bends WHERE vehicle=?
                              GROUP BY label ORDER BY max(id) DESC""",
            (key,),
        ).fetchall()
        answer["profiles"] = [p[0] for p in profiles]
        answer["stored"] = dict(profiles).get(label, 0)
        last = db.execute(
            """SELECT verdict FROM response_bends WHERE vehicle=? AND label=?
                           ORDER BY id DESC LIMIT 1""",
            (key, label),
        ).fetchone()
        if last:
            answer["last"] = json.loads(last[0])["reason"]
        return answer


def configure(label, enabled, reset_car=None):
    with _open() as db:
        db.execute("BEGIN IMMEDIATE")
        active, old, revision = _config(db)
        if reset_car:
            if label != old:
                raise ValueError("Profile changed")
            db.execute(
                "DELETE FROM response_bends WHERE vehicle=? AND label=?", (vehicle_key(reset_car), label)
            )
            enabled = active
        db.execute(
            "UPDATE learning_config SET enabled=?,label=?,revision=? WHERE id=1",
            (int(enabled), label, revision + 1),
        )
        return revision + 1


def record(run_id, frames, start, revision, freeze=False):
    """Score against earlier history first. Ignore jobs superseded by pause, reset or relabel."""
    sample = extract(frames, start)
    if not sample:
        return
    c, probe, points, reason = sample
    car = frames[0].to_dict()["car"]
    if car["ordinal"] <= 0 or car["pi"] <= 0 or car["class"] == "?" or car["drivetrain"] == "unknown":
        return
    vehicle = vehicle_key(car)
    end = c["end_ms"]
    receipt = {"at": time.time_ns(), "stamp": fingerprint(c), "grid": motion_grid(frames, c)}
    with _open() as db:
        db.execute("BEGIN IMMEDIATE")
        enabled, label, current = _config(db)
        if (
            revision != current
            or db.execute(
                "SELECT 1 FROM response_bends WHERE run=? AND start_ms=? AND end_ms=?",
                (run_id, start, end),
            ).fetchone()
        ):
            return
        key = (vehicle, label)
        rows = db.execute(
            """SELECT start_ms,end_ms,points FROM response_bends
                           WHERE vehicle=? AND label=? AND points IS NOT NULL ORDER BY id""",
            key,
        ).fetchall()
        points, reason, history = prepare_history(
            start, end, points, reason, ((s, e, json.loads(payload)) for s, e, payload in rows)
        )
        result = evaluate(c, probe, points, reason, history, label, enabled=bool(enabled) and not freeze)
        db.execute(
            """INSERT INTO response_bends(vehicle,label,run,start_ms,end_ms,verdict,points)
                      VALUES(?,?,?,?,?,?,?)""",
            (
                *key,
                run_id,
                start,
                end,
                json.dumps({**result, "_trial": receipt}, ensure_ascii=False, separators=(",", ":")),
                json.dumps(points, separators=(",", ":")) if result["accepted"] else None,
            ),
        )
        # Rejected/paused observations are kept only as compact, read-only comparison evidence.
        for clause, limit in (("points IS NOT NULL", MAX_BENDS), ("points IS NULL", 240)):
            db.execute(
                f"""DELETE FROM response_bends WHERE id IN (
              SELECT id FROM response_bends WHERE vehicle=? AND label=? AND {clause}
              ORDER BY id DESC LIMIT -1 OFFSET ?)""",
                (*key, limit),
            )
        return result


def lookup(run_id, car):
    """Read frozen verdicts, never rescore a past drive against future references."""
    with _open() as db:
        rows = db.execute(
            """SELECT start_ms,end_ms,verdict FROM response_bends
                           WHERE run=? AND vehicle=?""",
            (run_id, vehicle_key(car)),
        ).fetchall()
    verdicts = {(a, b): json.loads(verdict) for a, b, verdict in rows}
    for item in verdicts.values():
        item.pop("_trial", None)
    return verdicts
