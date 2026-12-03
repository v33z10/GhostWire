"""Modal dialogs."""

from __future__ import annotations

from .base import BaseDialog
from .hotkey_dialog import HotkeyDialog
from .keepalive_dialog import KeepAliveDialog

__all__ = ["BaseDialog", "HotkeyDialog", "KeepAliveDialog"]
