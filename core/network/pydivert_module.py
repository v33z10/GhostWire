"""WinDivert-backed hold module (scaffold with a working packet loop).

What is implemented here:

* lazily opening a WinDivert handle with a configurable filter,
* a worker thread that receives packets and either re-injects or drops them,
* direction-based hold semantics for the two GhostWire modes,
* keep-alive bypass: packets containing any configured byte pattern are always
  forwarded, so the game keeps its heartbeat alive.

What is intentionally left to the game integration:

* ``_on_keepalive``  — where you synthesise an echo reply with the game's own
  protocol, and
* ``_should_keepalive`` — a stricter classifier than a plain substring match.

Both hooks are documented and called from the packet loop; nothing else in the
application needs to change.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Sequence

from core.models import Mode

from .base import NetworkError, NetworkModule
from .patterns import parse_pattern

LOG = logging.getLogger(__name__)

__all__ = ["PyDivertNetworkModule"]

DEFAULT_FILTER = "udp and (inbound or outbound)"


class PyDivertNetworkModule(NetworkModule):
    """Holds UDP traffic in one direction while letting keep-alive bytes through.

    Requires administrator privileges (WinDivert installs a kernel driver).
    """

    name = "pydivert"
    description = "WinDivert UDP hold (administrator required)"

    def __init__(self, filter_spec: str = DEFAULT_FILTER) -> None:
        self._filter = filter_spec
        self._mode = Mode.FREEZE
        self._patterns: list[bytes] = []
        self._handle: Any | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._active = False
        self._packets_held = 0
        self._last_error: str | None = None
        self._worker_error: str | None = None

    # ------------------------------------------------------------- lifecycle
    def activate(self, mode: Mode) -> None:
        with self._lock:
            self._mode = mode
            if self._active:
                return
            try:
                import pydivert  # noqa: PLC0415 - optional dependency
            except ImportError as exc:
                raise NetworkError(
                    "pydivert is not installed. Run: pip install pydivert"
                ) from exc
            try:
                handle = pydivert.WinDivert(self._filter)
            except Exception as exc:  # noqa: BLE001 - driver/permission failures
                raise NetworkError(
                    f"cannot open WinDivert handle (administrator rights required): {exc}"
                ) from exc

            self._handle = handle
            self._stop.clear()
            self._worker_error = None
            self._packets_held = 0
            self._active = True
            self._thread = threading.Thread(
                target=self._run, name="ghostwire-windivert", daemon=True
            )
            self._thread.start()
        LOG.info("pydivert module activated (mode=%s, filter=%s)", mode.value, self._filter)

    def deactivate(self) -> None:
        with self._lock:
            if not self._active and self._thread is None:
                return
            self._active = False
            self._stop.set()
            handle = self._handle
            self._handle = None
            thread = self._thread
            self._thread = None
        if handle is not None:
            self._close_handle(handle)
        if thread is not None:
            thread.join(timeout=2.0)
        LOG.info("pydivert module deactivated (%d packets held)", self._packets_held)

    def set_mode(self, mode: Mode) -> None:
        self._mode = mode
        LOG.debug("pydivert mode -> %s", mode.value)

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

    @property
    def packets_held(self) -> int:
        return self._packets_held

    @property
    def last_error(self) -> str | None:
        return self._last_error or self._worker_error

    # ----------------------------------------------------------- packet loop
    def _run(self) -> None:
        handle = self._handle
        if handle is None:
            return
        held = 0
        try:
            with handle:
                while not self._stop.is_set():
                    try:
                        packet = handle.recv()
                    except Exception as exc:  # noqa: BLE001 - handle closed
                        if not self._stop.is_set():
                            self._worker_error = str(exc)
                        break

                    payload = bytes(getattr(packet, "payload", b"") or b"")
                    if self._is_keepalive(payload):
                        self._on_keepalive(packet, handle)
                        self._send(handle, packet)
                        continue

                    if self._should_hold(packet):
                        held += 1
                        continue
                    self._send(handle, packet)
        except Exception as exc:  # noqa: BLE001 - keep the app alive
            self._worker_error = str(exc)
            LOG.exception("pydivert worker failed")
        finally:
            self._packets_held = held
            self._active = False
            self._close_handle(handle)

    @staticmethod
    def _send(handle: Any, packet: Any) -> None:
        try:
            handle.send(packet)
        except Exception:  # noqa: BLE001 - packet may have been dropped already
            LOG.debug("failed to re-inject a packet", exc_info=True)

    @staticmethod
    def _close_handle(handle: Any) -> None:
        try:
            handle.close()
        except Exception:  # noqa: BLE001 - already closed by the context manager
            pass

    # --------------------------------------------------------------- policy
    def _is_keepalive(self, payload: bytes) -> bool:
        return any(pattern and pattern in payload for pattern in self._patterns)

    def _should_hold(self, packet: Any) -> bool:
        """Freeze mode holds inbound updates, Teleport holds outbound input."""
        if not self._active:
            return False
        if self._mode is Mode.FREEZE:
            return bool(getattr(packet, "is_inbound", False))
        return bool(getattr(packet, "is_outbound", False))

    def _on_keepalive(self, packet: Any, handle: Any) -> None:
        """Extension point: answer the game's heartbeat.

        The default implementation only forwards the original packet. Override
        this method in a game-specific subclass to craft a synthetic reply, for
        example by swapping the IP/UDP endpoints and re-injecting it:

            reply = copy.deepcopy(packet)
            reply.src_addr, reply.dst_addr = packet.dst_addr, packet.src_addr
            reply.src_port, reply.dst_port = packet.dst_port, packet.src_port
            reply.payload = build_echo_reply(packet.payload)
            handle.send(reply)

        Keep the method non-blocking: it runs inside the packet thread.
        """
        return None
