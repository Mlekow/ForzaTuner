"""Bind factorial results to the physical route and the driving conditions of A."""

from collections import Counter

from .track_measure import _compatible
from .track_score import ENTRY_LIMITS


def _patterns(entries, control):
    """Only compare a dominant A/A response, never a single outlying template lap."""
    rejected = {p["no"] for p in control["rejected_pairs"]}
    usable = [e["visits"] for i, e in enumerate(entries) if i // 2 + 1 not in rejected]
    if not control["ready"] or not usable:
        return []
    result = []
    for visits in zip(*usable, strict=True):
        corners = [v["run"]["corner"] for v in visits]
        patterns = Counter(
            (c.get("bias"), c.get("phase"), (c.get("dynamics") or {}).get("cause"))
            if c.get("bias") in ("front", "rear")
            else ("none", None, None)
            for c in corners
        )
        key, n = patterns.most_common(1)[0]
        result.append(list(key) if n * 4 >= len(corners) * 3 else None)
    return result


def context(template, refs, control, entries):
    """Keep only what is needed for a later comparison, without frames or notes."""
    return {
        "patterns": _patterns(entries, control),
        "center_ms": control.get("center_ms"),
        "noise_ms": control["noise_ms"],
        "lap": {
            k: template[k]
            for k in ("path", "controls", "length_m", "start_kmh", "start_temp_c", "reasons")
        },
        "visits": [
            {"run": {**ref, "run_id": "route", "recorded_us": None}, "max_gap_ms": 0} for ref in refs
        ],
    }


def same_route(current, past):
    # This is reference-to-reference matching. These A laps may be from
    # the same recording or in either temporal order.
    if len(current["visits"]) != len(past["visits"]):
        return False
    if (
        current["center_ms"] is not None
        and past["center_ms"] is not None
        and (abs(current["center_ms"] - past["center_ms"]) > max(current["noise_ms"], past["noise_ms"]))
    ):
        return False
    if (
        current["patterns"]
        and past["patterns"]
        and any(
            a is not None and b is not None and a != b
            for a, b in zip(current["patterns"], past["patterns"], strict=True)
        )
    ):
        return False
    for key, limit, _ in ENTRY_LIMITS:
        x, y = current["lap"][key], past["lap"][key]
        if x is None or y is None or round(abs(x - y), 6) >= limit:
            return False
    prior = {**past, "visits": [{**v, "run": {**v["run"], "run_id": "prior"}} for v in past["visits"]]}
    return _compatible(prior, current)


def exposed(lap, parameter):
    """A gear or pedal opportunity is necessary, never proof a setting took effect."""
    if parameter.startswith("gear_"):
        return int(parameter[5:]) in lap["gears"]
    if parameter.startswith("brake_"):
        return lap["brake_max"] * 100 >= 5 * 255
    if parameter.startswith("diff_accel_") or parameter == "center_rear":
        return lap["throttle_max"] * 100 >= 20 * 255
    if parameter.startswith("diff_decel_"):
        return lap["throttle_min"] * 100 < 20 * 255
    return True


def baseline_exposed(entries, control, settings):
    """Use the same A/A sample for proposed and manually entered settings."""
    rejected = {pair["no"] for pair in control["rejected_pairs"]}
    return all(
        exposed(e["lap"], s["parameter"])
        for i, e in enumerate(entries)
        if i // 2 + 1 not in rejected
        for s in settings
    )
