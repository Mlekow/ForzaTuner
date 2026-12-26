"""Manual driver annotations. No telemetry, verdicts or permissions are saved here."""

import json
import sqlite3
from contextlib import closing

from . import database

SCHEMA = """
CREATE TABLE IF NOT EXISTS aa_labels (
    recording TEXT NOT NULL, visit TEXT NOT NULL, label TEXT NOT NULL,
    PRIMARY KEY(recording, visit)
);
"""


def labels(recording_id):
    with closing(sqlite3.connect(database.DB_PATH)) as db:
        rows = db.execute("SELECT visit,label FROM aa_labels WHERE recording=?", (recording_id,))
        return {key: json.loads(value) for key, value in rows}


def annotate(recording_id, visit_id, label):
    with closing(sqlite3.connect(database.DB_PATH)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT label FROM aa_labels WHERE recording=? AND visit=?", (recording_id, visit_id)
        ).fetchone()
        if (json.loads(old[0]) if old else None) == label:
            return
        # Retract dependent evidence in the same transaction as its correction.
        db.execute(
            """UPDATE guided_batches SET state='stale' WHERE recording IN (
                      SELECT recording FROM guided_sources WHERE source=? AND visit=?)""",
            (recording_id, visit_id),
        )
        # A factorial batch monitors every bend, including those outside
        # the original tuning target. A correction requires a fresh review.
        db.execute(
            """UPDATE combo_batches SET stale=1 WHERE recording=? OR recording IN
               (SELECT recording FROM combo_plans WHERE baseline=?)""",
            (recording_id, recording_id),
        )
        if label is None:
            db.execute("DELETE FROM aa_labels WHERE recording=? AND visit=?", (recording_id, visit_id))
        else:
            db.execute(
                """INSERT INTO aa_labels(recording,visit,label) VALUES(?,?,?)
                ON CONFLICT(recording,visit) DO UPDATE SET label=excluded.label""",
                (recording_id, visit_id, json.dumps(label, ensure_ascii=False)),
            )
