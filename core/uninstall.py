"""Shared removal operations for Setup and the installed uninstaller."""

from __future__ import annotations

import os
import shutil
import winreg
from contextlib import ExitStack
from pathlib import Path

from .install_files import (
    APP_EXE,
    HELPER_EXE,
    INSTALL_FILES,
    MANIFEST,
    UNINSTALL_EXE,
    UNINSTALL_KEY,
    check_file,
    check_runtime,
    ensure_app_closed,
    installation_lock,
    installed_runtimes,
    owns_shortcut,
    read_install_manifest,
)
from .installed_launch import managed_install_dir, pause_installed_launch, unregister_installed_launch
from .windows_tools import remove_legacy_task


def desktop_dir() -> Path:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
        ) as key:
            return Path(winreg.QueryValueEx(key, "Desktop")[0])
    except OSError:
        return Path.home() / "Desktop"


def start_menu_dir() -> Path:
    appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def remove_registration(directory: Path) -> None:
    for folder in (desktop_dir(), start_menu_dir()):
        link = folder / "GhostWire.lnk"
        if owns_shortcut(link, directory):
            link.unlink()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            location = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
        if location == directory:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except FileNotFoundError:
        pass


@installation_lock()
def remove_owned_files(directory: Path, *, allow_elevation: bool = True) -> None:
    manifest = read_install_manifest(directory)
    if manifest is None:
        raise ValueError(f"No GhostWire installation was found at {directory}.")
    for name in INSTALL_FILES:
        check_file(directory / name)
    runtimes = [directory / name for name in installed_runtimes(directory) if check_runtime(directory / name)]

    target = directory / APP_EXE
    managed = manifest.get("scheduled_launch") is True and directory == managed_install_dir()
    with ExitStack() as launch_pause:
        if managed:
            launch_pause.enter_context(pause_installed_launch(target))
        ensure_app_closed(directory)
        remove_legacy_task(target, allow_elevation=allow_elevation)
        for name in (APP_EXE, HELPER_EXE):
            (directory / name).unlink(missing_ok=True)
        for runtime in runtimes:
            shutil.rmtree(runtime)
        remove_registration(directory)
        if managed:
            unregister_installed_launch(target)
        (directory / UNINSTALL_EXE).unlink(missing_ok=True)
        (directory / MANIFEST).unlink()
        if not any(directory.iterdir()):
            directory.rmdir()
