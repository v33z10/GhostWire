"""Safe default backend: tracks state without touching real traffic."""

from __future__ import annotations

import logging
from typing import Sequence

from core.models import Mode

from .base import NetworkModule
from .patterns import parse_pattern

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
        self._patterns: list[bytes] = []

    def activate(self, mode: Mode) -> None:
        self._mode = mode
        self._active = True
        LOG.info("null module activated (mode=%s, patterns=%d)", mode.value, len(self._patterns))

    def deactivate(self) -> None:
        if self._active:
            LOG.info("null module deactivated")
        self._active = False

    def set_mode(self, mode: Mode) -> None:
        self._mode = mode
        LOG.debug("null module mode -> %s", mode.value)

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
    def mode(self) -> Mode:
        return self._mode

    @property
    def pattern_count(self) -> int:
        return len(self._patterns)
