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
   * ``Teleport`` - packets are dropped in both directions.

4. Packets up to the configured Keep-Alive payload size are always passed.
5. A monitor thread refreshes the endpoint list and releases the handle if
   the target can no longer be identified.
6. On deactivation the reader keeps forwarding briefly before the handle is
   closed, so queued packets are returned instead of discarded.

WinDivert installs a kernel driver, so the process must run elevated.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Iterable, Sequence

from core.models import Mode
from core.platform import is_admin, is_windows

from .base import NetworkError, NetworkModule
from .udp_table import pids_for_processes, ports_for_pids

LOG = logging.getLogger(__name__)

__all__ = [
    "ProcessUdpNetworkModule",
    "build_udp_filter",
    "DEFAULT_PROCESS",
    "DEFAULT_PROCESSES",
]

DEFAULT_PROCESSES = ("RobloxPlayerBeta.exe", "Windows10Universal.exe")
DEFAULT_PROCESS = DEFAULT_PROCESSES[0]
_MAX_FILTER_PORTS = 48
_RECEIVE_TIMEOUT_SECONDS = 0.05
_MAX_DRAIN_SECONDS = 0.1
_MAX_RECEIVE_RETRIES = 3
_RECEIVE_RETRY_DELAY = 0.1


def build_udp_filter(ports: Iterable[int]) -> str:
    """WinDivert filter matching the given local UDP ports in both directions.

    The filter is always port-scoped: it can never match the whole machine's
    UDP traffic, so unrelated connections (including the tooling this project
    is developed with) are never touched. Raises ``ValueError`` with no ports.
    """
    unique = sorted({int(port) for port in ports if 0 < int(port) < 65536})
    if not unique:
        raise ValueError("no UDP ports to filter")
    # WinDivert rejects oversized filters; keep the most useful subset.
    unique = unique[:_MAX_FILTER_PORTS]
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
        process_names: Sequence[str] | str = DEFAULT_PROCESSES,
        refresh_interval: float = 2.0,
    ) -> None:
        if isinstance(process_names, str):
            process_names = [process_names]
        self._names = tuple(
            name.strip() for name in process_names if name and name.strip()
        ) or DEFAULT_PROCESSES
        self._refresh_interval = max(0.5, float(refresh_interval))

        self._lock = threading.RLock()
        self._mode = Mode.FREEZE
        self._keepalive_size: int | None = None
        self._active = False
        self._stop = threading.Event()
        self._drain_until = 0.0
        self._handle: Any | None = None
        self._worker: threading.Thread | None = None
        self._monitor: threading.Thread | None = None
        self._deadline_timer: threading.Timer | None = None
        self._timed_out = False
        self._pids: set[int] = set()
        self._ports: set[int] = set()
        self._packets_seen = 0
        self._packets_held = 0
        self._keepalive_passed = 0
        self._size_counts: dict[int, int] = {}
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

    def active_process_name(self) -> str:
        """Image name of the matched process, for the status strip."""
        try:
            import psutil  # noqa: PLC0415

            for pid in self._pids:
                try:
                    return psutil.Process(pid).name() or self._names[0]
                except Exception:  # noqa: BLE001
                    continue
        except ImportError:  # pragma: no cover
            pass
        return self._names[0] if self._names else "process"

    @property
    def packets_held(self) -> int:
        return self._packets_held

    @property
    def packets_seen(self) -> int:
        return self._packets_seen

    def packet_sizes(self, limit: int = 6) -> list[tuple[int, int]]:
        """Most common UDP payload sizes: (payload bytes, packet count)."""
        return sorted(self._size_counts.items(), key=lambda item: (-item[1], item[0]))[:limit]

    @property
    def keepalive_passed(self) -> int:
        return self._keepalive_passed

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
            if self._active and not self._stop.is_set():
                self._mode = mode
                return
            if self._handle is not None or any(
                thread is not None and thread.is_alive() for thread in (self._worker, self._monitor)
            ):
                raise NetworkError("The previous network session is still stopping.", code="module")
            self._mode = mode
            self._last_error = None
            self._timed_out = False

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
                self._ensure_open(handle)
            except Exception as exc:  # noqa: BLE001 - driver/permission failures
                raise NetworkError(f"cannot open WinDivert: {exc}", code="driver") from exc

            self._handle = handle
            self._packets_held = 0
            self._packets_seen = 0
            self._keepalive_passed = 0
            self._size_counts = {}
            self._stop.clear()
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
            if (
                not self._active
                and self._handle is None
                and self._worker is None
                and self._monitor is None
            ):
                return
            # Stop the monitor immediately and let the packet worker reinject
            # anything already queued. It exits as soon as the queue is idle,
            # with a hard limit for a continuously busy connection.
            self._drain_until = time.monotonic() + _MAX_DRAIN_SECONDS
            self._stop.set()
            self.set_deadline(None)
            worker = self._worker
            monitor = self._monitor
        started = time.monotonic()
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=_MAX_DRAIN_SECONDS + _RECEIVE_TIMEOUT_SECONDS)
        # Older pydivert versions may not support recv(timeout=...), so force
        # close only if the worker did not leave on its own.
        if worker is not None and worker.is_alive():
            with self._lock:
                self._release_handle()
            if worker is not threading.current_thread():
                worker.join(timeout=1.0)
        if monitor is not None and monitor is not threading.current_thread():
            monitor.join(timeout=0.25)
        with self._lock:
            self._release_handle()
            self._active = False
            self._drain_until = 0.0
            if worker is not None and not worker.is_alive():
                self._worker = None
            if monitor is not None and not monitor.is_alive():
                self._monitor = None
        LOG.info(
            "process module deactivated (%d packets held, keep-alive <= %s passed %d, top payload sizes %s)",
            self._packets_held,
            self._keepalive_size,
            self._keepalive_passed,
            self.packet_sizes(),
        )
        LOG.info("process module stop took %.0f ms", (time.monotonic() - started) * 1000)

    def set_mode(self, mode: Mode) -> None:
        self._mode = mode
        LOG.debug("process module mode -> %s", mode.value)

    def set_keepalive_size(self, size: int | None) -> None:
        self._keepalive_size = int(size) if size and 1 <= int(size) <= 9999 else None

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def timed_out(self) -> bool:
        return self._timed_out

    def set_deadline(self, deadline: float | None) -> None:
        with self._lock:
            if self._deadline_timer is not None:
                self._deadline_timer.cancel()
                self._deadline_timer = None
            if deadline is not None and self._active and not self._stop.is_set():
                timer = threading.Timer(max(0.0, deadline - time.monotonic()), self._expire)
                timer.daemon = True
                self._deadline_timer = timer
                timer.start()

    def _expire(self) -> None:
        with self._lock:
            if threading.current_thread() is self._deadline_timer and not self._stop.is_set():
                self._timed_out = True
                self._interrupt()

    def _release_handle(self) -> None:
        if self._handle is None:
            return
        try:
            self._handle.close()
        except Exception as exc:
            if getattr(self._handle, "is_open", None) is not False:
                raise NetworkError(f"Could not release the network handle: {exc}", code="driver") from exc
        self._handle = None

    def _interrupt(self, error: str | None = None) -> None:
        """Release traffic immediately when the session can no longer continue safely."""
        self._last_error = error
        self._drain_until = 0.0
        self._stop.set()
        self.set_deadline(None)
        try:
            self._release_handle()
        except NetworkError as exc:
            self._last_error = str(exc)
            LOG.error("%s", exc)
        self._active = self._handle is not None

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
                self._ensure_open(self._handle)
            except Exception as exc:  # noqa: BLE001
                self._handle = None
                self._last_error = f"cannot reopen WinDivert: {exc}"
                LOG.exception("cannot reopen WinDivert handle")
                return None
            LOG.info("WinDivert handle opened with filter: %s", spec)
            return self._handle

    def _run(self) -> None:
        try:
            self._receive_loop()
        finally:
            with self._lock:
                self._interrupt(self._last_error)

    def _receive_loop(self) -> None:
        receive_failures = 0
        while True:
            if self._stop.is_set() and (
                self._drain_until <= 0.0
                or time.monotonic() >= self._drain_until
            ):
                break
            handle = self._open_handle()
            if handle is None:
                break
            try:
                packet = self._receive(handle)
            except TimeoutError:
                if self._stop.is_set():
                    break
                continue
            except Exception as exc:  # noqa: BLE001 - handle closed on purpose
                with self._lock:
                    stopping = self._stop.is_set()
                    if self._handle is handle:
                        try:
                            self._release_handle()
                        except NetworkError as close_error:
                            self._last_error = str(close_error)
                            break
                if stopping:
                    break
                receive_failures += 1
                self._last_error = str(exc)
                if receive_failures > _MAX_RECEIVE_RETRIES:
                    LOG.error(
                        "WinDivert receive failed after %d recovery attempts: %s",
                        _MAX_RECEIVE_RETRIES,
                        exc,
                    )
                    break
                LOG.warning(
                    "WinDivert receive failed; reopening handle (%d/%d): %s",
                    receive_failures,
                    _MAX_RECEIVE_RETRIES,
                    exc,
                )
                if self._stop.wait(_RECEIVE_RETRY_DELAY):
                    break
                continue

            try:
                self._process(handle, packet)
                receive_failures = 0
                self._last_error = None
            except Exception:  # noqa: BLE001 - never kill the worker
                LOG.exception("packet handling failed")

    @staticmethod
    def _receive(handle: Any) -> Any:
        """Receive with a short timeout so stop never waits for a packet."""
        try:
            return handle.recv(timeout=_RECEIVE_TIMEOUT_SECONDS)
        except TypeError:  # older pydivert / test doubles without timeout
            return handle.recv()

    def _process(self, handle: Any, packet: Any) -> None:
        self._packets_seen += 1
        payload = bytes(getattr(packet, "payload", b"") or b"")
        size = len(payload)
        if size and (size in self._size_counts or len(self._size_counts) < 4096):
            self._size_counts[size] = self._size_counts.get(size, 0) + 1
        if payload and self._is_keepalive(payload):
            # Count only packets the hold would otherwise have dropped, so the
            # counter really reflects heartbeat rescue, not normal traffic.
            if self._should_hold(packet):
                self._keepalive_passed += 1
                self._on_keepalive(packet, handle)
            self._send(handle, packet)
            return
        if self._should_hold(packet):
            self._packets_held += 1
            return
        self._send(handle, packet)

    def _should_hold(self, packet: Any) -> bool:
        if not self._active or self._stop.is_set():
            return False
        inbound = bool(getattr(packet, "is_inbound", False))
        raw_port = getattr(packet, "dst_port", None) if inbound else getattr(packet, "src_port", None)
        try:
            port = int(raw_port) if raw_port is not None else 0
        except (TypeError, ValueError):
            port = 0
        if self._ports and port not in self._ports:
            return False
        if self._mode is Mode.TELEPORT:
            # Teleport freezes the whole exchange: the client neither sees the
            # server nor is seen by it. On release the position snaps, which is
            # the teleport effect players expect.
            return True
        return inbound

    def _is_keepalive(self, payload: bytes) -> bool:
        """Keep-alive packets are the small payloads up to the configured size."""
        return (
            self._keepalive_size is not None
            and 0 < len(payload) <= self._keepalive_size
        )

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
    def _ensure_open(handle: Any) -> None:
        """Open the handle when the installed pydivert defers it to ``open()``.

        pydivert 4.x no longer opens in the constructor; 2.x did. Supporting
        both keeps the backend stable across environments.
        """
        opener = getattr(handle, "open", None)
        is_open = getattr(handle, "is_open", None)
        if callable(opener) and is_open is False:
            opener()

    # ------------------------------------------------------------- endpoints
    def _monitor_loop(self) -> None:
        while not self._stop.wait(self._refresh_interval):
            try:
                pids, ports = self.probe()
            except Exception:  # noqa: BLE001 - table read must not kill the thread
                LOG.warning("endpoint refresh failed", exc_info=True)
                pids, ports = set(), set()
            with self._lock:
                if self._stop.is_set():
                    break
                if not self._pids.issubset(pids) or not self._ports.issubset(ports):
                    self._pids, self._ports = set(), set()
                    self._interrupt("Lost the selected process or its UDP sockets.")
                    break
