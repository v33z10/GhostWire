"""Real traffic-hold module: WinDivert filtered to a running process' UDP sockets.

How it works:

1. On activation the module resolves the target process name to PIDs and reads
   the system UDP endpoint table to collect that process' local ports.
2. A WinDivert handle is opened with a filter limited to those ports, so no
   other application's traffic is touched.
3. A worker thread receives matching packets and forwards or blocks them
   according to the mode and direction:

   * ``Freeze``   - inbound packets are blocked (the client stops receiving
     server updates, opponents freeze on screen).
   * ``Teleport`` - packets are blocked in both directions.

4. Packets up to the configured Keep-Alive payload size are always passed.
5. A monitor thread checks ownership of the session's UDP ports. It narrows
   the filter if some ports disappear and stops if ownership can no longer be
   verified for any of the original ports.
6. On deactivation WinDivert stops capturing immediately. The reader returns
   a short tail of inbound updates and drains the remaining driver queue.

WinDivert installs a kernel driver, so the process must run elevated.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Any, Callable, Iterable, Sequence

from core.models import Mode
from core.platform import is_admin, is_windows

from .base import NetworkError, NetworkModule
from .packet_profile import PROFILE_SECONDS, PacketSizeProfile, PacketSizeSampler
from .udp_table import pids_for_processes, port_ownership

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
_MAX_DRAIN_SECONDS = 0.025
_RECENT_INBOUND_SECONDS = 0.25
_MAX_RECENT_INBOUND_PACKETS = 64
_MAX_SEND_FAILURES = 3
_MAX_RECEIVE_RETRIES = 3
_RECEIVE_RETRY_DELAY = 0.1
_WINDIVERT_SHUTDOWN_RECV = 1
_ERROR_NO_DATA = 232
_PROFILE_ENDPOINT_POLL = 0.25


def build_udp_filter(ports: Iterable[int], *, include_loopback_receivers: bool = False) -> str:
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
    local_inbound = " or ".join(f"udp.DstPort == {port}" for port in unique)
    local_outbound = " or ".join(f"udp.SrcPort == {port}" for port in unique)
    # WinDivert classifies localhost packets as outbound, even for the receiving process.
    receiver = "(inbound or loopback)" if include_loopback_receivers else "inbound"
    return f"udp and (({receiver} and ({local_inbound})) or (outbound and ({local_outbound})))"


class ProcessUdpNetworkModule(NetworkModule):
    name = "process"
    description = "WinDivert UDP hold for a running process"
    requires_admin = True

    def __init__(
        self,
        process_names: Sequence[str] | str = DEFAULT_PROCESSES,
        refresh_interval: float = 0.75,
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
        self._profiling = False
        self._stop = threading.Event()
        self._drain_until = 0.0
        self._recent_inbound: deque[tuple[float, Any]] = deque(maxlen=_MAX_RECENT_INBOUND_PACKETS)
        self._handle: Any | None = None
        self._rebind_requested = False
        self._worker: threading.Thread | None = None
        self._monitor: threading.Thread | None = None
        self._deadline_timer: threading.Timer | None = None
        self._timed_out = False
        self._pids: set[int] = set()
        self._ports: set[int] = set()
        self._packets_seen = 0
        self._packets_held = 0
        self._keepalive_passed = 0
        self._send_errors = 0
        self._consecutive_send_errors = 0
        self._last_stop_ms: float | None = None
        self.driver_state = "unverified"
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
    def send_errors(self) -> int:
        return self._send_errors

    @property
    def last_stop_ms(self) -> float | None:
        return self._last_stop_ms

    @property
    def last_error(self) -> str | None:
        return self._last_error

    @property
    def filter_spec(self) -> str:
        return self._filter(self._ports)

    @staticmethod
    def _filter(ports: set[int]) -> str:
        return build_udp_filter(ports)

    @staticmethod
    def eligible_count(ports: set[int]) -> int:
        return min(len(ports), _MAX_FILTER_PORTS)

    def describe(self) -> str:
        primary = self._names[0] if self._names else "process"
        if self._ports:
            return f"{primary} · {len(self._ports)} UDP"
        return primary

    def probe(self) -> tuple[set[int], set[int]]:
        pids, _, exclusive = self.scan()
        session_pids = self._pids
        if session_pids and session_pids < pids:
            # A matching process started later. Its sockets are outside this session.
            _, exclusive = port_ownership(session_pids)
        return pids, exclusive

    def scan(self) -> tuple[set[int], set[int], set[int]]:
        """Read the selected, discovered and eligible endpoints without interception."""
        pids = pids_for_processes(self._names)
        discovered, exclusive = port_ownership(pids)
        return pids, discovered, exclusive

    def profile_packet_size(
        self, mode: Mode, on_started: Callable[[float], None], *, minimum_threshold: int = 1
    ) -> PacketSizeProfile:
        """Read traffic and estimate the effect of a Keep-Alive threshold."""
        with self._lock:
            if self._profiling or self._active or self._session_owns_handle():
                raise NetworkError("A network capture is still running.", code="profile_busy")
            self._profiling = True
        try:
            sampler = PacketSizeSampler(mode)
            pydivert = self._load_driver()
            deadline = time.monotonic() + PROFILE_SECONDS
            on_started(deadline)
            while True:
                pids, _, ports = self.scan()
                if not pids:
                    raise NetworkError("The selected process is not running.", code="process")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return sampler.result(minimum_threshold)
                if ports:
                    break
                time.sleep(min(_PROFILE_ENDPOINT_POLL, remaining))
            try:
                self._profile_sizes(pydivert.WinDivert(self._filter(ports)), deadline, sampler)
            except Exception as exc:
                raise NetworkError(f"Packet size profiling failed: {exc}", code="driver") from exc
            return sampler.result(minimum_threshold)
        finally:
            with self._lock:
                self._profiling = False

    def _profile_sizes(self, handle: Any, deadline: float, sampler: PacketSizeSampler) -> None:
        self._ensure_open(handle)

        def stop_receiving() -> None:
            # Stop adding new packets, then reinject any that are already queued.
            if not self._shutdown_receive(handle):
                handle.close()

        timer = threading.Timer(max(0.0, deadline - time.monotonic()), stop_receiving)
        timer.daemon = True
        try:
            timer.start()
            while True:
                try:
                    packet = handle.recv()
                except (OSError, RuntimeError) as exc:
                    if time.monotonic() >= deadline and (
                        getattr(exc, "winerror", None) == _ERROR_NO_DATA or not handle.is_open
                    ):
                        break
                    raise
                received_at = time.monotonic()
                handle.send(packet)
                if received_at < deadline:
                    sampler.observe(packet, received_at)
        finally:
            timer.cancel()
            if timer.ident is not None:
                timer.join()
            if handle.is_open:
                handle.close()

    @staticmethod
    def _load_driver() -> Any:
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
        return pydivert

    def _session_owns_handle(self) -> bool:
        return self._handle is not None or any(
            thread is not None and thread.is_alive() for thread in (self._worker, self._monitor)
        )

    # ------------------------------------------------------------- lifecycle
    def activate(self, mode: Mode) -> None:
        self._activate(mode)

    def activate_prepared(self, mode: Mode, snapshot: tuple[set[int], set[int], set[int]]) -> None:
        self._activate(mode, snapshot)

    def _activate(self, mode: Mode, snapshot=None) -> None:
        with self._lock:
            if self._profiling:
                raise NetworkError("Packet size profiling is running.", code="profile_busy")
            if self._active and not self._stop.is_set():
                self._mode = mode
                return
            if self._session_owns_handle():
                raise NetworkError("The previous network session is still stopping.", code="module")
            self._mode = mode
            self._last_error = None
            self._timed_out = False

            pydivert = self._load_driver()
            pids, discovered, ports = self.scan() if snapshot is None else snapshot
            if not pids:
                raise NetworkError(
                    f"process is not running: {', '.join(self._names)}",
                    code="process",
                )
            if not discovered:
                raise NetworkError(
                    "no UDP sockets found yet - join a match first",
                    code="endpoints",
                )
            if not ports:
                raise NetworkError("Selected UDP ports have multiple owners.", code="shared_ports")

            self._pids = pids
            self._ports = set(sorted(ports)[:_MAX_FILTER_PORTS])
            filter_spec = self.filter_spec

            try:
                handle = pydivert.WinDivert(filter_spec)
                self._ensure_open(handle)
            except Exception as exc:  # noqa: BLE001 - driver/permission failures
                self.driver_state = "error"
                raise NetworkError(f"cannot open WinDivert: {exc}", code="driver") from exc

            self._handle = handle
            self._rebind_requested = False
            self.driver_state = "working"
            self._packets_held = 0
            self._packets_seen = 0
            self._keepalive_passed = 0
            self._send_errors = self._consecutive_send_errors = 0
            self._last_stop_ms = None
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
            len(self._ports),
            filter_spec,
        )

    def deactivate(self) -> None:
        started = time.monotonic()
        with self._lock:
            if (
                not self._active
                and self._handle is None
                and self._worker is None
                and self._monitor is None
            ):
                return
            self._stop.set()
            self.set_deadline(None)
            worker = self._worker
            drain = self._handle is not None and worker is not None and worker.is_alive()
            drain = drain and (self._rebind_requested or self._shutdown_receive(self._handle))
            if drain:
                self._drain_until = time.monotonic() + _MAX_DRAIN_SECONDS
            else:
                self._drain_until = 0.0
                self._release_handle()
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=_MAX_DRAIN_SECONDS)
        with self._lock:
            self._release_handle()
            self._active = False
            self._drain_until = 0.0
            self._last_stop_ms = (time.monotonic() - started) * 1000
            if worker is not None and not worker.is_alive():
                self._worker = None
            if self._monitor is not None and not self._monitor.is_alive():
                self._monitor = None
        LOG.info(
            "process module deactivated (%d packets held, keep-alive <= %s passed %d, top payload sizes %s)",
            self._packets_held,
            self._keepalive_size,
            self._keepalive_passed,
            self.packet_sizes(),
        )
        LOG.info("process module stop took %.0f ms", self._last_stop_ms)

    @staticmethod
    def _shutdown_receive(handle: Any) -> bool:
        """Stop capture first, leaving the receive queue and packet sending available."""
        try:
            from pydivert import windivert_dll

            native_handle = getattr(handle, "_handle", None)
            return bool(native_handle and windivert_dll.WinDivertShutdown(native_handle, _WINDIVERT_SHUTDOWN_RECV))
        except (ImportError, AttributeError, OSError):
            LOG.debug("Receive shutdown unavailable; closing the filter immediately", exc_info=True)
            return False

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
        self._rebind_requested = False

    def _interrupt(self, error: str | None = None) -> None:
        """Release traffic immediately when the session can no longer continue safely."""
        self._last_error = error
        self._drain_until = 0.0
        self._stop.set()
        self.set_deadline(None)
        started = time.monotonic()
        had_handle = self._handle is not None
        try:
            self._release_handle()
        except NetworkError as exc:
            self._last_error = str(exc)
            self.driver_state = "error"
            LOG.error("%s", exc)
        self._active = self._handle is not None
        if had_handle and not self._active:
            self._last_stop_ms = (time.monotonic() - started) * 1000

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
                spec = self._filter(ports)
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
            self._recent_inbound.clear()
            with self._lock:
                self._interrupt(self._last_error)

    def _receive_loop(self) -> None:
        receive_failures = 0
        while True:
            handle = self._open_handle()
            if handle is None or self._stop.is_set() and not self._return_recent_inbound(handle):
                break
            try:
                # WinDivert wakes this read on receive shutdown or handle close.
                packet = handle.recv()
            except Exception as exc:  # noqa: BLE001 - handle closed on purpose
                rebinding = False
                with self._lock:
                    stopping = self._stop.is_set()
                    if not stopping and self._handle is handle:
                        rebinding = self._rebind_requested and getattr(exc, "winerror", None) == _ERROR_NO_DATA
                        try:
                            self._release_handle()
                        except NetworkError as close_error:
                            self._last_error = str(close_error)
                            break
                if stopping:
                    self._return_recent_inbound(handle)
                    break
                self._recent_inbound.clear()
                if rebinding:
                    receive_failures = self._consecutive_send_errors = 0
                    continue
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
                if self._stop.is_set() and not self._return_recent_inbound(handle):
                    break
                self._process(handle, packet)
                receive_failures = 0
                if not self._stop.is_set():
                    self._last_error = None
            except Exception:  # noqa: BLE001 - never kill the worker
                LOG.exception("Packet handling failed; returning the packet to Windows")
                self._send(handle, packet)

    def _return_recent_inbound(self, handle: Any) -> bool:
        # Read the deadline under the same lock as the native shutdown so
        # reinjection only begins once new packets can pass through directly.
        with self._lock:
            deadline = self._drain_until if self._handle is handle else 0.0
        while self._recent_inbound and time.monotonic() < deadline:
            received, packet = self._recent_inbound.popleft()
            if (
                time.monotonic() - received <= _RECENT_INBOUND_SECONDS
                and self._local_port(packet) in self._ports
                and not self._send(handle, packet)
            ):
                break
        return time.monotonic() < deadline

    def _process(self, handle: Any, packet: Any) -> None:
        if self._stop.is_set():
            self._send(handle, packet)
            return
        self._packets_seen += 1
        payload = bytes(getattr(packet, "payload", b"") or b"")
        size = len(payload)
        if size and (size in self._size_counts or len(self._size_counts) < 4096):
            self._size_counts[size] = self._size_counts.get(size, 0) + 1
        if payload and self._is_keepalive(payload):
            # Count only packets the hold would otherwise have dropped, so the
            # counter really reflects heartbeat rescue, not normal traffic.
            bypass = self._should_hold(packet)
            if bypass:
                self._on_keepalive(packet, handle)
            if self._send(handle, packet) and bypass:
                self._keepalive_passed += 1
            return
        if self._should_hold(packet):
            self._packets_held += 1
            if getattr(packet, "is_inbound", False):
                self._recent_inbound.append((time.monotonic(), packet))
            return
        self._send(handle, packet)

    def _should_hold(self, packet: Any) -> bool:
        if not self._active or self._stop.is_set():
            return False
        if self._local_port(packet) not in self._ports:
            return False
        if self._mode is Mode.TELEPORT:
            # Teleport freezes the whole exchange: the client neither sees the
            # server nor is seen by it. On release the position snaps, which is
            # the teleport effect players expect.
            return True
        return bool(getattr(packet, "is_inbound", False))

    @staticmethod
    def _local_port(packet: Any) -> int:
        inbound = bool(getattr(packet, "is_inbound", False))
        raw_port = getattr(packet, "dst_port", None) if inbound else getattr(packet, "src_port", None)
        try:
            return int(raw_port) if raw_port is not None else 0
        except (TypeError, ValueError):
            return 0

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

    def _send(self, handle: Any, packet: Any) -> bool:
        try:
            handle.send(packet)
        except Exception as exc:  # noqa: BLE001 - driver errors must release the filter
            self._send_errors += 1
            self._consecutive_send_errors += 1
            LOG.warning("Failed to return UDP packet to Windows: %s", exc)
            if self._consecutive_send_errors >= _MAX_SEND_FAILURES:
                with self._lock:
                    self.driver_state = "error"
                    self._interrupt(f"Windows rejected {self._consecutive_send_errors} packets in a row: {exc}")
            return False
        self._consecutive_send_errors = 0
        return True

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
                with self._lock:
                    if not self._stop.is_set():
                        self._interrupt("Could not verify the selected UDP sockets.")
                break
            with self._lock:
                if self._stop.is_set():
                    break
                remaining = self._ports & ports
                if not self._pids.issubset(pids) or not remaining:
                    self._pids, self._ports = set(), set()
                    self._interrupt("Lost the selected process or its UDP sockets.")
                    break
                if remaining == self._ports:
                    continue
                previous_count = len(self._ports)
                self._ports = remaining
                if self._handle is not None and not self._rebind_requested:
                    # The reader closes the old handle after the queued packets
                    # are read, then opens a filter scoped to the reduced set.
                    if not self._shutdown_receive(self._handle):
                        self._interrupt("Could not narrow the filter to the remaining UDP sockets.")
                        break
                    self._rebind_requested = True
                LOG.info("Narrowing the filter from %d to %d verified UDP ports.", previous_count, len(remaining))
