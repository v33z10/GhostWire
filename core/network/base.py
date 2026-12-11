"""Contract every network backend must satisfy.

The UI never touches packets directly: it talks to a ``NetworkModule`` through
this interface only, which keeps the packet layer swappable.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from core.models import Mode


class NetworkError(RuntimeError):
    """Raised when a backend cannot start, stop or reconfigure.

    ``code`` lets the UI show an actionable, localised message instead of a raw
    driver string: ``admin``, ``process``, ``endpoints``, ``dependency``,
    ``driver`` or ``generic``.
    """

    def __init__(self, message: str, code: str = "generic") -> None:
        super().__init__(message)
        self.code = code


class NetworkModule(ABC):
    """A traffic-hold backend.

    Lifecycle::

        module.set_keepalive_size(180)
        module.activate(mode)        # may raise NetworkError
        module.set_mode(mode)        # optional while active
        module.deactivate()

    Implementations must be idempotent: activating an active module and
    deactivating an idle one are no-ops rather than errors.
    """

    #: Stable identifier used in ``config.json``.
    name: str = "base"
    #: Short human readable description (English, shown in Settings).
    description: str = ""

    @abstractmethod
    def activate(self, mode: Mode) -> None:
        """Begin holding traffic in ``mode``."""

    @abstractmethod
    def deactivate(self) -> None:
        """Release all held traffic and tear down resources."""

    @abstractmethod
    def set_mode(self, mode: Mode) -> None:
        """Switch strategy; may be called while active."""

    @abstractmethod
    def set_keepalive_size(self, size: int | None) -> None:
        """Forward packets whose payload is exactly ``size`` bytes.

        ``None`` disables the bypass.
        """

    @property
    @abstractmethod
    def is_active(self) -> bool:
        """Whether traffic is currently held."""

    def set_deadline(self, deadline: float | None) -> None:
        """Set a monotonic stop deadline for backends that affect live traffic."""

    @property
    def timed_out(self) -> bool:
        return False

    def describe(self) -> str:
        return self.description or self.__class__.__name__
