"""Thread-safe shared storage of telemetry data"""
from __future__ import annotations
import threading
import time
from collections import deque
from typing import Optional
from .packet import TelemetryData


class TelemetryStore:
    """
    Maintain latest telemetry frames + Sliding window history (for trend analysis and noise reduction)
    Thread safe.
    """

    def __init__(self, history_seconds: float = 30.0, fps: int = 60):
        self._lock = threading.Lock()
        self._latest: Optional[TelemetryData] = None
        self._last_update: float = 0.0
        self._connected: bool = False
        maxlen = int(history_seconds * fps)
        self._history: deque[TelemetryData] = deque(maxlen=maxlen)

    def update(self, data: TelemetryData) -> None:
        with self._lock:
            self._latest = data
            self._last_update = time.time()
            self._connected = True
            self._history.append(data)

    def get_latest(self) -> Optional[TelemetryData]:
        with self._lock:
            return self._latest

    def get_history(self, seconds: float = 10.0) -> list[TelemetryData]:
        """Return the most recent N Seconds of history frame """
        with self._lock:
            if not self._history:
                return []
            cutoff_ms = (self._history[-1].timestamp_ms
                         - int(seconds * 1000))
            return [f for f in self._history if f.timestamp_ms >= cutoff_ms]

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._connected and (time.time() - self._last_update) < 3.0

    @property
    def seconds_since_update(self) -> float:
        with self._lock:
            return time.time() - self._last_update if self._last_update else -1.0


# Global singleton
store = TelemetryStore()
