"""Backend selection."""

from __future__ import annotations

import logging

from .base import NetworkError, NetworkModule
from .null_module import NullNetworkModule
from .pydivert_module import PyDivertNetworkModule

LOG = logging.getLogger(__name__)

__all__ = ["create_network_module", "NetworkModule", "NetworkError"]


def create_network_module(name: str) -> NetworkModule:
    """Instantiate a backend by its ``config.json`` identifier."""
    key = (name or "null").strip().lower()
    if key == "pydivert":
        return PyDivertNetworkModule()
    if key != "null":
        LOG.warning("unknown network module %r, falling back to null", name)
    return NullNetworkModule()
