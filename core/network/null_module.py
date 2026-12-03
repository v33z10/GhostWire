"""Safe default backend: tracks state without touching real traffic."""

from __future__ import annotations

import logging
from core.models import Mode

from .base import NetworkModule

LOG = logging.getLogger(__name__)

__all__ = ["NullNetworkModule"]


class NullNetworkModule(NetworkModule):
    """Simulation backend used until a game-specific module is wired in.

    It performs the full lifecycle (state, pattern bookkeeping, logging) so the
    UI, hotkeys and auto-shutdown can be exercised without WinDivert and
    without administrator rights.
    """

    name = "null"
    description = "Pass-through simulation (no packets are modified)"

    def __init__(self) -> None:
        self._active = False
        self._mode = Mode.FREEZE
        self._keepalive_size: int | None = None

    def activate(self, mode: Mode) -> None:
        self._mode = mode
        self._active = True
        LOG.info("null module activated (mode=%s, keepalive=%s)", mode.value, self._keepalive_size)

    def deactivate(self) -> None:
        if self._active:
            LOG.info("null module deactivated")
        self._active = False

    def set_mode(self, mode: Mode) -> None:
        self._mode = mode
        LOG.debug("null module mode -> %s", mode.value)

    def set_keepalive_size(self, size: int | None) -> None:
        self._keepalive_size = size if size and 1 <= int(size) <= 500 else None
        LOG.debug("null module keepalive size -> %s", self._keepalive_size)

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def mode(self) -> Mode:
        return self._mode

    @property
    def keepalive_size(self) -> int | None:
        return self._keepalive_size
