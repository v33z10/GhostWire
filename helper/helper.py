"""Windows helper for scoped uninstallation."""

from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

from core.install_files import HELPER_RUNTIME, check_runtime, install_directory, launch_uninstall_cleanup, read_install_manifest
from core.installed_launch import managed_install_dir
from core.platform import is_admin, run_as_admin
from core.uninstall import remove_owned_files
from core.version import VERSION
from core.windows_tools import ps_literal, start_powershell, wait_for_pid

APP_NAME = "GhostWire"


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
    executable = Path(sys.executable)
    launched_from = install_directory(executable.parent)
    directory = install_directory(options.dir or launched_from)
    if options.cleanup and not launched_from.name.startswith("GhostWire-uninstall-"):
        raise ValueError("Start uninstall.exe from the installed GhostWire folder.")
    if not options.cleanup and directory != launched_from:
        raise ValueError("Start uninstall.exe from the installed GhostWire folder.")
    manifest = read_install_manifest(directory)
    if manifest is None:
        raise ValueError(f"No GhostWire installation was found at {directory}.")
    managed = manifest.get("scheduled_launch") is True and directory == managed_install_dir()
    if is_admin() and (not managed or options.cleanup and launched_from.parent != directory.parent):
        raise OSError("Select Remove in GhostWire Setup to uninstall with administrator rights.")
    if managed and not is_admin():
        arguments = ["--uninstall", "--dir", str(directory)]
        if options.silent:
            arguments.append("--silent")
        if options.cleanup:
            raise OSError("GhostWire uninstall cleanup requires administrator rights.")
        run_as_admin(executable, arguments, directory)
        return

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
    launch_uninstall_cleanup(executable, directory, options.silent, managed=managed)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="GhostWireHelper", exit_on_error=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--uninstall", action="store_true")
    mode.add_argument("--version", action="store_true")
    parser.add_argument("--pid", type=int)
    parser.add_argument("--dir", type=Path)
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--silent", action="store_true")
    options = parser.parse_args(argv)
    if options.cleanup and (not options.uninstall or not options.pid or options.pid < 0):
        raise ValueError("Uninstall cleanup requires the running uninstaller process.")
    return options


def main() -> int:
    try:
        options = parse_args(sys.argv[1:])
        if options.version:
            print(f"GhostWireHelper {VERSION}")
        elif options.uninstall:
            uninstall(options)
    except (OSError, RuntimeError, ValueError, argparse.ArgumentError, subprocess.SubprocessError) as exc:
        log(str(exc))
        if "--silent" not in sys.argv[1:]:
            message(str(exc), error=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
