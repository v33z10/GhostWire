"""Session orchestration: state machine, auto-shutdown and audio cues."""

from __future__ import annotations

import logging
import time
from typing import Callable

from config.settings import Settings
from core.models import Mode, Status
from core.network import NetworkError, NetworkModule

LOG = logging.getLogger(__name__)

__all__ = ["Controller", "SessionEvent"]

SessionEvent = tuple[str, dict]


class Controller:
    """Owns the active session. All methods are expected on the UI thread."""

    def __init__(
        self,
        settings: Settings,
        network: NetworkModule,
        audio,
        emit: Callable[[SessionEvent], None] | None = None,
    ) -> None:
        self._settings = settings
        self._network = network
        self._audio = audio
        self._emit = emit or (lambda event: None)
        self._status = Status.IDLE
        self._mode = Mode.coerce(settings.mode)
        self._deadline: float | None = None

    # ------------------------------------------------------------- properties
    @property
    def status(self) -> Status:
        return self._status

    @property
    def is_active(self) -> bool:
        return self._status is Status.ACTIVE

    @property
    def mode(self) -> Mode:
        return self._mode

    @property
    def network(self) -> NetworkModule:
        return self._network

    def remaining_seconds(self) -> float | None:
        if self._deadline is None:
            return None
        return max(0.0, self._deadline - time.monotonic())

    # ------------------------------------------------------------- settings
    def apply_settings(self, settings: Settings) -> None:
        """Apply settings that take effect immediately, even mid-session."""
        self._settings = settings
        self._mode = Mode.coerce(settings.mode)
        self._push_keepalive()
        if self.is_active:
            try:
                self._network.set_mode(self._mode)
            except NetworkError as exc:
                LOG.warning("cannot switch mode while active: %s", exc)
            self._rearm_deadline()

    def set_mode(self, mode: Mode) -> None:
        self._mode = Mode.coerce(mode)
        try:
            self._network.set_mode(self._mode)
        except NetworkError as exc:
            LOG.warning("mode switch failed: %s", exc)

    def replace_network(self, network: NetworkModule) -> bool:
        """Swap the backend (for example after changing the target process)."""
        if self.is_active and not self.stop("module_change"):
            return False
        self._network = network
        self._push_keepalive()
        return True

    def set_keepalive_size(self, size: int) -> None:
        self._settings.keepalive_size = max(1, min(9999, int(size)))
        self._push_keepalive()

    def _push_keepalive(self) -> None:
        size = self._settings.keepalive_size if self._settings.keepalive_enabled else None
        try:
            self._network.set_keepalive_size(size)
        except NetworkError as exc:
            LOG.warning("keep-alive update failed: %s", exc)

    # -------------------------------------------------------------- lifecycle
    def start(self, activate: Callable[[Mode], None] | None = None) -> bool:
        if self.is_active:
            return False
        try:
            self._network.set_keepalive_size(
                self._settings.keepalive_size if self._settings.keepalive_enabled else None
            )
            (activate or self._network.activate)(self._mode)
        except NetworkError as exc:
            LOG.error("activation failed: %s", exc)
            self._emit(
                ("error", {"error": str(exc), "kind": "network", "code": exc.code})
            )
            return False
        except Exception as exc:  # noqa: BLE001 - a backend must never crash the UI
            LOG.exception("unexpected activation failure")
            self._emit(("error", {"error": str(exc), "kind": "network", "code": "generic"}))
            return False

        self._status = Status.ACTIVE
        self._arm_deadline()
        self._play_sound("activation")
        self._emit(("activated", {"mode": self._mode.value}))
        return True

    def stop(self, reason: str = "manual") -> bool:
        if not self.is_active:
            return False
        try:
            self._network.deactivate()
        except NetworkError as exc:
            LOG.error("deactivation failed: %s", exc)
            self._emit(
                ("error", {"error": str(exc), "kind": "network", "code": exc.code})
            )
            return False
        except Exception as exc:  # noqa: BLE001
            LOG.exception("unexpected deactivation failure")
            self._emit(("error", {"error": str(exc), "kind": "network", "code": "generic"}))
            return False

        if self._network.is_active:
            self._emit(("error", {"error": "backend is still active", "kind": "network", "code": "module"}))
            return False

        self._status = Status.IDLE
        self._deadline = None
        self._play_sound("deactivation")
        self._emit(("deactivated", {"reason": reason}))
        if reason == "auto":
            self._emit(("auto_stopped", {}))
        return True

    def toggle(self) -> bool:
        return self.stop("hotkey") if self.is_active else self.start()

    def tick(self) -> float | None:
        """Called periodically by the UI; stops the session when time is up."""
        if self.is_active and self._network.timed_out:
            self.stop("auto")
            return None
        if self.is_active and not self._network.is_active:
            error = getattr(self._network, "last_error", None) or "backend stopped"
            LOG.error("network backend stopped unexpectedly: %s", error)
            self._emit(
                (
                    "error",
                    {
                        "error": error,
                        "kind": "network",
                        "code": "driver" if getattr(self._network, "driver_state", None) == "error" else "module",
                    },
                )
            )
            self.stop("module")
            return None
        remaining = self.remaining_seconds()
        if remaining is not None and remaining <= 0 and self.is_active:
            self.stop("auto")
            return None
        return remaining

    # --------------------------------------------------------------- helpers
    def _arm_deadline(self) -> None:
        if self._settings.auto_shutdown_enabled:
            seconds = max(1, int(self._settings.auto_shutdown_seconds))
            self._deadline = time.monotonic() + seconds
        else:
            self._deadline = None
        self._network.set_deadline(self._deadline)

    def _rearm_deadline(self) -> None:
        if not self.is_active:
            return
        if self._settings.auto_shutdown_enabled:
            seconds = max(1, int(self._settings.auto_shutdown_seconds))
            remaining = self.remaining_seconds()
            if remaining is None:
                self._deadline = time.monotonic() + seconds
            else:
                # A running countdown is never extended, only shortened.
                self._deadline = min(self._deadline, time.monotonic() + seconds)
        else:
            self._deadline = None
        self._network.set_deadline(self._deadline)

    def _play_sound(self, kind: str) -> None:
        enabled, raw = self._settings.sound_for(kind)
        if not enabled:
            return
        from pathlib import Path

        path = Path(raw) if raw else None
        if path is not None and path.is_file():
            self._audio.play(path)
        else:
            self._audio.play_default(kind)
