"""Passive Data Out consumer and read-only enrichment for review and MCP."""

from __future__ import annotations

import asyncio
import logging
import re
from functools import lru_cache

from src.db import baselines
from src.tuning.learning import MESSAGES, BendCollector, evaluate, extract
from src.tuning.review import sample_window

logger = logging.getLogger(__name__)


class LiveLearning:
    """The event loop cuts short segments. One worker processes them in arrival order."""

    def __init__(self, revision):
        self.collector = BendCollector()
        self.revision = revision
        self._frozen = False
        self.queue = asyncio.Queue(maxsize=16)
        self.error = False
        self.lock = asyncio.Lock()

    def receive(self, run_id, frame, *, freeze=False):
        if freeze != self._frozen:
            self._frozen = freeze
            self.collector = BendCollector()
        for frames, start in self.collector.feed(run_id, frame):
            try:
                self.queue.put_nowait((run_id, frames, start, self.revision, freeze))
            except asyncio.QueueFull:
                self.error = True
                logger.warning("Baseline worker behind, skipping a bend")

    async def work(self):
        while True:
            job = await self.queue.get()
            try:
                if job is None:
                    return
                await asyncio.to_thread(baselines.record, *job)
                self.error = False
            except Exception:
                logger.exception("Unable to learn from completed bend")
                self.error = True
            finally:
                self.queue.task_done()

    async def change(self, label, enabled, reset_car=None):
        async with self.lock:
            revision = await asyncio.to_thread(baselines.configure, label, enabled, reset_car)
            self.revision = revision
            self.collector = BendCollector()


@lru_cache(maxsize=4)
def demo_verdicts(variant):
    """Illustrative controls and responses. No database or live history involved."""
    window = sample_window(variant)
    results = {}
    collector = BendCollector()
    for f in window.frames:
        for frames, start in collector.feed(window.run_id, f):
            c, probe, points, reason = extract(frames, start)
            # Fixed artificial references independent of the query's measured response.
            right = c["direction"] == "right"
            ref = {
                "swing": 18 if right else 5,
                "direction": 1 if right else -1,
                "gear": 3,
                "temp": 80,
                "steer_in": 36 if right else 46,
                "steer": 46,
                "brake_in": 0,
                "brake": 0,
                "throttle_in": 12,
                "throttle": 12 if right else 86,
                "speed": 95 if right else 105,
                "speed_in": 100 if right else 103,
                "phase": 0.24 if right else 0.54,
            }
            history = [
                [dict(ref, q=(12.4 if right else 11.2) + delta, beta=delta * 0.4)]
                for delta in (-0.4, -0.3, -0.1, 0.1, 0.3, 0.4)
            ]
            results[start, c["end_ms"]] = evaluate(c, probe, points, reason, history, "Demo", demo=True)
    return results


def _apply(c, info):
    c["benchmark"] = info
    if info["status"] in ("typical", "unusual", "unstable") and c.get("event"):
        p = c["dynamics"]["priorities"]
        p.update(next_zh=info["advice_zh"], next=info["advice"])


def attach(report):
    if not report.get("car") or not report["corners"]:
        return report
    demo = report.get("sample")
    rows = demo_verdicts(demo) if demo else baselines.lookup(report["run_id"], report["car"])
    for c in report["corners"]:
        result = rows.get((c["start_ms"], c["end_ms"]))
        if not result or not c["complete"] or not c["clean"]:
            result = evaluate(c, None, [], "quality", [], label="—", demo=bool(demo))
            if c["clean"] and c["complete"] and not demo:
                if report.get("source") == "replay":
                    result.update(
                        status="unavailable",
                        reason=None,
                        advice_zh="未找到本弯当时的基准记录。回放不会补写历史。",
                        advice="No original baseline record for this bend. Replay does not train history.",
                    )
                else:
                    zh, en = MESSAGES["pending"]
                    result.update(status="pending", reason=None, advice_zh=zh, advice=en)
        _apply(c, result)
    for issue in report.get("issues", []):
        _refresh_priority(issue["metric"], report)
    for key in ("understeer", "oversteer"):
        if key in report:
            _refresh_priority(report[key], report)
    return report


def _refresh_priority(metric, report):
    if "worst_start_ms" in metric:
        c = next(c for c in report["corners"] if c["start_ms"] == metric["worst_start_ms"])
        metric.update(priorities=c["dynamics"]["priorities"], benchmark=c["benchmark"])


def hydrate(runs):
    """Read a frozen assessment by server identity. Ignore any submitted benchmark or step."""
    for key in ("a", "b", "restored"):
        if key not in runs:
            continue
        r = runs[key]
        c = r["corner"]
        if r["demo"]:
            variant = r["run_id"].removeprefix("sample-")
            if variant not in ("a", "b", "c", "a2") or r["run_id"] != "sample-" + variant:
                continue
            rows = demo_verdicts(variant)
        else:
            # Only TelemetryStore issues UUID-hex identifiers. Legacy offline pairs have no DB history.
            if not re.fullmatch("[a-f0-9]{32}", r["run_id"]):
                continue
            rows = baselines.lookup(r["run_id"], r["car"])
        result = rows.get((c["start_ms"], c["end_ms"]))
        if not result and not r["demo"]:
            # Pending, expired and reset pins cannot bypass a personalized veto.
            c["benchmark"] = {"status": "pending"}
        if result and c.get("dynamics"):
            _apply(c, result)
    return runs
