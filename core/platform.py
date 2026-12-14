"""Platform helpers: administrator checks and elevation."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path

from config.paths import app_dir

__all__ = ["is_windows", "is_admin", "run_as_admin", "relaunch_as_admin"]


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


def run_as_admin(executable: Path, arguments: list[str], cwd: Path) -> None:
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    execute = shell.ShellExecuteW
    execute.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                        ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int]
    execute.restype = ctypes.c_void_p
    result = execute(None, "runas", str(executable), subprocess.list2cmdline(arguments), str(cwd), 1)
    if not result or result <= 32:
        raise ctypes.WinError(ctypes.get_last_error() or result or 5)


def relaunch_as_admin() -> bool:
    """Start another instance after Windows accepts the elevation request."""
    if not is_windows():
        return False
    arguments = [] if getattr(sys, "frozen", False) else [str(Path(sys.argv[0]).resolve())]
    try:
        run_as_admin(Path(sys.executable), arguments, app_dir())
    except OSError:
        return False
    return True
