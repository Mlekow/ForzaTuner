"""Read-only circuit review over local recordings and the enabled per-car evidence pool."""

from functools import lru_cache
from itertools import pairwise
from threading import Lock

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import Field

from src.api import planning
from src.api import recordings as rec
from src.api.validation import Plan, StrictRequest
from src.db import aa, baselines, combos, history
from src.tuning import combinations, combo_context, factorial
from src.tuning.effects import ARMS, fingerprint
from src.tuning.laps import scan_laps
from src.tuning.matching import geometry_match
from src.tuning.recommendations import rank
from src.tuning.repeatability import _visit
from src.tuning.replay import open_replay
from src.tuning.track_measure import (
    extract_laps,
    measure_batch,
    measure_section,
    passage,
)
from src.tuning.track_score import score_track

router = APIRouter(prefix="/api/recordings")
# Serialize expensive, offline work separately from UDP, labels and recording controls.
_analysis = Lock()


class Options(StrictRequest):
    pass


class Route(StrictRequest):
    lap: int | None = Field(None, ge=0)
    first: int | None = Field(None, ge=0)
    last: int | None = Field(None, ge=0)
    confirmed: bool = False


@lru_cache(maxsize=2)
def _laps(replay):
    return scan_laps(replay)


def _compact(lap, i):
    return {
        "id": i,
        **{
            k: lap[k]
            for k in ("number", "segment", "indices", "start_ms", "end_ms", "time_ms", "reasons")
        },
    }


def _base(rid):
    replay = open_replay(rec.recorder, rid)
    if replay.info.get("validation") is not None:
        raise ValueError("Choose an ordinary reference recording")
    return replay


@router.post("/{recording_id}/track/options")
def options(recording_id: str, request: Options):
    with _analysis, rec._errors():
        replay = _base(recording_id)
        profile = baselines.status()["label"]
        label = replay.info.get("profile")
        return JSONResponse(
            {
                "profile": profile,
                "recorded_profile": label or "",
                "profile_mismatch": label not in (None, profile),
                "integrity": rec.capture_quality(replay)[0],
                "laps": [_compact(l, i) for i, l in enumerate(_laps(replay))],
            }
        )


def _select(replay, request):
    if request.lap is not None:
        laps = _laps(replay)
        if request.first is not None or request.last is not None or request.lap >= len(laps):
            raise ValueError("Select one lap or one continuous range")
        lap = laps[request.lap]
        indices = lap["indices"]
        if lap["reasons"]:
            raise ValueError("Invalid lap boundaries or telemetry")
    else:
        lap = None
        start, end = request.first, request.last
        if start is None or end is None or end >= len(replay.bends) or not 1 <= end - start < 80:
            raise ValueError("Select 2–80 consecutive bends")
        indices = list(range(start, end + 1))
    if not 2 <= len(indices) <= 80 or len({replay.bends[i][0] for i in indices}) != 1:
        raise ValueError("Select 2–80 bends in a single driving segment")
    return lap, indices


def _references(replay, indices, labels, profile):
    segment = replay.segments[replay.bends[indices[0]][0]]
    verdicts = baselines.lookup(segment.run_id, segment.car)
    if replay.info.get("profile") not in (None, profile):
        raise RuntimeError("Select the original profile")
    refs = []
    for i in indices:
        v = passage(replay, i, labels)
        if _visit(v, 1)["reasons"]:
            raise ValueError(f"Check the recording or annotations at bend {i + 1}")
        c = v["run"]["corner"]
        if verdicts.get((c["start_ms"], c["end_ms"]), {}).get("label") not in (None, profile):
            raise RuntimeError("Select the original profile")
        if any(not geometry_match(r["corner"], c)["reasons"] for r in refs):
            raise ValueError("Repeated bend in the reference. Select a single traversal")
        refs.append(history.reference(v["run"], profile))
    return refs


def _path(replay, indices):
    seg, one = replay.bends[indices[0]]
    end = replay.bends[indices[-1]][1]["end_ms"]
    start = one["start_ms"]
    step = max(1, (end - start) / 300)
    out = []
    for _, f in replay.iter_frames(seg, start, end):
        if f.timestamp_ms >= start + len(out) * step or f.timestamp_ms == end:
            out.append([f.position_x, f.position_y, f.position_z])
    return out


def _markers(trial, item):
    plan = Plan.model_validate(trial.info.get("validation"))
    if (
        trial.info["started_at"] != item["started_at"]
        or any(getattr(plan, k) != item[k] for k in ("baseline_id", "target", "profile"))
        or any(getattr(plan, k) != item["setting"][k] for k in ("parameter", "before", "after"))
        or len(plan.markers) != 3 * item["count"]
        or plan.markers[0].ns != 0
        or any(a.ns >= b.ns for a, b in pairwise(plan.markers))
        or any(
            m.arm != ARMS[i % 3] or m.value != (plan.after if m.arm == "b" else plan.before)
            for i, m in enumerate(plan.markers)
        )
    ):
        raise ValueError("Validation plan changed")
    return [m.model_dump() for m in plan.markers]


def _batch(data, completed, primary, template, refs, load_baseline, notes):
    item = data["item"]
    batch = {
        "id": item["id"],
        "setting": item["setting"],
        "completed": completed,
        "aa": [],
        "laps": [],
        "monitors": [],
        "reasons": [],
    }
    try:
        trial = open_replay(rec.recorder, item["id"])
        markers = _markers(trial, item)
        if not rec.capture_quality(trial)[0]:
            raise ValueError("Invalid trial recording")
        laps = _laps(trial) if template else []
        timed = len(laps) == len(markers)
        base, baseline = load_baseline(item["baseline_id"], timed)
        if not template:
            measure_section(batch, refs, primary, data, base, trial, markers, notes)
            return batch
        if not timed or not baseline:
            # An older P3 recording may lack lap ticks yet contain the very
            # same turns. Keep its adverse observations visible in BOTH modes.
            # Never credit this fallback with lap time, coverage or a gain.
            batch["reasons"].append("lap_aa" if timed else "counts")
            if laps:
                batch["reasons"].append("lap_incomplete")
            section = {"monitors": [], "reasons": []}
            measure_section(section, refs, primary, data, base, trial, markers, notes)
            batch["monitors"] = [m for m in section["monitors"] if m["risks"]]
            return batch
        # A/A can be shared by several target corners. Keep per-batch exclusions local.
        baseline = [{**e, "row": {**e["row"], "reasons": list(e["row"]["reasons"])}} for e in baseline]
        rows = extract_laps(trial, laps, notes(trial.id), template, refs)
        measure_batch(batch, refs, primary, data, baseline, rows, markers)
    except FileNotFoundError:
        batch["reasons"].append("missing")
    except (OSError, ValueError, RuntimeError):
        batch["reasons"].append("invalid")
    return batch


def _history(car, profile):
    with baselines._open() as db:
        db.execute("BEGIN")
        return list(history.active_evidence(db, car, profile))


def _same_profile(entries, profile):
    checked = {}
    for entry in entries:
        for v in entry["visits"]:
            if not v["run"]:
                continue
            run = v["run"]
            rid = run["run_id"]
            if rid not in checked:
                checked[rid] = baselines.lookup(rid, run["car"])
            c = run["corner"]
            hit = checked[rid].get((c["start_ms"], c["end_ms"]))
            if hit and hit.get("label") not in (None, profile):
                return False
    return True


def _combo_report(report, replay, template, refs, entries):
    # A manually selected section cannot establish the identity or the
    # absence of costs on the rest of a circuit.
    if not template:
        return {"selected": None, "plans": [], "baseline": None, "history": []}
    control = factorial.prepare(entries)
    route = combo_context.context(template, refs, control, entries)
    profile = report["profile"]
    if replay.info.get("profile") != profile or not _same_profile(entries, profile):
        control["reasons"].append("profile_mismatch")
    if not combo_context.same_route(route, route):
        control["reasons"].append("lap_data")
    lap_id = report["lap"]["id"]
    if any(pair["no"] == lap_id // 2 + 1 for pair in control["rejected_pairs"]):
        control["reasons"].append("controls")
    control["ready"] = not control["reasons"]
    active = []
    journal = []
    stale = []
    for row in combos.batches(rec.recorder, report["car"], profile):
        if not combo_context.same_route(route, row["route"]):
            continue
        if row["enabled"]:
            active.append(row)
        elif row["stale"] and not row["excluded"]:
            stale.append(row)
        journal.append(
            {
                **{
                    k: row[k]
                    for k in ("id", "started_at", "settings", "enabled", "excluded", "stale", "check")
                },
                **{k: row["result"][k] for k in ("eligible", "delta_ms", "risks", "costs")},
            }
        )
    result = combinations.recommend(report, active, noise_ms=control["noise_ms"])

    # An invalidated combination must not resurface as a fresh proposal from
    # its single sliders. The user may explicitly exclude a mistaken batch.
    def doses(settings):
        return {(s["parameter"], s["before"], s["after"]) for s in settings}

    missing = [doses(row["settings"]) for row in stale]
    for plan in result["plans"]:
        key = doses(plan["settings"])
        if not control["ready"]:
            plan["blockers"].append("baseline")
        elif not combo_context.baseline_exposed(entries, control, plan["settings"]):
            plan["blockers"].append("unengaged")
        if any(old <= key or key <= old for old in missing):
            plan["blockers"].append("stale")
        if plan["blockers"]:
            plan.update(forecast=None, action="restore" if plan["action"] == "restore" else "hold")
    result["selected"] = next(
        (i for i, p in enumerate(result["plans"]) if p["action"] in ("probe", "confirm")), None
    )
    return {
        **result,
        "baseline": control,
        "history": journal,
        "avoid": list(planning.factorial_guards([*active, *stale])),
    }


def _review(replay, request, *, experiment=None):
    if not request.confirmed or not rec.capture_quality(replay)[0]:
        raise RuntimeError("Require an intact reference and confirmed conditions")
    profile = baselines.status()["label"]
    labels = {}

    def notes(rid):
        if rid not in labels:
            labels[rid] = aa.labels(rid)
        return labels[rid]

    template, indices = _select(replay, request)
    refs = _references(replay, indices, notes(replay.id), profile)
    car = refs[0]["car"]
    version = combos.revision(car, profile)
    skip = {fingerprint(r["corner"]) for r in refs}
    matching = [[] for _ in refs]
    thresholds = [5] * len(refs)
    batches = []
    issues = []

    @lru_cache(maxsize=2)
    def baseline(rid, timed):
        base = replay if rid == replay.id else _base(rid)
        if not rec.capture_quality(base)[0] or base.info.get("profile") not in (None, profile):
            raise ValueError("Invalid A/A source")
        return base, extract_laps(base, _laps(base), notes(rid), template, refs) if timed else []

    records = _history(car, profile)
    for past, stamps, rows, data in records:
        hits = [
            j
            for j, ref in enumerate(refs)
            if not geometry_match(ref["corner"], past["corner"])["reasons"]
        ]
        if not hits:
            continue
        j = hits[0]
        rid = rows[0]["batch"] or rows[0]["id"]
        if len(hits) != 1 or not skip.isdisjoint(stamps):
            issues.append({"id": rid, "reason": "ambiguous"})
            continue
        if not history.matches(refs[j], past, rows[0]["setting"]["parameter"]):
            issues.append({"id": rid, "reason": "unmatched"})
            continue
        matching[j].extend(rows)
        if data:
            thresholds[j] = max(thresholds[j], data["minimum_pp"])
            batch = _batch(data, rows[0]["completed"], j, template, refs, baseline, notes)
            batches.append(batch)
            for reason in batch["reasons"]:
                if reason in ("missing", "invalid") or not template:
                    issues.append({"id": rid, "reason": reason})
    corners = []
    for j, ref in enumerate(refs):
        c = ref["corner"]
        axis = c["bias"] if c["bias"] in ("front", "rear") else None
        corners.append(
            {
                "no": j + 1,
                "index": indices[j],
                "axis": axis,
                "direction": c["direction"],
                "point": c["profile"]["points"][2],
                "effects": rank(matching[j], axis, profile, thresholds[j]),
            }
        )
    result = (
        score_track(corners, batches, timed=True) if template else score_track(corners, sections=batches)
    )
    path = template["path"] if template else _path(replay, indices)
    report = {
        "schema": "forzatuner-track-v1",
        "recording_id": replay.id,
        "car": car,
        "profile": profile,
        "lap": _compact(template, request.lap) if template else None,
        "path": path,
        "corners": corners,
        "issues": issues,
        **result,
    }
    entries = baseline(replay.id, True)[1] if template else []
    report["combo"] = _combo_report(report, replay, template, refs, entries)
    if template:
        reference = combos.reference_signature(replay, entries, notes(replay.id))
        report["combo"]["adaptive"] = planning.sessions(report, reference)
        if experiment is not None:
            experiment.update(
                entries=entries,
                version=version,
                labels=notes(replay.id),
                reference=reference,
                refs=refs,
                template=template,
            )
    # Do not hold a long SQLite transaction or prevent label edits while decoding.
    if (
        version != combos.revision(car, profile)
        or profile != baselines.status()["label"]
        or records != _history(car, profile)
        or any(aa.labels(rid) != old for rid, old in labels.items())
    ):
        raise RuntimeError("Evidence changed. Refresh the track report")
    return report


@router.post("/{recording_id}/track")
def review(recording_id: str, request: Route):
    with _analysis, rec._errors():
        return JSONResponse(_review(_base(recording_id), request))
