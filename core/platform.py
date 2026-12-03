"""Platform helpers: administrator checks and elevation."""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from config.paths import app_dir

__all__ = ["is_windows", "is_admin", "relaunch_as_admin"]


def is_windows() -> bool:
    return os.name == "nt"


def is_admin() -> bool:
    """Whether the current process runs with an elevated token."""
    if not is_windows():
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # pragma: no cover - very old Windows or restricted shell
        return False


def relaunch_as_admin() -> bool:
    """Start a second, elevated GhostWire instance via the UAC prompt.

    Returns ``True`` when the shell accepted the request; the caller is
    expected to close the current instance afterwards.
    """
    if not is_windows():
        return False
    if getattr(sys, "frozen", False):
        executable = sys.executable
        parameters = ""
    else:
        executable = sys.executable
        parameters = f'"{Path(sys.argv[0]).resolve()}"'

    try:
        result = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            executable,
            parameters,
            str(app_dir()),
            1,  # SW_SHOWNORMAL
        )
    except Exception:  # pragma: no cover
        return False
    return int(result) > 32
