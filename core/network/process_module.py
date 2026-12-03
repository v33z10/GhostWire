"""Real traffic-hold module: WinDivert filtered to a running process' UDP sockets.

How it works:

1. On activation the module resolves the target process name to PIDs and reads
   the system UDP endpoint table to collect that process' local ports.
2. A WinDivert handle is opened with a filter limited to those ports, so no
   other application's traffic is touched.
3. A worker thread receives matching packets and either re-injects them or
   drops them, depending on the mode and direction:

   * ``Freeze``   - inbound packets are dropped (the client stops receiving
     server updates, opponents freeze on screen).
   * ``Teleport`` - outbound packets are dropped (the server stops receiving
     your input, you appear frozen to everyone else).

4. Packets containing a configured keep-alive byte pattern are always passed.
5. A monitor thread refreshes the endpoint list; when the game opens new
   sockets the handle is reopened with the updated filter.

WinDivert installs a kernel driver, so the process must run elevated.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Iterable, Sequence

from core.models import Mode
from core.platform import is_admin, is_windows

from .base import NetworkError, NetworkModule
from .patterns import parse_pattern
from .udp_table import pids_for_processes, ports_for_pids

LOG = logging.getLogger(__name__)

__all__ = ["ProcessUdpNetworkModule", "build_udp_filter", "DEFAULT_PROCESS"]

DEFAULT_PROCESS = "RobloxPlayerBeta.exe"


def build_udp_filter(ports: Iterable[int]) -> str:
    """WinDivert filter matching the given local UDP ports in both directions.

    The filter is always port-scoped: it can never match the whole machine's
    UDP traffic, so unrelated connections (including the tooling this project
    is developed with) are never touched. Raises ``ValueError`` with no ports.
    """
    unique = sorted({int(port) for port in ports if 0 < int(port) < 65536})
    if not unique:
        raise ValueError("no UDP ports to filter")
    clauses = " or ".join(
        f"(udp.SrcPort == {port} or udp.DstPort == {port})" for port in unique
    )
    return f"udp and ({clauses})"


class ProcessUdpNetworkModule(NetworkModule):
    name = "process"
    description = "WinDivert UDP hold for a running process"
    requires_admin = True

    def __init__(
        self,
        process_names: Sequence[str] | str = (DEFAULT_PROCESS,),
        refresh_interval: float = 2.0,
    ) -> None:
        if isinstance(process_names, str):
            process_names = [process_names]
        self._names = tuple(
            name.strip() for name in process_names if name and name.strip()
        ) or (DEFAULT_PROCESS,)
        self._refresh_interval = max(0.5, float(refresh_interval))

        self._lock = threading.RLock()
        self._mode = Mode.FREEZE
        self._patterns: list[bytes] = []
        self._active = False
        self._stop = threading.Event()
        self._restart = threading.Event()
        self._handle: Any | None = None
        self._worker: threading.Thread | None = None
        self._monitor: threading.Thread | None = None
        self._pids: set[int] = set()
        self._ports: set[int] = set()
        self._packets_held = 0
        self._last_error: str | None = None

    # ------------------------------------------------------------- metadata
    @property
    def process_names(self) -> tuple[str, ...]:
        return self._names

    @property
    def ports(self) -> set[int]:
        return set(self._ports)

    @property
    def endpoint_count(self) -> int:
        return len(self._ports)

    @property
    def packets_held(self) -> int:
        return self._packets_held

    @property
    def last_error(self) -> str | None:
        return self._last_error

    @property
    def filter_spec(self) -> str:
        return build_udp_filter(self._ports)

    def describe(self) -> str:
        primary = self._names[0] if self._names else "process"
        if self._ports:
            return f"{primary} · {len(self._ports)} UDP"
        return primary

    def probe(self) -> tuple[set[int], set[int]]:
        """Read the current PIDs and UDP ports without touching WinDivert."""
        pids = pids_for_processes(self._names)
        ports = ports_for_pids(pids) if pids else set()
        return pids, ports

    # ------------------------------------------------------------- lifecycle
    def activate(self, mode: Mode) -> None:
        with self._lock:
            if self._active:
                self._mode = mode
                return
            self._mode = mode
            self._last_error = None

            if not is_windows():
                raise NetworkError("Windows is required", code="platform")
            if not is_admin():
                raise NetworkError(
                    "administrator rights are required to install the WinDivert driver",
                    code="admin",
                )
            try:
                import pydivert  # noqa: PLC0415 - optional dependency
            except ImportError as exc:
                raise NetworkError(
                    "pydivert is not installed. Run: pip install pydivert",
                    code="dependency",
                ) from exc

            pids, ports = self.probe()
            if not pids:
                raise NetworkError(
                    f"process is not running: {', '.join(self._names)}",
                    code="process",
                )
            if not ports:
                raise NetworkError(
                    "no UDP sockets found yet - join a match first",
                    code="endpoints",
                )

            self._pids = pids
            self._ports = ports
            filter_spec = build_udp_filter(ports)

            try:
                handle = pydivert.WinDivert(filter_spec)
            except Exception as exc:  # noqa: BLE001 - driver/permission failures
                raise NetworkError(f"cannot open WinDivert: {exc}", code="driver") from exc

            self._handle = handle
            self._packets_held = 0
            self._stop.clear()
            self._restart.clear()
            self._active = True
            self._worker = threading.Thread(
                target=self._run, name="ghostwire-packets", daemon=True
            )
            self._monitor = threading.Thread(
                target=self._monitor_loop, name="ghostwire-endpoints", daemon=True
            )
            self._worker.start()
            self._monitor.start()

        LOG.info(
            "process module activated: %s, mode=%s, %d UDP endpoints, filter=%s",
            ", ".join(self._names),
            mode.value,
            len(ports),
            filter_spec,
        )

    def deactivate(self) -> None:
        with self._lock:
            if not self._active and self._handle is None:
                return
            self._active = False
            self._stop.set()
            handle = self._handle
            self._handle = None
            worker = self._worker
            monitor = self._monitor
            self._worker = None
            self._monitor = None
        if handle is not None:
            self._close_handle(handle)
        for thread in (worker, monitor):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=2.0)
        LOG.info("process module deactivated (%d packets held)", self._packets_held)

    def set_mode(self, mode: Mode) -> None:
        self._mode = mode
        LOG.debug("process module mode -> %s", mode.value)

    def set_keepalive_bytes(self, patterns: Sequence[str]) -> None:
        parsed: list[bytes] = []
        for pattern in patterns:
            try:
                parsed.append(parse_pattern(pattern))
            except ValueError:
                LOG.warning("ignoring invalid keep-alive pattern: %r", pattern)
        self._patterns = parsed

    @property
    def is_active(self) -> bool:
        return self._active

    # ----------------------------------------------------------- packet loop
    def _open_handle(self) -> Any | None:
        with self._lock:
            if self._handle is not None:
                return self._handle
            if self._stop.is_set():
                return None
            ports = set(self._ports)
            if not ports:
                self._last_error = "no UDP endpoints to filter"
                return None
            try:
                spec = build_udp_filter(ports)
            except ValueError:
                self._last_error = "no UDP endpoints to filter"
                return None
            try:
                import pydivert  # noqa: PLC0415
            except ImportError:
                self._last_error = "pydivert is not installed"
                return None
            try:
                self._handle = pydivert.WinDivert(spec)
            except Exception as exc:  # noqa: BLE001
                self._last_error = f"cannot reopen WinDivert: {exc}"
                LOG.exception("cannot reopen WinDivert handle")
                return None
            LOG.info("WinDivert handle opened with filter: %s", spec)
            return self._handle

    def _run(self) -> None:
        while not self._stop.is_set():
            handle = self._open_handle()
            if handle is None:
                break
            try:
                packet = handle.recv()
            except Exception as exc:  # noqa: BLE001 - handle closed on purpose
                with self._lock:
                    self._handle = None
                if self._stop.is_set():
                    break
                if self._restart.is_set():
                    self._restart.clear()
                    continue
                self._last_error = str(exc)
                LOG.warning("WinDivert receive failed: %s", exc)
                break

            try:
                self._process(handle, packet)
            except Exception:  # noqa: BLE001 - never kill the worker
                LOG.exception("packet handling failed")

        self._active = False
        with self._lock:
            handle, self._handle = self._handle, None
        if handle is not None:
            self._close_handle(handle)

    def _process(self, handle: Any, packet: Any) -> None:
        payload = bytes(getattr(packet, "payload", b"") or b"")
        if payload and self._is_keepalive(payload):
            self._on_keepalive(packet, handle)
            self._send(handle, packet)
            return
        if self._should_hold(packet):
            self._packets_held += 1
            return
        self._send(handle, packet)

    def _should_hold(self, packet: Any) -> bool:
        if not self._active:
            return False
        inbound = bool(getattr(packet, "is_inbound", False))
        port = (
            int(getattr(packet, "dst_port", 0))
            if inbound
            else int(getattr(packet, "src_port", 0))
        )
        if self._ports and port not in self._ports:
            return False
        if self._mode is Mode.FREEZE:
            return inbound
        return bool(getattr(packet, "is_outbound", False))

    def _is_keepalive(self, payload: bytes) -> bool:
        return any(pattern and pattern in payload for pattern in self._patterns)

    def _on_keepalive(self, packet: Any, handle: Any) -> None:
        """Extension point for a game-specific heartbeat reply.

        Runs on the packet thread; keep it fast. The default implementation
        forwards the original packet unchanged.
        """
        return None

    @staticmethod
    def _send(handle: Any, packet: Any) -> None:
        try:
            handle.send(packet)
        except Exception:  # noqa: BLE001 - packet may already be gone
            LOG.debug("failed to re-inject a packet", exc_info=True)

    @staticmethod
    def _close_handle(handle: Any) -> None:
        try:
            handle.close()
        except Exception:  # noqa: BLE001 - already closed
            pass

    # ------------------------------------------------------------- endpoints
    def _monitor_loop(self) -> None:
        while not self._stop.wait(self._refresh_interval):
            try:
                pids, ports = self.probe()
            except Exception:  # noqa: BLE001 - table read must not kill the thread
                LOG.debug("endpoint refresh failed", exc_info=True)
                continue
            if not pids:
                continue
            with self._lock:
                changed = ports != self._ports
                self._pids = pids
                if ports:
                    self._ports = ports
            if changed and ports:
                LOG.info("UDP endpoints changed: %s", sorted(ports))
                self._restart.set()
                with self._lock:
                    handle = self._handle
                if handle is not None:
                    self._close_handle(handle)
