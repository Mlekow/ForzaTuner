"""Order and charge independent short comparisons, sharing the raw evidence ledger."""

import json
from itertools import groupby

from . import combos
from .baselines import _open, vehicle_key


def template(session, base):
    with _open() as db:
        row = db.execute(
            """SELECT lap FROM adaptive_attempts JOIN combo_plans USING(recording)
               WHERE session=? AND baseline=? AND ordinal=1""",
            (session, base),
        ).fetchone()
        if not row:
            raise FileNotFoundError("No session on this baseline")
        return row[0]


def journals(recorder, base, lap, car, profile):
    """Load each accepted group once. Invalid attempts affect the budget only."""
    with _open() as db:
        rows = db.execute(
            """SELECT session,ordinal,recording,plan,state,cost,payload,stale,started_at
               FROM adaptive_attempts JOIN combo_plans USING(recording)
               LEFT JOIN combo_batches USING(recording)
               WHERE baseline=? AND lap=? AND vehicle=? AND label=?
               ORDER BY session,ordinal""",
            (base, lap, vehicle_key(car), profile),
        ).fetchall()
    for key, attempts in groupby(rows, lambda row: row[0]):
        journal = {
            "id": key,
            "rounds": [],
            "attempts": [],
            "extra_laps": 0,
            "pending_id": None,
            "stale": False,
        }
        for _, ordinal, rid, raw, state, cost, batch, stale, started in attempts:
            plan = json.loads(raw)
            if ordinal == 1:
                journal.update(config=plan["config"], settings=plan["settings"], started_at=started)
            journal["attempts"].append({"id": rid, "state": state, "cost": cost})
            if state == "pending":
                journal["pending_id"] = rid
            elif state == "active":
                data = json.loads(batch)
                if stale or data["files"] != combos.file_state(recorder, base, rid):
                    journal["stale"] = True
                # Full corner telemetry is available by reopening the contributing round.
                result = {
                    k: v
                    for k, v in data["result"].items()
                    if k not in ("corners", "incumbent_corners", "rejected_pairs")
                }
                journal["rounds"].append(
                    {
                        "id": rid,
                        "order": plan["schedule"],
                        "incumbent": plan["incumbent"],
                        "candidate": plan["candidate"],
                        "result": result,
                    }
                )
            else:
                journal["extra_laps"] += cost
        yield journal


def finish(rid, vehicle, completed, payload, stamps, *, confirmed, discard, laps):
    """A rejected, duplicated or explicitly disturbed attempt spends laps but has no vote."""
    with _open() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT state FROM adaptive_attempts WHERE recording=?", (rid,)).fetchone()
        if not row:
            raise FileNotFoundError
        state = row[0]
        if discard:
            if state != "pending":
                raise RuntimeError("Only pending trials can be discarded")
            state = "discarded"
        elif state in ("pending", "active"):
            state = combos._enroll(db, rid, vehicle, completed, payload, stamps, confirmed)
        if row[0] == "pending" and state in ("active", "invalid", "duplicate", "discarded"):
            db.execute(
                "UPDATE adaptive_attempts SET state=?,cost=? WHERE recording=?", (state, laps, rid)
            )
        return state
