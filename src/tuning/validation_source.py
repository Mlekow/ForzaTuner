"""A/B/A motion measurements from a new raw recording against the original A/A gates."""

from __future__ import annotations

from math import ceil, floor

from .inputs import CONTEXT_MS
from .measurement import motion_grid
from .replay import Replay
from .visits import iter_visits


def _occupied(replay, row, group, samples):
    """Include the full detector context, not just the interpolated gate times.

    A manual stage change during the approach or the turn must not relabel
    the whole visit. Keep both sides of a gap, even across a clock reset.
    """
    first, last = group[0], group[-1]
    start_ns, end_ns = first.first_ns, last.last_ns
    if samples:
        return min(start_ns, samples[0][0]), max(end_ns, samples[-1][0])

    # Failed passages have no canonical sample window. A split may have
    # several fragments. Seek only the outer edges, never bridge a pause.
    start, end = floor(first.start), ceil(last.end)
    for index in row["fragments"]:
        segment, c = replay.bends[index]
        if segment == first.segment:
            start = min(start, c["start_ms"])
        if segment == last.segment:
            end = max(end, c["end_ms"])
    for ns, _ in replay.iter_frames(first.segment, start - CONTEXT_MS, start):
        start_ns = min(start_ns, ns)
        break
    for ns, _ in replay.iter_frames(last.segment, end, end + CONTEXT_MS):
        end_ns = max(end_ns, ns)
    return start_ns, end_ns


def validation_visits(baseline_replay: Replay, target_index: int, trial_replay: Replay) -> list[dict]:
    """Use the same physical gates for the A/A baseline and every new trial.

    All indices, offsets and run identities refer to the trial. Host offsets
    are for stage assignment only. Gate duration uses the game clock.
    """
    rows = []
    for row, group, samples in iter_visits(baseline_replay, target_index, trial_replay):
        row["arrival_ns"], row["end_ns"] = _occupied(trial_replay, row, group, samples)
        row["gate_start_ns"] = group[0].gate_start_ns
        row["gate_end_ns"] = group[-1].gate_end_ns
        row["grid"] = motion_grid([f for _, f in samples], row["run"]["corner"]) if row["run"] else None
        rows.append(row)
    return rows
