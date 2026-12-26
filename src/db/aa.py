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
        if label is None:
            db.execute("DELETE FROM aa_labels WHERE recording=? AND visit=?", (recording_id, visit_id))
        else:
            db.execute(
                """INSERT INTO aa_labels(recording,visit,label) VALUES(?,?,?)
                ON CONFLICT(recording,visit) DO UPDATE SET label=excluded.label""",
                (recording_id, visit_id, json.dumps(label, ensure_ascii=False)),
            )
