"""Learn a local envelope of the driver's usual response on this car.

A reference is a complete bend with multiple candidate windows. Only its
closest input match can vote. Never select a neighbor by the target output.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import deque
from itertools import pairwise
from statistics import median

from .corners import MAX_GAP_MS, MIN_CORNER_MS, find_corners, turn_direction
from .dynamics import WINDOW_MS, motion_average
from .inputs import CONTEXT_MS, MAX_INPUT_GAP_MS, speed_mismatch

MIN_BENDS = 5
MAX_BENDS = 240
MAX_NEIGHBORS = 15


class BendCollector:
    """Constant work per accepted frame except at the end of a bend.

    Wait for the detector's trailing edge guard. Never span a run, car,
    pause, clock regression or user-selected configuration boundary.
    """

    def __init__(self):
        self.run_id = None
        self.frames = deque(maxlen=14400)
        self.start = None
        self.pending = None

    def feed(self, run_id, f):
        now = f.timestamp_ms
        if self.run_id != run_id or (self.frames and now <= self.frames[-1].timestamp_ms):
            self.run_id = run_id
            self.frames.clear()
            self.start = self.pending = None
        previous = self.frames[-1] if self.frames else None
        side = turn_direction(f)
        if not previous or side != turn_direction(previous) or now - previous.timestamp_ms > MAX_GAP_MS:
            if self.start is not None and previous.timestamp_ms - self.start >= MIN_CORNER_MS:
                self.pending = self.start, previous.timestamp_ms
            self.start = now if side else None
        self.frames.append(f)
        ready = []
        if self.pending and now - self.pending[1] > MAX_INPUT_GAP_MS:
            start, _ = self.pending
            if self.frames[0].timestamp_ms < start and now - start <= 60000:
                ready.append((list(self.frames), start))
            self.pending = None
        cutoff = self.pending[0] if self.pending else self.start if self.start is not None else now
        while self.frames and self.frames[0].timestamp_ms < cutoff - CONTEXT_MS:
            self.frames.popleft()
        return ready


def _point(group, stamps, t, side):
    """Match response to input history over two adjacent 200 ms windows."""
    lo, hi = t - WINDOW_MS, t + WINDOW_MS
    if lo < stamps[0] or hi > stamps[-1]:
        return None
    window = group[bisect_right(stamps, lo) - 1 : bisect_left(stamps, hi) + 1]
    gear = window[0].gear
    if not 1 <= gear <= 10 or any(f.gear != gear or f.clutch > 25 for f in window):
        return None
    if min(f.angular_velocity_y for f in window) * max(f.angular_velocity_y for f in window) < 0:
        return None
    pre, _, _ = motion_average(window, lo, side)
    post, _, _ = motion_average(window, t, side)
    if not pre or not post or min(pre["steer_pct"], post["steer_pct"]) < 5:
        return None
    if abs(post["speed_kmh"] / pre["speed_kmh"] - 1) > 0.12:
        return None
    # A 100% steering pulse followed by release can have the same mean
    # as a held input. Preserve the input range over the observed 400 ms.
    steer = [side * f.steer * 100 / 127 for f in window[:-1]]
    values = {
        "swing": round(max(steer) - min(steer), 1),
        "direction": side,
        "gear": gear,
        "speed": post["speed_kmh"],
        "steer": post["steer_pct"],
        "steer_in": pre["steer_pct"],
        "speed_in": pre["speed_kmh"],
        "q": post["curvature"],
        "beta": post["beta_deg"],
        "phase": round((t - stamps[0]) / (stamps[-1] - stamps[0]), 3),
    }
    for key, start in (("_in", lo), ("", t)):
        brake = throttle = temp = 0.0
        for a, b in pairwise(window):
            dt = max(0, min(b.timestamp_ms, start + WINDOW_MS) - max(a.timestamp_ms, start))
            brake += a.brake * dt
            throttle += a.accel * dt
            temp += a.tire_temp.avg() * dt
        values["brake" + key] = round(brake / (2.55 * WINDOW_MS), 1)
        values["throttle" + key] = round(throttle / (2.55 * WINDOW_MS), 1)
        if not key:  # Compare tire temperature over the response window only.
            values["temp"] = round(temp / WINDOW_MS, 1)
    return values


def _exclusion(group, corner):
    if corner["bias"] != "none" or corner["event"] or sum(corner["loss_ms"].values()) >= 120:
        return "slip"
    high = 0
    for f, nxt in pairwise(group):
        if any(v < 0.04 or v > 0.96 for v in f.suspension_travel.to_dict().values()):
            return "quality"
        limit = any(
            abs(v) > 1
            for channel in (f.tire_slip_angle, f.tire_slip_ratio)
            for v in channel.to_dict().values()
        )
        high = high + nxt.timestamp_ms - f.timestamp_ms if limit else 0
        if high >= 120:
            return "slip"
    return "learned"


def extract(frames, start_ms):
    """Return a compact probe plus candidate contexts, with no world positions."""
    c = next((c for c in find_corners(frames) if c["start_ms"] == start_ms), None)
    if not c:
        return None
    group = [f for f in frames if start_ms <= f.timestamp_ms <= c["end_ms"]]
    stamps = [f.timestamp_ms for f in group]
    if (
        not c["complete"]
        or not c["clean"]
        or not c["profile"]["resolved"]
        or not c["profile"]["approach"]
        or max(b - a for a, b in pairwise(stamps)) > 80
        or any(
            speed_mismatch(f)
            or min(f.tire_temp.to_dict().values()) <= 0
            or max(f.tire_temp.to_dict().values()) >= 120
            for f in group
        )
        or not any(any(f.tire_slip_angle.to_dict().values()) for f in group)
    ):
        return c, None, [], "quality"
    side = turn_direction(group[0])
    reason = _exclusion(group, c)
    event = c["event"]
    if event:
        # Query exactly the observed onset. Never hunt for the worst residual.
        probe = _point(group, stamps, start_ms + event["offset_ms"], side)
        return c, probe, [], reason if probe else "motion"
    # Include changes of pedal regime so short power transitions are represented.
    step = max(100, c["duration_ms"] // 32)
    times = set(range(stamps[0] + WINDOW_MS, stamps[-1] - WINDOW_MS + 1, step))
    for a, b in pairwise(group):
        if abs(a.accel - b.accel) > 50 or abs(a.brake - b.brake) > 50:
            times.add(b.timestamp_ms)
        if len(times) >= 40:
            break
    points = [p for t in sorted(times) if (p := _point(group, stamps, t, side))]
    if not points:
        return c, None, [], "motion"
    probe = min(points, key=lambda p: abs(p["phase"] - 0.5))
    return c, probe, points if reason == "learned" else [], reason


def _distance(a, b):
    if a["direction"] != b["direction"] or a["gear"] != b["gear"] or abs(a["phase"] - b["phase"]) > 0.16:
        return None
    limits = {
        "swing": 16,
        "steer": 5,
        "steer_in": 6,
        "temp": 10,
        "brake": 8,
        "brake_in": 10,
        "throttle": 12,
        "throttle_in": 14,
        "phase": 0.16,
        "speed": min(10, a["speed"] * 0.08),
        "speed_in": min(10, a["speed_in"] * 0.08),
    }
    score = 0.0
    for k, limit in limits.items():
        diff = abs(a[k] - b[k]) / limit
        if diff > 1:
            return None
        score += diff * diff
    return score


def _neighbors(probe, history):
    matches = []
    for bend in reversed(history):
        best = None
        for p in bend:
            distance = _distance(probe, p)
            if distance is not None and (not best or distance < best[0]):
                best = (distance, p)
        if best:
            matches.append(best)
    matches.sort(key=lambda x: x[0])
    return [p for _, p in matches[:MAX_NEIGHBORS]]


def _band(points, key):
    values = [p[key] for p in points]
    center = median(values)
    mad = median(abs(x - center) for x in values)
    floor = max(0.7, center * 0.12) if key == "q" else 0.8
    width = max(floor, 3 * 1.4826 * mad)
    return {
        "median": round(center, 3),
        "low": round(center - width, 3),
        "high": round(center + width, 3),
    }, (width > (max(1.5, 0.35 * center) if key == "q" else 2.5))


def prepare_history(start, end, points, reason, rows):
    """Exclude exact replays, then screen each window against older similar inputs.

    A normal midpoint alone cannot admit an anomalous entry or exit window.
    An identical replay can include points previously filtered out of storage.
    """
    history = []
    for s, e, prior in rows:
        if s == start and e == end and points and all(p in points for p in prior):
            reason = "context"
        else:
            history.append(prior)
    if len(history) < MIN_BENDS or not points or reason != "learned":
        return points, reason, history
    eligible = []
    for p in points:
        peers = _neighbors(p, history)
        if len(peers) >= MIN_BENDS:
            bands = [_band(peers, key) for key in ("q", "beta")]
            if any(
                not noisy and not band["low"] <= p[key] <= band["high"]
                for key, (band, noisy) in zip(("q", "beta"), bands, strict=True)
            ):
                continue
        eligible.append(p)
    return eligible, reason if eligible else "motion", history


MESSAGES = {
    "learning": (
        "相似弯还不够。保持配置，在相近车速、挡位和踏板下多跑几个干净弯。",
        "Drive more clean bends with similar speed, gear and controls on this setup.",
    ),
    "unavailable": ("这段缺少可靠的对照窗口，保留设定。", "No reliable comparison window. Hold setup."),
    "unstable": (
        "本车历史波动偏大。分开轮胎、辅助和天气后再采集，暂不据此改车。",
        "Wide response spread. Separate tires, assists and conditions before tuning.",
    ),
    "typical": (
        "转动和向外偏角都在本车常见范围内。先复核走线和手感，保留原设定。",
        "Rotation and outward angle are typical for this car. Check line and feel before changing settings.",
    ),
    "push": (
        "同样的转向输入下，本车这次转动偏少，前轴也先滑。",
        "This car rotated less than usual for similar inputs, with front slip.",
    ),
    "rotation": (
        "本车这次转动和向外偏角都偏大，后轴也先滑。",
        "This car rotated more and pointed farther inward than usual, with rear slip.",
    ),
    "unusual": (
        "偏离本车常见范围，但轮胎与车身信号没有共同指向同一原因。检查走线和路况，暂不改车。",
        "Outside this car’s usual range without a consistent axle diagnosis. Check line and conditions first.",
    ),
    "pending": (
        "尚无该弯的基准记录。稍后重新截取，若已清空配置请复跑。",
        "No saved comparison yet. Capture again or repeat after a reset.",
    ),
}


def evaluate(corner, probe, points, reason, history, label="default", *, enabled=True, demo=False):
    """Predict from *prior* bends only. Caller may append points after this returns."""
    matched = _neighbors(probe, history) if probe else []
    status = "learning" if probe else "unavailable"
    ranges = None
    if len(matched) >= MIN_BENDS:
        q, noisy_q = _band(matched, "q")
        beta, noisy_beta = _band(matched, "beta")
        ranges = {"q": q, "beta": beta}
        supported = corner["dynamics"]["motion"]["state"] == "supported"
        if noisy_q or noisy_beta:
            status = "unstable"
        elif (
            supported
            and corner["bias"] == "front"
            and probe["q"] < q["low"]
            and probe["beta"] <= beta["high"]
        ):
            status = "push"
        elif (
            supported
            and corner["bias"] == "rear"
            and probe["q"] > q["high"]
            and probe["beta"] > beta["high"]
        ):
            status = "rotation"
        elif q["low"] <= probe["q"] <= q["high"] and beta["low"] <= probe["beta"] <= beta["high"]:
            status = "typical"
        else:
            status = "unusual"
    if not enabled:
        reason = "frozen"
    elif points and status == "unusual":
        reason = "motion"
    zh, en = MESSAGES[status]
    if status in ("push", "rotation"):
        priority = corner["dynamics"]["priorities"]
        zh += " " + priority["first_zh"]
        en += " " + priority["first"]
    return {
        "label": label,
        "stored": len(history),
        "status": status,
        "count": len(matched),
        "minimum": MIN_BENDS,
        "current": probe,
        "ranges": ranges,
        "demo": demo,
        "accepted": bool(points and reason == "learned" and enabled and not demo),
        "reason": reason,
        "advice": en,
        "advice_zh": zh,
    }
