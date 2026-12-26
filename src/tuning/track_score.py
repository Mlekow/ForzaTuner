"""Prioritize a single exact change across a route, keeping lap and corner evidence separate.

The caller matches the vehicle, configuration and spatial route, and supplies
chronological A/A and staged laps. Gate times and slip percentages are local
observations only. Only independently timed whole laps produce a lap delta.
"""

from collections import Counter, defaultdict
from math import ceil, isfinite
from statistics import median

from .effects import ARMS, MIN_TRIALS
from .recommendations import DOSE
from .repeatability import TARGET

LAP_FLOOR_MS = 100
ENTRY_LIMITS = (("start_kmh", 3, "lap_entry"), ("start_temp_c", 5, "lap_temp"))


def _unique(values):
    return list(dict.fromkeys(values))


def _setting(s):
    return {
        **{k: s[k] for k in DOSE},
        "name": s.get("name", s["parameter"]),
        "name_zh": s.get("name_zh", s["parameter"]),
        "unit": s.get("unit", ""),
        "delta": round(s["after"] - s["before"], 5),
    }


def _number(v):
    return type(v) in (int, float) and isfinite(v)


def _identity(row):
    value = row.get("identity")
    return tuple(value) if isinstance(value, list) else value


def lap_conditions(rows, center=None):
    """One missing measurement invalidates its pair or triple, never close the gap."""
    reasons = [reason for r in rows for reason in r.get("reasons", ())]
    if any(
        not _number(r.get("time_ms")) or r["time_ms"] <= 0 or _identity(r) in (None, "") for r in rows
    ):
        reasons.append("lap_data")
    for key, limit, code in ENTRY_LIMITS:
        readings = [r.get(key) for r in rows]
        if center:
            readings.append(center[key])
        if not all(map(_number, readings)):
            reasons.append("lap_data")
        elif round(max(readings) - min(readings), 6) >= limit:
            reasons.append(code)
    return _unique(reasons)


def _noise(aa):
    differences, midpoints, matched, rejected = [], [], [], []
    for i in range(0, len(aa) - 1, 2):
        a, b = aa[i : i + 2]
        reasons = lap_conditions([a, b])
        if reasons:
            rejected.append({"no": i // 2 + 1, "reasons": reasons})
            continue
        matched.extend((a, b))
        differences.append(b["time_ms"] - a["time_ms"])
        midpoints.append((a["time_ms"] + b["time_ms"]) / 2)
    if len(aa) % 2:
        rejected.append({"no": len(aa) // 2 + 1, "reasons": ["pending"]})
    n = len(differences)
    if len(aa) < TARGET or n < max(5, ceil((len(aa) // 2) * 0.8)):
        return n, rejected, None, None
    center = {k: median(r[k] for r in matched) for k, _, _ in ENTRY_LIMITS}
    center["time_ms"] = median(midpoints)
    middle = median(differences)
    mad = median(abs(x - middle) for x in differences)
    limit = max(
        LAP_FLOOR_MS,
        max(map(abs, differences)),
        max(midpoints) - min(midpoints),
        median(map(abs, differences)) + 2 * mad,
    )
    # FH6 lap readings enter at 0.01 ms resolution. Keep the extra digits
    # from midpoints/MAD, but drop binary subtraction noise at the cutoff.
    return n, rejected, center, round(limit, 6)


def _triple(no, rows, center, noise):
    reasons = lap_conditions(rows, center)
    if [r.get("arm") for r in rows] != list(ARMS):
        reasons.append("lap_order")
    values = [r.get("time_ms") if _number(r.get("time_ms")) else None for r in rows]
    a, b, restored = (values + [None, None])[:3]
    delta = None
    win = loss = False
    if not reasons and center:
        midpoint = (a + restored) / 2
        if round(abs(midpoint - center["time_ms"]), 6) > noise:
            reasons.append("lap_context")
        if round(abs(restored - a), 6) > noise:
            reasons.append("lap_drift")
        if not reasons:
            delta = round(b - midpoint, 6)
            win = round(min(a, restored) - b, 6) >= 2 * noise
            loss = round(b - max(a, restored), 6) >= 2 * noise
    return {
        "no": no,
        "a_ms": a,
        "b_ms": b,
        "restored_ms": restored,
        "delta_ms": delta,
        "win": win,
        "loss": loss,
        "reasons": reasons,
    }


def _batch(batch, reused):
    aa, laps = batch.get("aa", []), batch.get("laps", [])
    reasons = list(batch.get("reasons", ()))
    if reused:
        reasons.append("lap_reuse")
    n, rejected, center, noise = _noise(aa)
    if center is None:
        reasons.append("lap_aa")
        reasons.extend(reason for row in rejected for reason in row["reasons"])
    groups = [_triple(i // 3 + 1, laps[i : i + 3], center, noise) for i in range(0, len(laps), 3)]
    if len(laps) < 3 * MIN_TRIALS:
        reasons.append("lap_sample")
    if len(laps) % 3 or any(g["reasons"] for g in groups):
        reasons.append("lap_incomplete")
        reasons.extend(reason for g in groups for reason in g["reasons"])
    # Never rescue a failed file by retaining its best-looking triples.
    accepted = groups if not reasons else []
    return {
        "id": batch["id"],
        "n": len(accepted),
        "wins": sum(g["win"] for g in accepted),
        "losses": sum(g["loss"] for g in accepted),
        "pairs": n,
        "rejected_pairs": rejected,
        "noise_ms": noise,
        "required_ms": 2 * noise if noise is not None else None,
        "reasons": _unique(reasons),
        "groups": groups,
    }


def _lap_summary(batches, covered):
    valid = [b for b in batches if b["n"]]
    values = [g["delta_ms"] for b in valid for g in b["groups"]]
    reasons = [reason for b in batches for reason in b["reasons"]]
    # A corner-only archive has no lap result to challenge the valid files.
    # A failed *timed* attempt, however, must be repeated even if every
    # remaining file is faster. Keep the accepted measurements visible.
    absent = {"missing", "counts", "lap_aa", "lap_sample"}
    if any(not b["n"] and (b["groups"] or set(b["reasons"]) - absent) for b in batches):
        reasons.append("lap_invalid")
    wins = sum(b["wins"] for b in valid)
    losses = sum(b["losses"] for b in valid)
    status = "missing"
    times = None
    if values:
        times = {
            "n": len(values),
            "median": round(median(values), 3),
            "low": min(values),
            "high": max(values),
        }
        if not wins and all(b["losses"] * 4 >= 3 * b["n"] for b in valid):
            status = "slower"
        elif not losses and all(b["wins"] * 4 >= 3 * b["n"] for b in valid):
            status = "faster" if covered else "unclear"
            if not covered:
                reasons.append("coverage")
        elif losses or any(b["wins"] * 4 >= 3 * b["n"] for b in valid):
            status = "mixed"
            reasons.append("lap_unstable")
        else:
            status = "unclear"
    return {
        "status": status,
        "n": len(values),
        "wins": wins,
        "losses": losses,
        "time_ms": times,
        "batches": batches,
        "reasons": _unique(reasons),
    }


def _observed_gain(monitor):
    if "gain" in monitor:
        return monitor["gain"] is True
    metrics = monitor.get("metrics", {})
    for key, threshold in (("front_pp", 5), ("rear_pp", 5), ("both_pp", 5), ("gate_ms", 60)):
        stat = metrics.get(key)
        if stat and stat["n"] >= MIN_TRIALS and stat["median"] <= -threshold:
            return True
    return False


def _corner(no, groups, monitors, ambiguous):
    # P3 estimates and observations on the same laps are not additional votes.
    risks = _unique(code for row in [*groups, *monitors] for code in row.get("risks", ()))
    primary = [g for g in groups if g["n"] >= MIN_TRIALS and g["status"] != "learning"]
    passive = [m for m in monitors if m["eligible"]]
    if risks or any(g["harms"] for g in groups):
        status = "risk"
    elif ambiguous:
        status = "unknown"
    elif any(g["status"] == "recommend" for g in primary):
        status = "gain"
    elif primary:
        status = "neutral"
    elif passive:
        status = "observed_gain" if any(_observed_gain(m) for m in passive) else "observed"
    else:
        status = "unknown"
    return {
        "no": no,
        "status": status,
        "covered": not ambiguous and bool(primary or passive),
        "risks": risks,
        "groups": groups,
        "monitors": monitors,
    }


def _plan(setting, cells, batches, ambiguous):
    benefits = [c["no"] for c in cells if c["status"] in ("gain", "observed_gain")]
    costs = [c["no"] for c in cells if c["status"] == "risk"]
    # A failed recording can flag a risk without establishing coverage.
    unknown = [c["no"] for c in cells if not c["covered"]]
    primary = [c["no"] for c in cells if c["status"] == "gain"]
    # A consistently neutral targeted corner is not a contradictory retest.
    unstable = [
        c["no"]
        for c in cells
        if any(
            "calibration" in g["blockers"] or ("batch" in g["blockers"] and g["wins"])
            for g in c["groups"]
        )
    ]
    lap = _lap_summary(batches, not unknown and not ambiguous)
    status = lap["status"]
    blockers = []
    if costs:
        blockers.append("risk")
    # One axis can gain while another suffers on the very same bend.
    local_gain = benefits or any(
        g["status"] == "recommend" for c in cells if c["status"] == "risk" for g in c["groups"]
    )
    if (costs and (local_gain or lap["wins"])) or (benefits and lap["losses"]):
        blockers.append("conflict")
    if unknown:
        blockers.append("coverage")
    if ambiguous:
        blockers.append("ambiguous")
    if unstable:
        blockers.append("unstable")
    if not benefits:
        blockers.append("no_gain")
    elif not primary:
        blockers.append("no_primary")
    if "lap_invalid" in lap["reasons"]:
        blockers.append("lap_invalid")
    if status != "faster" and "coverage" not in lap["reasons"]:
        blockers.append(
            {"missing": "no_laps", "mixed": "lap_mixed", "slower": "lap_loss", "unclear": "lap_noise"}[
                status
            ]
        )
    if costs or lap["losses"]:
        action = "restore"
    elif not primary:
        action = "hold"
    elif unknown or ambiguous or unstable:
        action = "corner"
    elif status == "faster" and "lap_invalid" not in blockers:
        action = "confirm"
    else:
        action = "lap"
    targets = costs or unstable or unknown or primary or benefits
    return {
        "setting": setting,
        "action": action,
        "next_no": targets[0] if targets else None,
        "coverage": len(cells) - len(unknown),
        "total": len(cells),
        "benefits": benefits,
        "costs": costs,
        "unknown": unknown,
        "blockers": blockers,
        "corners": cells,
        "lap": lap,
    }


def _priority(plan):
    # Prioritize evidence tier, then measured lap gains within that tier.
    # No sum of local gate medians or percentages enters the lap estimate.
    lap = plan["lap"]
    order = {"confirm": 0, "lap": 1, "corner": 2, "hold": 3, "restore": 4}
    scores = (
        g["score"]
        for c in plan["corners"]
        if c["status"] == "gain"
        for g in c["groups"]
        if g["status"] == "recommend"
    )
    return (
        order[plan["action"]],
        lap["time_ms"]["median"] if lap["status"] == "faster" else 0,
        -sum(c["status"] == "gain" for c in plan["corners"]),
        -len(plan["benefits"]),
        -plan["coverage"],
        -min(scores, default=0),
        tuple(plan["setting"][key] for key in DOSE),
    )


def score_track(corners, lap_batches=(), *, timed=False, sections=()):
    """Return the most informative *next test*, never an instruction to adopt B.

    Sections have already passed the caller's spatial and stage checks. They
    can establish corner coverage in range mode, never a lap time.
    """
    corners = list(corners)
    templates = [c["no"] for c in corners]
    if len(templates) != len(set(templates)):
        raise ValueError("Duplicate track corner number")
    settings, records = {}, {}
    primary, monitors, batches = defaultdict(list), defaultdict(list), defaultdict(list)
    origins = defaultdict(list)

    def remember(setting):
        dose = tuple(setting[k] for k in DOSE)
        settings.setdefault(dose, _setting(setting))
        return dose

    for c in corners:
        estimate = c.get("effects") or {}
        if estimate.get("demo"):
            continue
        for g in estimate.get("groups", ()):
            dose = remember(g)
            primary[dose, c["no"]].append({"axis": c.get("axis"), **g})
            for source in g["ids"]:
                origins[source].append((dose, c["no"]))

    # A/A is a shared control, not a new trial. A timed test lap may never
    # be reused in another dose, another group or as its own control.
    overlaps = set()
    for batch in lap_batches if timed else sections:
        rid = batch["id"]
        if rid in records and records[rid] != batch:
            overlaps.add(rid)
        records.setdefault(rid, batch)
    timed_records = records.values() if timed else ()
    ids = Counter(
        _identity(r) for b in timed_records for r in b.get("laps", ()) if _identity(r) is not None
    )
    controls = {_identity(r) for b in timed_records for r in b.get("aa", ()) if _identity(r) is not None}
    for rid, batch in records.items():
        dose = remember(batch["setting"])
        eligible = rid not in overlaps and not batch.get("reasons")
        if timed:
            aa = [_identity(r) for r in batch.get("aa", ()) if _identity(r) is not None]
            reused = (
                len(set(aa)) != len(aa)
                or rid in overlaps
                or any(ids[_identity(r)] > 1 or _identity(r) in controls for r in batch.get("laps", ()))
            )
            result = _batch(batch, reused)
            batches[dose].append(result)
            eligible = bool(result["n"])
        for m in batch.get("monitors", ()):
            usable = eligible and not m.get("reasons") and m["n"] >= MIN_TRIALS
            monitors[dose, m["no"]].append({**m, "id": rid, "eligible": usable})

    ambiguous = {row for hits in origins.values() if len(hits) > 1 for row in hits}
    plans = []
    for dose, setting in settings.items():
        cells = [
            _corner(no, primary[dose, no], monitors[dose, no], (dose, no) in ambiguous)
            for no in templates
        ]
        plans.append(
            _plan(setting, cells, batches[dose], any((dose, no) in ambiguous for no in templates))
        )
    plans.sort(key=_priority)
    selected = 0 if plans and plans[0]["action"] not in ("hold", "restore") else None
    return {"plans": plans, "selected": selected, "timed": timed}
