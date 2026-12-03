"""Modal dialogs."""

from __future__ import annotations

from .admin_dialog import AdminDialog
from .base import BaseDialog
from .hotkey_dialog import HotkeyDialog
from .process_dialog import ProcessPickerDialog

__all__ = ["AdminDialog", "BaseDialog", "HotkeyDialog", "ProcessPickerDialog"]
