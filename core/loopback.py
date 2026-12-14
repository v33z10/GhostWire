"""Exercise start, stop and the timeout using a private localhost UDP echo."""

from __future__ import annotations

import os
import socket
import threading
import time
from dataclasses import dataclass

from config.settings import Settings
from core.controller import Controller
from core.network.null_module import NullNetworkModule
from core.network.process_module import ProcessUdpNetworkModule, build_udp_filter
from core.network.udp_table import port_ownership


@dataclass(frozen=True)
class LoopbackResult:
    native: bool
    reached_before: bool
    blocked_during: bool
    reached_after: bool
    stop_ms: float
    timeout_restored: bool


class _LoopbackDriver(ProcessUdpNetworkModule):
    def __init__(self, port: int) -> None:
        super().__init__()
        self.port = port

    def scan(self) -> tuple[set[int], set[int], set[int]]:
        pids = {os.getpid()}
        found, safe = port_ownership(pids)
        return pids, found & {self.port}, safe & {self.port}

    @staticmethod
    def _filter(ports: set[int]) -> str:
        return f"loopback and ip and ({build_udp_filter(ports)})"


def run_loopback(*, native: bool = False) -> LoopbackResult:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver, socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    ) as sender:
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(0.1)
        sender.settimeout(0.15)
        address = receiver.getsockname()
        settings = Settings(mode="teleport", auto_shutdown_enabled=True, auto_shutdown_seconds=1,
                            sound_activation_enabled=False, sound_deactivation_enabled=False)
        backend = _LoopbackDriver(address[1]) if native else NullNetworkModule()
        events = []
        controller = Controller(settings, backend, None, emit=events.append)
        done = threading.Event()

        def echo() -> None:
            while not done.is_set():
                try:
                    payload, origin = receiver.recvfrom(64)
                    if native or not controller.is_active:
                        receiver.sendto(payload, origin)
                except TimeoutError:
                    continue
                except OSError:
                    return

        def exchange() -> bool:
            token = os.urandom(8)
            sender.sendto(token, address)
            try:
                while True:
                    payload, origin = sender.recvfrom(64)
                    if payload == token and origin == address:
                        return True
            except TimeoutError:
                return False

        def start() -> None:
            if not controller.start():
                raise RuntimeError(events[-1][1].get("error", "Could not start the localhost test."))

        worker = threading.Thread(target=echo, name="ghostwire-local-echo", daemon=True)
        worker.start()
        try:
            before = exchange()
            start()
            blocked = not exchange()
            started = time.monotonic()
            controller.stop("manual")
            after = exchange()
            stop_ms = (time.monotonic() - started) * 1000
            cleanup_deadline = time.monotonic() + 0.5
            if native:
                while backend._worker and backend._worker.is_alive() and time.monotonic() < cleanup_deadline:
                    time.sleep(0.01)
            start()
            deadline = time.monotonic() + 1.5
            while controller.is_active and time.monotonic() < deadline:
                controller.tick()
                time.sleep(0.02)
            timed_out = not controller.is_active and exchange()
            return LoopbackResult(native, before, blocked, after, stop_ms, timed_out)
        finally:
            if controller.is_active:
                controller.stop("shutdown")
            done.set()
            worker.join(timeout=0.25)
