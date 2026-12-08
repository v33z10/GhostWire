"""GhostWire helper: install-time self-update and uninstall.

Runs as a small windowed exe next to GhostWire.exe. Two modes:

    GhostWireHelper.exe --update --target X --source Y --pid N [--restart]
    GhostWireHelper.exe --uninstall [--dir X] [--silent]

The update mode waits for the running app to exit, replaces the exe and
optionally starts it again. The uninstall mode removes shortcuts, the
uninstall registry entry, the install directory and the AppData folder.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

APP_NAME = "GhostWire"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"
CREATE_NO_WINDOW = 0x08000000
SYNCHRONIZE = 0x00100000


# --------------------------------------------------------------------- logging
def log(message: str) -> None:
    try:
        base = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME / "logs"
        base.mkdir(parents=True, exist_ok=True)
        with (base / "helper.log").open("a", encoding="utf-8") as stream:
            stream.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass


def message(text: str, error: bool = False) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(
            None, text, APP_NAME, 0x10 if error else 0x40
        )
    except Exception:  # pragma: no cover
        pass


# ---------------------------------------------------------------------- update
def wait_for_pid(pid: int, timeout_ms: int = 90_000) -> None:
    if pid <= 0:
        return
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return
    try:
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.WaitForSingleObject(handle, timeout_ms)
    finally:
        kernel32.CloseHandle(handle)


def replace_file(source: Path, target: Path) -> bool:
    for _ in range(60):
        try:
            os.replace(source, target)
            return True
        except PermissionError:
            time.sleep(0.5)
        except OSError as exc:
            log(f"replace failed: {exc}")
            time.sleep(0.5)
    try:
        shutil.copy2(source, target)
        source.unlink(missing_ok=True)
        return True
    except OSError as exc:
        log(f"copy fallback failed: {exc}")
        return False


def update_mode(args: list[str]) -> int:
    target = Path(args[args.index("--target") + 1])
    source = Path(args[args.index("--source") + 1])
    pid = int(args[args.index("--pid") + 1]) if "--pid" in args else 0
    restart = "--restart" in args
    log(f"update start target={target} source={source} pid={pid} restart={restart}")
    if not source.is_file():
        message("Update file is missing. Download the latest release manually.", error=True)
        return 1
    wait_for_pid(pid)
    if not replace_file(source, target):
        message(
            "Could not replace GhostWire.exe. Close the app and try again, "
            "or reinstall from the setup.",
            error=True,
        )
        return 1
    log("update replaced exe")
    if restart:
        try:
            subprocess.Popen([str(target)], cwd=str(target.parent), close_fds=True)
        except OSError as exc:
            log(f"restart failed: {exc}")
            message("GhostWire was updated but could not be restarted.", error=True)
            return 1
    return 0


# ------------------------------------------------------------------- uninstall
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
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def remove_shortcuts() -> None:
    for path in (
        desktop_dir() / f"{APP_NAME}.lnk",
        start_menu_dir() / f"{APP_NAME}.lnk",
    ):
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log(f"shortcut removal failed {path}: {exc}")
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except FileNotFoundError:
        pass
    except OSError as exc:
        log(f"registry removal failed: {exc}")


def delete_task() -> None:
    try:
        subprocess.run(
            ["schtasks", "/Delete", "/TN", "GhostWire", "/F"],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
    except OSError:
        pass


def launch_mode(args: list[str]) -> int:
    task = args[args.index("--task") + 1] if "--task" in args else ""
    target = args[args.index("--target") + 1] if "--target" in args else ""
    if task:
        try:
            result = subprocess.run(
                ["schtasks", "/Run", "/TN", task],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
                check=False,
            )
            if result.returncode == 0:
                log(f"launched via task {task}")
                return 0
            log(f"task launch failed ({result.returncode}): {result.stderr!r}")
        except OSError as exc:
            log(f"task launch error: {exc}")
    if target:
        try:
            subprocess.Popen(
                [target], cwd=str(Path(target).parent), close_fds=True
            )
            log(f"launched directly {target}")
            return 0
        except OSError as exc:
            log(f"direct launch failed: {exc}")
            message("Could not start GhostWire. Reinstall it from the setup.", error=True)
    return 1


def close_app() -> None:
    for image in ("GhostWire.exe",):
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", image],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
                check=False,
            )
        except OSError:
            pass


def remove_tree(path: Path) -> None:
    for _ in range(20):
        if not path.exists():
            return
        try:
            shutil.rmtree(path)
            return
        except OSError:
            time.sleep(0.3)


def schedule_self_delete(exe: Path) -> None:
    if not getattr(sys, "frozen", False):
        return
    try:
        subprocess.Popen(
            f'cmd /c ping -n 3 127.0.0.1 >nul & del /f /q "{exe}"',
            shell=True,
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError:
        pass


def uninstall_mode(args: list[str]) -> int:
    silent = "--silent" in args
    cleanup = "--cleanup" in args
    if "--dir" in args:
        install_dir = Path(args[args.index("--dir") + 1])
    elif getattr(sys, "frozen", False):
        install_dir = Path(sys.executable).parent
    else:
        message("Run the uninstaller from the installed GhostWire folder.", error=True)
        return 1

    if not silent and not cleanup:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        confirmed = messagebox.askyesno(
            "GhostWire",
            "Удалить GhostWire, ярлыки и настройки?",
        )
        root.destroy()
        if not confirmed:
            return 0

    if not cleanup and getattr(sys, "frozen", False):
        # The running exe cannot delete its own directory; work from %TEMP%.
        temp = Path(tempfile.gettempdir()) / f"GhostWireUninstall-{os.getpid()}.exe"
        try:
            shutil.copy2(sys.executable, temp)
            child = [str(temp), "--uninstall", "--cleanup", "--dir", str(install_dir)]
            if silent:
                child.append("--silent")
            subprocess.Popen(child, close_fds=True, creationflags=CREATE_NO_WINDOW)
            return 0
        except OSError as exc:
            log(f"uninstall copy failed: {exc}")
            message("Could not start the uninstaller.", error=True)
            return 1

    log(f"uninstall cleanup dir={install_dir}")
    close_app()
    delete_task()
    remove_shortcuts()
    remove_tree(install_dir)
    appdata = os.environ.get("APPDATA")
    if appdata:
        remove_tree(Path(appdata) / APP_NAME)
    if cleanup and getattr(sys, "frozen", False):
        schedule_self_delete(Path(sys.executable))
    if not silent:
        message("GhostWire removed.")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if "--launch" in args:
        return launch_mode(args)
    if "--update" in args:
        return update_mode(args)
    if "--uninstall" in args:
        return uninstall_mode(args)
    if "--version" in args:
        print("GhostWireHelper 1.5.2")
        return 0
    message("Unknown helper mode.", error=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
