"""One nonblocking UDP receiver shared by REST and WebSocket clients."""

from __future__ import annotations

import asyncio
import logging
import socket

from .packet import PACKET_SIZE, parse_packet
from .store import store

logger = logging.getLogger(__name__)


class TelemetryListener:
    def __init__(self, host: str = "0.0.0.0", port: int = 20777):
        self.host = host
        self.port = port
        self._running = False
        self._packets_received = 0
        self._packets_parsed = 0
        self._last_size = None
        self._error = None
        self.on_datagram = None
        self.on_frame = None

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._error = None
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setblocking(False)
                sock.bind((self.host, self.port))
                self.port = sock.getsockname()[1]
                self._running = True
                logger.info("Listening for FH6 UDP on %s:%s", self.host, self.port)
                while self._running:
                    try:
                        data, _ = await asyncio.wait_for(loop.sock_recvfrom(sock, 65535), 1)
                    except TimeoutError:
                        continue
                    self._packets_received += 1
                    self._last_size = len(data)
                    # Keep rejected packets, duplicates and idle frames in the raw recording.
                    if self.on_datagram:
                        self.on_datagram(data)
                    frame = parse_packet(data)
                    if frame is not None:
                        self._packets_parsed += 1
                        run_id = store.update(frame, payload=data)
                        if run_id and self.on_frame:
                            self.on_frame(run_id, frame)
        except OSError as exc:
            self._error = str(exc)
            logger.error("FH6 UDP receiver stopped: %s", exc)
        finally:
            self._running = False

    def stop(self) -> None:
        self._running = False

    @property
    def stats(self) -> dict:
        return {
            "listening": self._running,
            "error": self._error,
            "port": self.port,
            "expected_bytes": PACKET_SIZE,
            "last_bytes": self._last_size,
            "packets_received": self._packets_received,
            "packets_parsed": self._packets_parsed,
            "parse_rate": (
                f"{self._packets_parsed / self._packets_received:.1%}"
                if self._packets_received
                else "N/A"
            ),
            "is_connected": store.is_connected,
        }
