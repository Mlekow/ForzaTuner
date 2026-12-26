"""Rebuild the next decision from a fixed A/A population and an ordered local journal."""

from src.api import recordings as rec
from src.db import combos, searches
from src.tuning import adaptive, combinations

POLICY = 1


def factorial_guards(batches):
    """Keep the exact losing subset, even when a full P5 change hides its cost."""
    for batch in batches:
        for arm in batch["result"]["arms"]:
            if batch["stale"] or arm["costs"] or arm["risks"] or arm["losses"] or arm["worse"]:
                yield {
                    "id": batch["id"],
                    "stale": batch["stale"],
                    "settings": [s for i, s in enumerate(batch["settings"]) if arm["mask"] & (1 << i)],
                    "costs": arm["costs"],
                    "risks": arm["risks"],
                    "action": "hold",
                }


def _peer_guards(sessions, own):
    """A new search cannot turn a known cost back into an unexplored dose."""
    for peer in sorted(sessions, key=lambda item: item["id"]):
        if peer["id"] == own:
            continue
        for row in peer["rounds"]:
            r = row["result"]
            for key in ("candidate", "incumbent"):
                if key == "candidate":
                    harm = r["costs"] or r["risks"] or r["delta_ms"] >= 2 * r["noise_ms"]
                else:
                    harm = r["incumbent_costs"] or r["incumbent_risks"]
                if harm:
                    dose = [
                        {**s, "after": v, "delta": round(v - s["before"], 5)}
                        for s, v in zip(peer["settings"], row[key], strict=True)
                        if s["before"] != v
                    ]
                    if dose:
                        yield {"id": row["id"], "settings": dose, "action": "hold"}


def prior(report, settings, peers, own):
    """Only import evidence inside the driver's approved axes, doses and original readings."""
    axes = {s["parameter"]: s for s in settings}

    def fits(s):
        axis = axes.get(s["parameter"])
        if not axis or axis["before"] != s["before"]:
            return False
        a, b = axis["before"], axis["after"]
        return min(a, b) <= s["after"] <= max(a, b)

    combined = report["combo"]
    plans = [p for p in combined["plans"] if all(map(fits, p["settings"]))]
    for guard in [*combined["avoid"], *_peer_guards(peers, own)]:
        if all(map(fits, guard["settings"])):
            plans.append(guard)
    for row in report["plans"]:
        if not fits(row["setting"]):
            continue
        single = combinations._single(row, combined["baseline"]["noise_ms"])
        # A lone P4 loss must be visible even when it was removed from the P5 shortlist.
        if not single["blocked"] and not single["risks"] and not single["benefits"]:
            continue
        plans.append(
            dict(
                settings=[single["setting"]],
                action="hold" if single["blocked"] else "probe",
                blockers=[],
                singles=[single],
                forecast=None,
                **{k: single[k] for k in ("costs", "risks", "benefits")},
            )
        )
    return plans


def configuration(report, reference, settings, budget, target_ms, history):
    base = report["recording_id"]
    return {
        "policy": POLICY,
        "budget": budget,
        "target_ms": target_ms,
        "noise_ms": report["combo"]["baseline"]["noise_ms"],
        "source": combos.signature(
            [base, report["lap"]["id"], report["profile"], reference, settings, history]
        ),
    }


def session(report, reference, journal, peers):
    config = journal["config"]
    settings = journal["settings"]
    baseline = report["combo"]["baseline"]
    history = prior(report, settings, peers, journal["id"])
    current = configuration(report, reference, settings, config["budget"], config["target_ms"], history)
    stale = journal["stale"] or not baseline["ready"] or config != current
    rounds = journal["rounds"]
    plan = adaptive.plan(
        settings,
        history,
        rounds if not stale else [],
        budget=config["budget"],
        target_ms=config["target_ms"],
        noise_ms=config["noise_ms"],
        spent_extra=journal["extra_laps"] + (sum(len(x["order"]) for x in rounds) if stale else 0),
    )
    plan["target_ms"] = config["target_ms"]
    pending = journal["pending_id"]
    if stale or pending:
        plan.update(
            status="pause",
            reason="stale" if stale else "pending",
            candidate=None,
            order=[],
            laps=0,
            min_laps=0,
            max_laps=0,
            needed_laps=0,
            full_laps=0,
        )
    # The token binds precisely what was shown, including the order of treatments.
    # It is recomputed on start. No supplied outcome enters the ranking.
    token = combos.signature(
        [
            journal["id"],
            config,
            journal["attempts"],
            plan,
            [] if journal["id"] else [s["id"] for s in report["combo"]["adaptive"]],
        ]
    )
    return {
        **journal,
        "stale": stale,
        "plan": plan,
        "token": token,
        "lap": report["lap"]["id"],
        "baseline_id": report["recording_id"],
    }


def sessions(report, reference):
    source = list(
        searches.journals(
            rec.recorder, report["recording_id"], report["lap"]["id"], report["car"], report["profile"]
        )
    )
    return sorted(
        (session(report, reference, j, source) for j in source),
        key=lambda s: s["started_at"],
        reverse=True,
    )


def preview(report, reference, settings, budget, target_ms):
    peers = report["combo"]["adaptive"]
    config = configuration(
        report, reference, settings, budget, target_ms, prior(report, settings, peers, None)
    )
    return session(
        report,
        reference,
        {
            "id": None,
            "config": config,
            "settings": settings,
            "attempts": [],
            "rounds": [],
            "pending_id": None,
            "extra_laps": 0,
            "stale": False,
        },
        peers,
    )
