"""GhostWire entry point.

Run with::

    python main.py
"""

from __future__ import annotations

import faulthandler
import logging
import subprocess
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from config.paths import log_dir, state_dir
from core.installed_launch import managed_install_dir, start_installed_launch
from core.platform import is_admin
from core.windows_shell import set_process_app_id

LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"


def _configure_logging() -> None:
    root = logging.getLogger()
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    formatter = logging.Formatter(LOG_FORMAT)

    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(formatter)
    root.addHandler(stream)

    try:
        directory = log_dir()
        directory.mkdir(parents=True, exist_ok=True)
        crash_stream = open(directory / "crash.log", "a", encoding="utf-8")  # noqa: SIM115
        faulthandler.enable(file=crash_stream, all_threads=True)
        file_handler = RotatingFileHandler(
            directory / "ghostwire.log",
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:  # read-only installation directory
        pass


def _acquire_instance_lock():
    """One GhostWire at a time; waits briefly so UAC relaunch can take over."""
    if sys.platform != "win32":
        return object()
    import ctypes
    import time

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    for _ in range(30):
        handle = kernel32.CreateMutexW(None, False, "Local\\GhostWireSingleton")
        if not handle:
            return None
        if kernel32.GetLastError() != 183:  # ERROR_ALREADY_EXISTS
            return handle
        kernel32.CloseHandle(handle)
        time.sleep(0.1)
    return None


def main() -> int:
    if sys.platform == "win32" and getattr(sys, "frozen", False) and not is_admin():
        import ctypes

        executable = Path(sys.executable)
        try:
            if executable.parent == managed_install_dir():
                start_installed_launch(executable)
                return 0
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            russian = (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x19
            message = (
                "Не удалось запустить GhostWire. Переустановите программу из своей учётной записи администратора."
                if russian else
                "GhostWire could not start. Reinstall it from your Windows administrator account."
            )
            ctypes.windll.user32.MessageBoxW(None, f"{message}\n\n{exc}", "GhostWire", 0x10)
            return 1
    _configure_logging()
    log = logging.getLogger("ghostwire")
    if sys.platform == "win32":
        try:
            set_process_app_id()
        except OSError:
            log.warning("Windows taskbar identity could not be set", exc_info=True)

    instance = _acquire_instance_lock()
    if instance is None:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None,
            "GhostWire is already running. Use the existing window.",
            "GhostWire",
            0x40,
        )
        return 0

    try:
        from ui.app import GhostWireApp
    except Exception:  # noqa: BLE001 - dependency problems must be explained, not dumped
        log.exception("GhostWire could not import its interface")
        print(
            "GhostWire failed to start. Install the dependencies first:\n"
            "    pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1

    try:
        app = GhostWireApp()
    except Exception:  # noqa: BLE001
        log.exception("GhostWire failed to create the main window")
        return 1

    log.info(
        "GhostWire %s started (state dir: %s, config: %s)",
        app.VERSION,
        state_dir(),
        state_dir() / "config.json",
    )

    def report_exception(exc_type, exc_value, exc_traceback) -> None:  # noqa: ANN001
        log.error("unhandled UI exception", exc_info=(exc_type, exc_value, exc_traceback))

    app.report_callback_exception = report_exception  # type: ignore[method-assign]
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
