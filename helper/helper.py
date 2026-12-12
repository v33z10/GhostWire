"""Windows helper for verified updates and scoped uninstallation."""

from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

from config.paths import state_dir
from core.install_files import (
    APP_EXE,
    HELPER_EXE,
    HELPER_RUNTIME,
    INSTALL_FILES,
    MANIFEST,
    UNINSTALL_EXE,
    UNINSTALL_KEY,
    check_file,
    check_runtime,
    install_directory,
    installation_lock,
    installed_manifest,
    installed_runtimes,
    launch_uninstall_cleanup,
    owns_shortcut,
)
from core.platform import is_admin
from core.update_trust import UpdateError, verify_publisher, verify_update_file
from core.windows_tools import ps_literal, remove_legacy_task, start_powershell

APP_NAME = "GhostWire"
CREATE_NO_WINDOW = 0x08000000
SYNCHRONIZE = 0x00100000


def log(message: str) -> None:
    try:
        base = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME / "logs"
        base.mkdir(parents=True, exist_ok=True)
        with (base / "helper.log").open("a", encoding="utf-8") as stream:
            stream.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass


def message(text: str, error: bool = False) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x10 if error else 0x40)


def wait_for_pid(pid: int, timeout_ms: int = 90_000) -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # ERROR_INVALID_PARAMETER: the process has already exited
            return
        raise ctypes.WinError(error)
    try:
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        if kernel32.WaitForSingleObject(handle, timeout_ms) != 0:
            raise UpdateError("The running GhostWire process did not close.")
    finally:
        kernel32.CloseHandle(handle)


def replace_file(source: Path, target: Path, digest: str, size: int) -> None:
    """Stage on the destination volume and commit only a fully verified file."""
    with tempfile.TemporaryDirectory(prefix=".ghostwire-update-", dir=target.parent) as directory:
        staged = Path(directory) / APP_EXE
        with source.open("rb") as incoming, staged.open("xb") as outgoing:
            shutil.copyfileobj(incoming, outgoing)
            outgoing.flush()
            os.fsync(outgoing.fileno())
        verify_update_file(staged, digest, size)
        verify_publisher(target, staged)
        for attempt in range(10):
            try:
                os.replace(staged, target)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.25)


@installation_lock()
def apply_update(options: argparse.Namespace) -> None:
    if is_admin():
        raise UpdateError("Open GhostWire with standard privileges to apply the update.")
    directory = install_directory(Path(sys.executable).parent)
    target = directory / APP_EXE
    if not installed_manifest(directory) or not check_file(target):
        raise UpdateError("An installation of GhostWire could not be verified here.")
    source = options.source
    if source.resolve().parent != (state_dir() / "update").resolve() or not check_file(source):
        raise UpdateError("The downloaded update is missing.")
    wait_for_pid(options.pid)
    replace_file(source, target, options.digest, options.size)
    log("Verified update installed.")
    try:
        source.unlink()
    except OSError as exc:
        log(f"Could not remove the downloaded file: {exc}")
    if options.restart:
        subprocess.Popen([str(target)], cwd=directory, close_fds=True)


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
        link = folder / f"{APP_NAME}.lnk"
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
    if not installed_manifest(directory):
        raise ValueError(f"No GhostWire installation was found at {directory}.")
    for name in INSTALL_FILES:
        check_file(directory / name)
    runtimes = [directory / name for name in installed_runtimes(directory) if check_runtime(directory / name)]

    remove_legacy_task(directory / APP_EXE, allow_elevation=allow_elevation)
    for name in (APP_EXE, HELPER_EXE):
        (directory / name).unlink(missing_ok=True)
    for runtime in runtimes:
        shutil.rmtree(runtime)
    remove_registration(directory)
    (directory / UNINSTALL_EXE).unlink(missing_ok=True)
    (directory / MANIFEST).unlink()
    if not any(directory.iterdir()):
        directory.rmdir()


def schedule_self_delete(exe: Path) -> None:
    # The cleanup executable is locked until this process exits.
    directory = install_directory(exe.parent)
    runtime = directory / HELPER_RUNTIME
    has_runtime = check_runtime(runtime)
    encoded_script = f"""
$exe = {ps_literal(exe)}
$folder = {ps_literal(directory)}
$runtime = {ps_literal(runtime)}
for ($i = 0; $i -lt 20; $i++) {{
    try {{
        if (Test-Path -LiteralPath $exe) {{
            Remove-Item -LiteralPath $exe -Force -ErrorAction Stop
        }}
        if (${str(has_runtime).lower()} -and (Test-Path -LiteralPath $runtime)) {{
            Remove-Item -LiteralPath $runtime -Force -Recurse -ErrorAction Stop
        }}
        if (@(Get-ChildItem -LiteralPath $folder -Force).Count -eq 0) {{
            Remove-Item -LiteralPath $folder
        }}
        break
    }} catch {{ Start-Sleep -Milliseconds 250 }}
}}
"""
    start_powershell(encoded_script, close_fds=True)


def uninstall(options: argparse.Namespace) -> None:
    if is_admin():
        raise OSError("Open the uninstaller with standard privileges to remove GhostWire.")
    launched_from = Path(sys.executable).parent
    directory = install_directory(options.dir or launched_from)
    if options.cleanup and not launched_from.name.startswith("GhostWire-uninstall-"):
        raise ValueError("Start uninstall.exe from the installed GhostWire folder.")
    if not options.cleanup and directory != launched_from:
        raise ValueError("Start uninstall.exe from the installed GhostWire folder.")
    if not installed_manifest(directory):
        raise ValueError(f"No GhostWire installation was found at {directory}.")

    if options.cleanup:
        try:
            wait_for_pid(options.pid)
            remove_owned_files(directory, allow_elevation=not options.silent)
            log(f"GhostWire removed from {directory}.")
        finally:
            schedule_self_delete(Path(sys.executable))
        if not options.silent:
            message("GhostWire removed. Your settings and other files were kept.")
        return

    if not options.silent:
        result = ctypes.windll.user32.MessageBoxW(
            None, "Удалить GhostWire и его ярлыки? Настройки будут сохранены.", APP_NAME, 0x24
        )
        if result != 6:
            return
    launch_uninstall_cleanup(Path(sys.executable), directory, options.silent)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="GhostWireHelper", exit_on_error=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--apply-verified-update", action="store_true")
    mode.add_argument("--uninstall", action="store_true")
    mode.add_argument("--version", action="store_true")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--digest")
    parser.add_argument("--size", type=int)
    parser.add_argument("--pid", type=int)
    parser.add_argument("--dir", type=Path)
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--restart", action="store_true")
    options = parser.parse_args(argv)
    if options.apply_verified_update and (
        options.source is None or not options.digest or not options.size or not options.pid
        or options.size < 0 or options.pid < 0
    ):
        raise ValueError("Update file, digest, size and running process are required.")
    if options.cleanup and (not options.uninstall or not options.pid or options.pid < 0):
        raise ValueError("Uninstall cleanup requires the running uninstaller process.")
    return options


def main() -> int:
    try:
        options = parse_args(sys.argv[1:])
        if options.version:
            print("GhostWireHelper 1.5.4")
        elif options.uninstall:
            uninstall(options)
        else:
            apply_update(options)
    except (OSError, RuntimeError, ValueError, argparse.ArgumentError, subprocess.SubprocessError) as exc:
        log(str(exc))
        if "--silent" not in sys.argv[1:]:
            message(str(exc), error=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
