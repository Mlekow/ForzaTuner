"""Evidence-bound, reversible enrollment of local A/B/A trials.

The journal is append-only. The small secondary index only contains verified
trials. All reservations and journal writes are made in a single transaction.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from itertools import pairwise

from src.tuning.attribution import ADVICE
from src.tuning.effects import (
    ARMS,
    check_forecast,
    comparable_reference,
    demo_effects,
    engaged,
    fingerprint,
    mark,
    observe,
    summarize,
)
from src.tuning.priorities import repeated_pattern

from .baselines import _open, vehicle_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS trial_effects (
    trial_id INTEGER PRIMARY KEY REFERENCES trials(id),
    vehicle TEXT NOT NULL, label TEXT NOT NULL, enabled INTEGER NOT NULL,
    completed INTEGER NOT NULL, enrolled INTEGER NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL, restored TEXT NOT NULL,
    summary TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS effects_vehicle ON trial_effects(vehicle,label,enabled,completed);
"""


def _receipt(db, r):
    c = r["corner"]
    row = db.execute(
        """SELECT label,verdict FROM response_bends
        WHERE vehicle=? AND run=? AND start_ms=? AND end_ms=?""",
        (vehicle_key(r["car"]), r["run_id"], c["start_ms"], c["end_ms"]),
    ).fetchone()
    if not row:
        return None
    receipt = json.loads(row[1]).get("_trial")
    return {**receipt, "label": row[0]} if receipt else None


def _verify(db, runs, arms):
    receipts = [_receipt(db, runs[k]) for k in arms]
    if not all(receipts):
        return "unknown", []
    if any(fingerprint(runs[k]["corner"]) != p["stamp"] for k, p in zip(arms, receipts, strict=True)):
        return "mismatch", []
    if len({p["label"] for p in receipts}) != 1:
        return "profile", []
    if any(a["at"] >= b["at"] for a, b in pairwise(receipts)):
        return "order", []
    return None, receipts


def _busy(db, vehicle, stamps):
    # A receiver-side stamp includes clock boundaries, route and measured values.
    # A new run UUID on its own cannot promote the same replay to a new vote.
    return bool(
        db.execute(
            """SELECT 1 FROM trial_effects WHERE vehicle=? AND enabled=1 AND
       (a IN (?,?,?) OR b IN (?,?,?) OR restored IN (?,?,?)) LIMIT 1""",
            (vehicle, *stamps, *stamps, *stamps),
        ).fetchone()
    )


def _reference(run):
    """Only fields needed to match new trials. Never nest prior forecasts."""
    c = run["corner"]
    slim = {k: v for k, v in c.items() if k != "benchmark"}
    slim["benchmark"] = {"label": c["benchmark"]["label"]}
    return {**run, "corner": slim}


def _estimate(db, ref, *, until=None, skip=(), as_of=None):
    label = ref["corner"]["benchmark"]["label"]
    rows = db.execute(
        """SELECT trial_id,a,b,restored,summary FROM trial_effects
        WHERE vehicle=? AND label=? AND enabled=1 AND (? IS NULL OR completed<?)
        AND (? IS NULL OR enrolled<?)
        ORDER BY trial_id DESC""",
        (vehicle_key(ref["car"]), label, until, until, as_of, as_of),
    )
    matching = []
    for tid, one, two, three, summary in rows:
        if any(value in skip for value in (one, two, three)):
            continue
        data = json.loads(summary)
        if comparable_reference(ref, data["reference"]) and engaged(
            data["setting"]["parameter"], [ref["corner"]]
        ):
            matching.append({"id": tid, "setting": data["setting"], "observation": data["observation"]})
    return summarize(matching, ref["corner"]["bias"], label)


def _observation(runs, result, error, receipts):
    obs = observe(runs, result, [p["grid"] for p in receipts])
    if error:
        return mark(obs, error)
    # Matched local body response is available only after the receiver lookup.
    # Don't leave a conflicting optimistic headline on a costly B pass.
    check = result["return_check"]
    if check["status"] == "candidate" and obs["risks"]:
        check.update(status="tradeoff", advice=ADVICE["tradeoff"])
    return obs


def enrich(runs, result):
    """Supply a preview or an as-of estimate for a fresh matched unchanged pair."""
    if not result["comparable"]:
        return result
    demo = runs["a"]["demo"]
    if "restored" in runs:
        if demo:
            result["observation"] = mark(observe(runs, result), "demo")
        elif all(len(runs[k]["run_id"]) == 32 for k in ARMS):
            with _open() as db:
                db.execute("BEGIN")
                result["observation"] = _observation(runs, result, *_verify(db, runs, ARMS))
        return result
    decision = result["attribution"]
    a, b = runs["a"], runs["b"]
    if (
        runs["intent"] != "repeat"
        or not decision["matched"]
        or decision["status"] not in ("front_arb", "rear_arb", "setup_test", "personal_test", "hold")
        or not repeated_pattern(a["corner"], b["corner"], result["delta"])
    ):
        return result
    if demo:
        if (a["run_id"], b["run_id"], a["corner"]["bias"]) == ("sample-a", "sample-a2", "front"):
            result["effects"] = demo_effects()
        return result
    if not all(len(r["run_id"]) == 32 for r in (a, b)):
        return result
    with _open() as db:
        db.execute("BEGIN")
        error, proof = _verify(db, runs, ("a", "b"))
        if error:
            if decision.get("adjustment"):
                decision.update(
                    status="personal_hold",
                    adjustment=None,
                    advice="Capture two fresh verified passes before testing a setting.",
                )
            return result
        effects = _estimate(
            db, a, until=proof[0]["at"], as_of=proof[0]["at"], skip=[p["stamp"] for p in proof]
        )
    if effects:
        result["effects"] = effects
        if effects["status"] != "learning":
            decision.update(
                status="effect_test" if effects["status"] == "recommend" else "effect_hold",
                adjustment=None,
                advice=effects["advice"],
            )
    return result


def save_measured(runs, result, setting, note):
    """Keep failed and no-signal results. Exclude unverified and reused passes."""
    a = runs["a"]
    vehicle = vehicle_key(a["car"])
    with _open() as db:
        db.execute("BEGIN IMMEDIATE")
        error, receipts = _verify(db, runs, ARMS)
        obs = _observation(runs, result, error, receipts)
        if obs["code"] == "preview":
            stamps = [p["stamp"] for p in receipts]
            if not setting["confirmed"]:
                obs = mark(obs, "unverified")
            elif not engaged(setting["parameter"], [runs[k]["corner"] for k in ARMS]):
                obs = mark(obs, "inactive")
            elif len(set(stamps)) != 3 or _busy(db, vehicle, stamps):
                obs = mark(obs, "reuse")
            else:
                obs = mark(obs, "used")
        evidence = {**runs, **result, "setting": setting, "observation": obs}
        tid = db.execute(
            "INSERT INTO trials(car_ordinal,change_note,evidence,created_at) VALUES (?,?,?,?)",
            (a["car"]["ordinal"], note, "{}", datetime.now().astimezone().isoformat()),
        ).lastrowid
        if obs["eligible"]:
            reference = _reference(a)
            # Evaluate before inserting. A late backfill cannot contribute to an older forecast.
            cutoff = receipts[0]["at"]
            previous = _estimate(db, reference, until=cutoff, as_of=cutoff, skip=stamps)
            forecast = check_forecast(previous, setting, obs["metrics"])
            if forecast:
                obs["forecast"] = forecast
            summary = {"setting": setting, "observation": obs, "reference": reference}
            db.execute(
                """INSERT INTO trial_effects
                         (trial_id,vehicle,label,enabled,completed,enrolled,a,b,restored,summary)
                         VALUES (?,?,?,1,?,?,?,?,?,?)""",
                (
                    tid,
                    vehicle,
                    receipts[0]["label"],
                    receipts[-1]["at"],
                    time.time_ns(),
                    *stamps,
                    json.dumps(summary, ensure_ascii=False),
                ),
            )
            evidence["effects"] = _estimate(db, reference, until=receipts[-1]["at"] + 1)
        db.execute(
            "UPDATE trials SET evidence=? WHERE id=?", (json.dumps(evidence, ensure_ascii=False), tid)
        )
        return {"id": tid, "observation": obs, "effects": evidence.get("effects")}


def trial_effects(tid, enabled=None):
    """Read current estimates or change enrollment under the same duplicate guard."""
    with _open() as db:
        db.execute("BEGIN" if enabled is None else "BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT vehicle,enabled,a,b,restored,summary FROM trial_effects
                        WHERE trial_id=?""",
            (tid,),
        ).fetchone()
        if not row:
            return None
        active = bool(row[1])
        if enabled is not None and enabled != active:
            if enabled and _busy(db, row[0], row[2:5]):
                raise ValueError("A pass is already active in another trial")
            db.execute(
                "UPDATE trial_effects SET enabled=?,enrolled=? WHERE trial_id=?",
                (enabled, time.time_ns(), tid),
            )
            active = enabled
        ref = json.loads(row[-1])["reference"]
        return {"id": tid, "enabled": active, "effects": _estimate(db, ref)}
