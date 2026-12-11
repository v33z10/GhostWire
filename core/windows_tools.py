"""Windows operations shared by setup, the app and its helper."""

from __future__ import annotations

import base64
import ctypes
import subprocess
from pathlib import Path


def ps_literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def powershell_command(script: str) -> list[str]:
    directory = ctypes.create_unicode_buffer(32768)
    if not 0 < ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory)) < len(directory):
        raise OSError("Could not locate the Windows system directory.")
    executable = Path(directory.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    preamble = """
$ErrorActionPreference = 'Stop'
$env:PSModulePath = [IO.Path]::Combine($PSHOME, 'Modules')
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
"""
    command = base64.b64encode((preamble + script).encode("utf-16-le"))
    return [str(executable), "-NoProfile", "-NonInteractive", "-EncodedCommand", command.decode("ascii")]


def run_powershell(script: str) -> str:
    result = subprocess.run(
        powershell_command(script),
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=30,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise OSError(detail or f"PowerShell returned exit code {result.returncode}.")
    return result.stdout.decode("utf-8", "replace").strip()


def remove_legacy_task(app: Path) -> None:
    """Unregister the old elevated shortcut for this installation, if present."""
    run_powershell(f"""
$scheduler = New-Object -ComObject 'Schedule.Service'
$scheduler.Connect()
$folder = $scheduler.GetFolder('\')
foreach ($task in $folder.GetTasks(1)) {{
    if ($task.Name -ne 'GhostWire') {{ continue }}
    foreach ($action in $task.Definition.Actions) {{
        if ($action.Path -eq {ps_literal(app)}) {{
            if ($task.State -eq 4) {{ $task.Stop(0) }}
            $folder.DeleteTask($task.Name, 0)
            break
        }}
    }}
}}
""")
