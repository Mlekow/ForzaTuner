"""UDP Listener:Receive and parse FH6 Data Out Data package """
from __future__ import annotations
import asyncio
import logging
import socket
from .packet import parse_packet, PACKET_SIZE
from .store import store

logger = logging.getLogger(__name__)


class TelemetryListener:
    """
    Asynchronous UDP listener,Bind to the specified port to receive FH6 Telemetry data.
    After parsing, write to the global TelemetryStore.
    """

    def __init__(self, host: str = "0.0.0.0", port: int = 20777):
        self.host = host
        self.port = port
        self._running = False
        self._packets_received = 0
        self._packets_parsed = 0

    async def start(self) -> None:
        self._running = True
        loop = asyncio.get_event_loop()

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setblocking(False)
        sock.bind((self.host, self.port))

        logger.info(f"Telemetry listener started: {self.host}:{self.port},Waiting for FH6 data...")
        logger.info(f"Expected packet size: {PACKET_SIZE} byte")

        try:
            while self._running:
                try:
                    data = await loop.run_in_executor(
                        None, lambda: self._recv_with_timeout(sock, 2048)
                    )
                    if data is None:
                        continue

                    self._packets_received += 1
                    telemetry = parse_packet(data)
                    if telemetry is not None:
                        self._packets_parsed += 1
                        store.update(telemetry)
                    else:
                        logger.debug(
                            f"Unable to parse packet,Size={len(data)} "
                            f"(Expect {PACKET_SIZE})"
                        )
                except Exception as e:
                    if self._running:
                        logger.warning(f"Error receiving packet: {e}")
                    await asyncio.sleep(0.1)
        finally:
            sock.close()
            logger.info("Telemetry listener stopped")

    def _recv_with_timeout(
        self, sock: socket.socket, bufsize: int, timeout: float = 0.5
    ) -> bytes | None:
        sock.settimeout(timeout)
        try:
            return sock.recv(bufsize)
        except socket.timeout:
            return None

    def stop(self) -> None:
        self._running = False

    @property
    def stats(self) -> dict:
        return {
            "packets_received": self._packets_received,
            "packets_parsed": self._packets_parsed,
            "parse_rate": (
                f"{self._packets_parsed / self._packets_received:.1%}"
                if self._packets_received > 0
                else "N/A"
            ),
            "is_connected": store.is_connected,
        }
