"""Generate and measure UDP probes between two private IPv4 loopback sockets."""

from __future__ import annotations

import heapq
import random
import secrets
import socket
from contextlib import ExitStack
from dataclasses import dataclass

from config.lab import LabProfile

PROBE_INTERVAL = 0.1
PROBE_PAYLOAD_SIZES = (64, 96)  # Inbound, outbound


@dataclass(frozen=True)
class LabStats:
    packets_in: int
    packets_out: int
    bytes_in: int
    bytes_out: int
    lost: int
    queued: int
    released: int


class TrafficLab:
    """Run on a single event loop. Closing the lab closes both probe sockets."""

    def __init__(self, profile: LabProfile, start: float, *, randomizer: random.Random | None = None) -> None:
        self.profile = profile
        self.deadline = start + profile.seconds
        self._next_probe = start
        self._random = randomizer if randomizer is not None else random.Random()
        self._pending: list[tuple[float, int]] = []
        self._payloads = tuple(secrets.token_bytes(size) for size in PROBE_PAYLOAD_SIZES)
        self._received = [0, 0]
        self._lost = 0
        self._released = 0
        self._affected = {
            "inbound": (0,),
            "outbound": (1,),
            "both": (0, 1),
        }[profile.direction]

        with ExitStack() as stack:
            endpoints = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in range(2)]
            for endpoint in endpoints:
                endpoint.bind(("127.0.0.1", 0))
            for endpoint, peer in zip(endpoints, reversed(endpoints)):
                endpoint.connect(peer.getsockname())
                endpoint.setblocking(False)
            self._endpoints = endpoints
            self._sockets = stack.pop_all()

    def tick(self, now: float) -> None:
        if now < self.deadline and now >= self._next_probe:
            # Skip missed probes if the event loop was suspended.
            self._next_probe = now + PROBE_INTERVAL
            for direction in (0, 1):
                self._generate(direction, now)
        self._release_due(now)
        self._receive()

    def flush(self) -> None:
        self._release_due(float("inf"))
        self._receive()

    @property
    def stats(self) -> LabStats:
        inbound, outbound = self._received
        return LabStats(inbound, outbound, inbound * len(self._payloads[0]), outbound * len(self._payloads[1]),
                        self._lost, len(self._pending), self._released)

    def close(self) -> None:
        self._sockets.close()
        self._pending.clear()

    def _generate(self, direction: int, now: float) -> None:
        if direction in self._affected:
            profile = self.profile
            if self._random.random() * 100 < profile.loss:
                self._lost += 1
                return
            delay = profile.delay + self._random.uniform(-profile.jitter, profile.jitter)
            if delay > 0:
                heapq.heappush(self._pending, (now + delay / 1000, direction))
                return
        self._send(direction)

    def _release_due(self, now: float) -> None:
        while self._pending and self._pending[0][0] <= now:
            _, direction = heapq.heappop(self._pending)
            self._send(direction)
            self._released += 1

    def _send(self, direction: int) -> None:
        self._endpoints[1 - direction].send(self._payloads[direction])

    def _receive(self) -> None:
        for direction, endpoint in enumerate(self._endpoints):
            # Each tick can generate two probes or release up to four seconds of queued probes.
            for _ in range(64):
                try:
                    payload = endpoint.recv(256)
                except BlockingIOError:
                    break
                if payload == self._payloads[direction]:
                    self._received[direction] += 1
