"""One evidence pool and duplicate guard for manual and guided A/B/A trials."""

import json

from src.tuning.effects import comparable_reference, engaged
from src.tuning.matching import geometry_match
from src.tuning.recommendations import rank

from .baselines import vehicle_key


def busy(db, vehicle, stamps, *, excluding=None, combo_id=None):
    # Caller holds BEGIN IMMEDIATE. A stamp includes both measured values and
    # the original game's clock. Renaming a capture cannot create a new vote.
    marks = ",".join("(?)" for _ in stamps)
    if not marks:
        raise ValueError("Missing pass identity")
    return bool(
        db.execute(
            f"""WITH evidence(stamp) AS (VALUES {marks})
           SELECT 1 FROM trial_effects WHERE vehicle=? AND enabled=1 AND
             (a IN evidence OR b IN evidence OR restored IN evidence)
           UNION ALL
           SELECT 1 FROM guided_sources s JOIN guided_batches b USING(recording)
           WHERE b.vehicle=? AND b.state='active' AND b.recording!=? AND s.stamp IN evidence
           UNION ALL
           SELECT 1 FROM combo_sources s JOIN combo_batches b USING(recording)
           JOIN combo_plans p USING(recording) WHERE p.vehicle=? AND b.enabled=1 AND b.stale=0
           AND b.recording!=? AND s.stamp IN evidence
           LIMIT 1""",
            (*stamps, vehicle, vehicle, excluding or "", vehicle, combo_id or ""),
        ).fetchone()
    )


def reference(run, profile):
    # Keep the actual input and response summaries, without nesting historical
    # benchmark verdicts or retaining unrelated driver notes.
    return {**run, "corner": {**run["corner"], "benchmark": {"label": profile}}}


def matches(query, previous, parameter):
    x, y = query["corner"], previous["corner"]
    return (
        # Older verified manual records lack the dominant phase. They still
        # have a receiver-verified onset, gear and input profile.
        ("phase" not in x or "phase" not in y or x["phase"] == y["phase"])
        and not geometry_match(x, y)["reasons"]
        and all(c.get("entry_temp_c") is not None for c in (x, y))
        and abs(x["entry_temp_c"] - y["entry_temp_c"]) < 5
        and comparable_reference(query, previous)
        and all(
            abs(x["profile"]["approach"][k] - y["profile"]["approach"][k]) <= 10
            for k in ("brake", "throttle", "steer")
        )
        and engaged(parameter, [x])
    )


def active_evidence(db, car, label, *, until=None, as_of=None):
    """Stream complete, enabled units from both journals. Never split a guided batch."""
    args = (vehicle_key(car), label, until, until, as_of, as_of)
    manual = db.execute(
        """SELECT trial_id,a,b,restored,summary,completed FROM trial_effects
           WHERE vehicle=? AND label=? AND enabled=1 AND (? IS NULL OR completed<?)
           AND (? IS NULL OR enrolled<?)""",
        args,
    )
    for tid, one, two, three, summary, completed in manual:
        data = json.loads(summary)
        row = {
            "id": tid,
            "batch": None,
            "setting": data["setting"],
            "observation": data["observation"],
            "completed": completed,
        }
        yield data["reference"], (one, two, three), [row], None
    guided = db.execute(
        """SELECT recording,completed,payload FROM guided_batches
           WHERE vehicle=? AND label=? AND state='active' AND (? IS NULL OR completed<?)
           AND (? IS NULL OR enrolled<?)""",
        args,
    )
    for rid, completed, raw in guided:
        data = json.loads(raw)
        item = data["item"]
        rows = [
            {
                "id": f"{rid}:{i}",
                "batch": rid,
                "completed": completed,
                "setting": item["setting"],
                "observation": obs,
                "forecast": item["forecast"],
            }
            for i, obs in enumerate(data["observations"], start=1)
        ]
        yield data["reference"], data["stamps"], rows, data


def estimate(db, ref, *, minimum_pp=5, until=None, skip=(), as_of=None, sources=None):
    """Compare against a matching reference, keeping each guided file intact.

    'until' bounds capture time, 'as_of' bounds enrollment time. When freezing
    a prediction collect pass identities so even a later replay cannot grade
    a model on its own evidence after the original has been disabled.
    """
    label = ref["corner"]["benchmark"]["label"]
    skip = set(skip)
    matching = []
    for past, stamps, rows, _ in active_evidence(db, ref["car"], label, until=until, as_of=as_of):
        if skip.isdisjoint(stamps) and matches(ref, past, rows[0]["setting"]["parameter"]):
            matching.extend(rows)
            if sources is not None:
                sources.update(stamps)
    return rank(matching, ref["corner"]["bias"], label, minimum_pp)
