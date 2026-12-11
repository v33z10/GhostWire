"""Names and validation shared by Windows setup and uninstall."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from .windows_tools import ps_literal, run_powershell

APP_EXE = "GhostWire.exe"
HELPER_EXE = "GhostWireHelper.exe"
UNINSTALL_EXE = "uninstall.exe"
MANIFEST = "install.json"
INSTALL_FILES = (APP_EXE, HELPER_EXE, UNINSTALL_EXE, MANIFEST)
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\GhostWire"


def check_file(path: Path) -> bool:
    """Return whether a regular file exists, refusing directories and reparse points."""
    try:
        attributes = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(attributes.st_mode) or (
        getattr(attributes, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError(f"Expected a regular file at {path}.")
    return True


def install_directory(path: Path) -> Path:
    path = path.expanduser()
    if not path.is_absolute():
        raise ValueError("Select an absolute folder for GhostWire.")
    resolved = path.resolve()
    if resolved != path or resolved == resolved.parent or resolved.drive.startswith("\\\\"):
        raise ValueError("Select a local folder below the drive root, without folder links.")
    return resolved


def installed_manifest(directory: Path) -> bool:
    path = directory / MANIFEST
    if not check_file(path):
        return False
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return False
    if not isinstance(manifest, dict):
        return False
    # Versions through 1.5.3 wrote the same fields without a product identifier.
    fields = {"version", "always_admin", "installed_at"}
    legacy = set(manifest) == fields
    return (
        (legacy or manifest.get("product") == "GhostWire")
        and fields.issubset(manifest)
        and isinstance(manifest["always_admin"], bool)
        and isinstance(manifest["version"], str)
        and re.fullmatch(r"\d+(?:\.\d+){2}", manifest["version"]) is not None
        and isinstance(manifest["installed_at"], str)
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", manifest["installed_at"]) is not None
    )


def owns_shortcut(link: Path, directory: Path) -> bool:
    if not check_file(link):
        return False
    result = run_powershell(f"""
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut({ps_literal(link)})
if ($link.TargetPath -in @({ps_literal(directory / APP_EXE)}, {ps_literal(directory / HELPER_EXE)})) {{
    'GHOSTWIRE'
}}
""")
    return result == "GHOSTWIRE"


def launch_uninstall_cleanup(executable: Path, directory: Path, silent: bool) -> None:
    temp = Path(tempfile.mkdtemp(prefix="GhostWire-uninstall-")) / UNINSTALL_EXE
    try:
        shutil.copy2(executable, temp)
        args = [str(temp), "--uninstall", "--cleanup", "--dir", str(directory), "--pid", str(os.getpid())]
        if silent:
            args.append("--silent")
        subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)
    except OSError:
        temp.unlink(missing_ok=True)
        temp.parent.rmdir()
        raise
