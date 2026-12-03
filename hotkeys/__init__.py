"""Global shortcut handling."""

from __future__ import annotations

from .listener import HotkeyEngine
from .model import canonical, parse_combo
from .recorder import ComboRecorder

__all__ = ["HotkeyEngine", "ComboRecorder", "canonical", "parse_combo"]
