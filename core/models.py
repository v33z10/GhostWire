"""Shared domain types."""

from __future__ import annotations

from enum import Enum


class Mode(str, Enum):
    """Traffic hold strategy."""

    FREEZE = "freeze"
    TELEPORT = "teleport"

    @classmethod
    def coerce(cls, value: object) -> "Mode":
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).lower())
        except ValueError:
            return cls.FREEZE


class Status(str, Enum):
    IDLE = "idle"
    ACTIVE = "active"
