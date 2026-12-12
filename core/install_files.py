"""Names and validation shared by Windows setup and uninstall."""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .windows_tools import ps_literal, run_powershell

APP_EXE = "GhostWire.exe"
HELPER_EXE = "GhostWireHelper.exe"
UNINSTALL_EXE = "uninstall.exe"
MANIFEST = "install.json"
INSTALL_FILES = (APP_EXE, HELPER_EXE, UNINSTALL_EXE, MANIFEST)
HELPER_RUNTIME = "_ghostwire_helper"
RUNTIME_DIRS = ("_internal", HELPER_RUNTIME)
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\GhostWire"


@contextmanager
def installation_lock():
    """Keep setup, removal and updates from changing the same installation state at once."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.WaitForSingleObject.restype = ctypes.c_uint32
    kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    mutex = kernel32.CreateMutexW(None, False, r"Local\GhostWireInstallation")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        result = kernel32.WaitForSingleObject(mutex, 0)
        if result == 258:  # WAIT_TIMEOUT
            raise RuntimeError("Another GhostWire installation, removal or update is in progress.")
        if result not in (0, 0x80):  # WAIT_OBJECT_0 or WAIT_ABANDONED
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            kernel32.ReleaseMutex(mutex)
    finally:
        kernel32.CloseHandle(mutex)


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


def check_runtime(path: Path) -> bool:
    """Only allow real directories at managed runtime paths."""
    try:
        attributes = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(attributes.st_mode) or (
        getattr(attributes, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError(f"Expected a regular directory at {path}.")
    return True


def read_install_manifest(directory: Path) -> dict | None:
    path = directory / MANIFEST
    if not check_file(path):
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(manifest, dict):
        return None
    # Versions through 1.5.3 wrote the same fields without a product identifier.
    fields = {"version", "always_admin", "installed_at"}
    legacy = set(manifest) == fields
    valid = (
        (legacy or manifest.get("product") == "GhostWire")
        and fields.issubset(manifest)
        and isinstance(manifest["always_admin"], bool)
        and isinstance(manifest["version"], str)
        and re.fullmatch(r"\d+(?:\.\d+){2}", manifest["version"]) is not None
        and isinstance(manifest["installed_at"], str)
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", manifest["installed_at"]) is not None
    )
    return manifest if valid else None


def installed_manifest(directory: Path) -> bool:
    return read_install_manifest(directory) is not None


def installed_runtimes(directory: Path) -> tuple[str, ...]:
    manifest = read_install_manifest(directory)
    return RUNTIME_DIRS if manifest and manifest.get("bundled_runtime") is True else ()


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
    try:
        staging = tempfile.mkdtemp(prefix="GhostWire-uninstall-", dir=directory.parent)
    except OSError:
        staging = tempfile.mkdtemp(prefix="GhostWire-uninstall-")
    temp = Path(staging) / UNINSTALL_EXE
    try:
        shutil.copy2(executable, temp)
        runtime = executable.parent / HELPER_RUNTIME
        if check_runtime(runtime):
            shutil.copytree(runtime, temp.parent / HELPER_RUNTIME)
        args = [str(temp), "--uninstall", "--cleanup", "--dir", str(directory), "--pid", str(os.getpid())]
        if silent:
            args.append("--silent")
        subprocess.Popen(args, cwd=temp.parent, creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)
    except (OSError, ValueError):
        shutil.rmtree(temp.parent)
        raise
