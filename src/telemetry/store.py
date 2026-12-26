"""Time-bounded FH6 telemetry. Keep the last run available after the game pauses."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from uuid import uuid4

from .packet import TelemetryData, parse_packet

STALE_AFTER = 3.0
HISTORY_SECONDS = 300


@dataclass(frozen=True)
class Window:
    frames: list[TelemetryData]
    run_id: str
    connected: bool
    age: float
    recorded_us: int | None = None

    def metadata(self) -> dict:
        source = "live" if self.connected else "last_run" if self.frames else "empty"
        return {
            "source": source,
            "connected": self.connected,
            "run_id": self.run_id,
            "recorded_us": self.recorded_us,
            "seconds_since_update": round(self.age, 2) if self.frames else None,
        }


class TelemetryStore:
    def __init__(self, history_seconds: float = HISTORY_SECONDS, fps: int = 240):
        self._lock = threading.Lock()
        self._last_update: float | None = None
        self._paused = False
        self._recorded_us = None
        self._run_id = ""
        self._history_ms = int(history_seconds * 1000)
        # The receiver retains compact datagrams. Keep only the newest decoded
        # frame for the HUD. Offline callers may supply already-decoded fixtures.
        self._latest: TelemetryData | None = None
        self._history: deque[tuple[int, bytes | TelemetryData]] = deque(
            maxlen=max(1, int(history_seconds * fps) + 1)
        )

    def update(
        self, data: TelemetryData, *, payload: bytes | None = None, now: float | None = None
    ) -> str | None:
        """Return the run ID only for a newly accepted driving frame."""
        with self._lock:
            if not data.is_race_on:
                self._paused = True
                return
            now = time.monotonic() if now is None else now
            if self._history:
                prev = self._latest
                dt = data.timestamp_ms - prev.timestamp_ms
                same_car = (prev.car_ordinal, prev.car_pi, prev.drivetrain, prev.car_class) == (
                    data.car_ordinal,
                    data.car_pi,
                    data.drivetrain,
                    data.car_class,
                )
                if same_car and dt == 0 and not self._paused:
                    return
                if (
                    self._paused
                    or not same_car
                    or dt < -200
                    or dt > 2000
                    or now - self._last_update >= STALE_AFTER
                    or data.current_race_time < prev.current_race_time - 0.5
                ):
                    self._history.clear()
                elif dt <= 0:
                    return  # duplicate or slightly out-of-order UDP datagram
            if not self._history:
                self._run_id = uuid4().hex
                self._recorded_us = time.time_ns() // 1000
            self._paused = False
            self._last_update = now
            self._latest = data
            self._history.append((data.timestamp_ms, bytes(payload) if payload is not None else data))
            while data.timestamp_ms - self._history[0][0] > self._history_ms:
                self._history.popleft()
            return self._run_id

    def _age(self) -> float:
        return time.monotonic() - self._last_update if self._last_update is not None else -1.0

    def snapshot(self, seconds: float) -> Window:
        with self._lock:
            age = self._age()
            live = not self._paused and 0 <= age < STALE_AFTER
            if not self._history or seconds <= 0:
                return Window(
                    [self._latest] if self._latest else [], self._run_id, live, age, self._recorded_us
                )
            cutoff = self._history[-1][0] - int(seconds * 1000)
            saved = []
            for stamp, value in reversed(self._history):
                if stamp < cutoff:
                    break
                saved.append(value)
            run_id, recorded = self._run_id, self._recorded_us
        # Longer reviews must never hold up UDP reception while decoding.
        frames = [parse_packet(v) if isinstance(v, bytes) else v for v in reversed(saved)]
        return Window(frames, run_id, live, age, recorded)

    def get_latest(self) -> TelemetryData | None:
        with self._lock:
            return self._latest

    def get_history(self, seconds: float = 10.0) -> list[TelemetryData]:
        return self.snapshot(seconds).frames

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return not self._paused and 0 <= self._age() < STALE_AFTER

    @property
    def seconds_since_update(self) -> float:
        with self._lock:
            return self._age()


store = TelemetryStore()
