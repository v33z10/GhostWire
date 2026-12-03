"""Backend selection."""

from __future__ import annotations

import logging
from typing import Sequence

from .base import NetworkError, NetworkModule
from .null_module import NullNetworkModule
from .process_module import DEFAULT_PROCESS, DEFAULT_PROCESSES, ProcessUdpNetworkModule

LOG = logging.getLogger(__name__)

__all__ = [
    "create_network_module",
    "NetworkModule",
    "NetworkError",
    "DEFAULT_PROCESS",
    "DEFAULT_PROCESSES",
]


def _split_names(value: Sequence[str] | str) -> tuple[str, ...]:
    if isinstance(value, str):
        raw = value.replace(";", ",").split(",")
    else:
        raw = list(value)
    names = tuple(name.strip() for name in raw if name and name.strip())
    return names or DEFAULT_PROCESSES


def create_network_module(
    name: str,
    process_names: Sequence[str] | str = DEFAULT_PROCESSES,
) -> NetworkModule:
    """Instantiate a backend by its ``config.json`` identifier."""
    key = (name or "process").strip().lower()
    if key in {"process", "pydivert", "windivert"}:
        return ProcessUdpNetworkModule(_split_names(process_names))
    if key != "null":
        LOG.warning("unknown network module %r, falling back to simulation", name)
    return NullNetworkModule()
