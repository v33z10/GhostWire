"""Windows operations shared by setup, the app and its helper."""

from __future__ import annotations

import base64
import ctypes
import subprocess
import sys
from pathlib import Path


def ps_literal(value: str | Path) -> str:
    # PowerShell also recognizes these Unicode characters as single quotes.
    escaped = str(value).translate(str.maketrans({quote: quote * 2 for quote in "'‘’‚‛"}))
    return f"'{escaped}'"


def powershell_command(script: str) -> list[str]:
    directory = ctypes.create_unicode_buffer(32768)
    if not 0 < ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory)) < len(directory):
        raise OSError("Could not locate the Windows system directory.")
    executable = Path(directory.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    preamble = """
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$env:PSModulePath = [IO.Path]::Combine($PSHOME, 'Modules')
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
"""
    wrapped = preamble + "try {\n    & {\n" + script + "\n    }\n    exit 0\n} catch {\n"
    wrapped += "    [Console]::Error.WriteLine($_.Exception.Message)\n    exit 1\n}\n"
    command = base64.b64encode(wrapped.encode("utf-16-le"))
    return [str(executable), "-NoProfile", "-NonInteractive", "-EncodedCommand", command.decode("ascii")]


def start_powershell(script: str, **kwargs) -> subprocess.Popen:
    command = powershell_command(script)
    bundle = getattr(sys, "_MEIPASS", None)
    set_dll_directory = ctypes.windll.kernel32.SetDllDirectoryW
    set_dll_directory.argtypes = [ctypes.c_wchar_p]
    if bundle:
        set_dll_directory(None)
    try:
        return subprocess.Popen(command, cwd=Path(command[0]).parent, creationflags=subprocess.CREATE_NO_WINDOW, **kwargs)
    finally:
        if bundle:
            set_dll_directory(bundle)


def run_powershell(script: str, *, timeout: float = 30) -> str:
    with start_powershell(script, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise
    if process.returncode:
        detail = stderr.decode("utf-8", "replace").strip()
        if detail.startswith("#< CLIXML"):
            detail = ""
        raise OSError(detail or f"PowerShell returned exit code {process.returncode}.")
    return stdout.decode("utf-8", "replace").strip()


def remove_legacy_task(app: Path, *, allow_elevation: bool = True) -> None:
    """Unregister the old elevated shortcut for this installation, if present."""
    cleanup = rf"""
$expected = {ps_literal(app)}
$operation = 'read the old GhostWire startup task'
try {{
    $scheduler = [IO.Path]::Combine([Environment]::SystemDirectory, 'schtasks.exe')
    $definition = & {{
        $ErrorActionPreference = 'Continue'
        & $scheduler /Query /TN '\GhostWire' /XML 2>$null
    }}
    $visible = $LASTEXITCODE -eq 0
    if ($visible) {{
        $commands = ([xml]($definition -join "`n")).Task.Actions.Exec.Command
        if ($expected -notin $commands -and -not ($commands -match '[?\uFFFD]')) {{ return }}
    }}
}} catch {{
    $visible = $true
}}
$operation = 'load the Windows ScheduledTasks module'
try {{
    Import-Module -Name ([IO.Path]::Combine($env:PSModulePath, 'ScheduledTasks', 'ScheduledTasks.psd1'))
    $operation = 'find the old GhostWire startup task'
    try {{
        $task = Get-ScheduledTask -TaskName 'GhostWire' | Where-Object {{ $_.TaskPath -eq [string][char]92 }}
    }} catch {{
        if (-not $visible -and (
            $_.FullyQualifiedErrorId -like 'CmdletizationQuery_NotFound*,Get-ScheduledTask' -or
            $_.FullyQualifiedErrorId -match '^HRESULT 0x8007000[23],' -or
            $_.Exception.HResult -in @(-2147024894, -2147024893)
        )) {{ return }}
        throw
    }}
    foreach ($action in $task.Actions) {{
        if ($action.Execute -ne $expected) {{ continue }}
        $operation = 'remove the old GhostWire startup task'
        if ($task.State -eq 'Running') {{ Stop-ScheduledTask -InputObject $task | Out-Null }}
        Unregister-ScheduledTask -InputObject $task -Confirm:$false
        return
    }}
}} catch {{
    if ($allowElevation) {{
        if ($_.CategoryInfo.Category -eq 'PermissionDenied') {{
            'NEEDS_ELEVATION'
            return
        }}
        for ($cause = $_.Exception; $null -ne $cause; $cause = $cause.InnerException) {{
            if ($cause.HResult -in @(-2147024891, -2147217405)) {{ # Win32 or WMI access denied.
                'NEEDS_ELEVATION'
                return
            }}
        }}
    }}
    throw "Could not ${{operation}}. $($_.Exception.Message) [$($_.FullyQualifiedErrorId)]"
}}
"""
    if run_powershell("$allowElevation = $true\n" + cleanup) != "NEEDS_ELEVATION":
        return

    try:
        if not allow_elevation:
            raise PermissionError("Administrator approval is required.")
        executable, *arguments = powershell_command("$allowElevation = $false\n" + cleanup)
        run_powershell(f"""
$process = Start-Process -FilePath {ps_literal(executable)} -ArgumentList {ps_literal(' '.join(arguments))} `
    -Verb RunAs -WindowStyle Hidden -Wait -PassThru
if ($process.ExitCode -ne 0) {{ throw 'Could not remove the legacy GhostWire task.' }}
""", timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        russian = (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x19
        message = (
            "Не удалось удалить старую задачу запуска GhostWire. Повторите операцию и подтвердите запрос Windows на права администратора."
            if russian else
            "Could not remove the old GhostWire startup task. Try again and approve the Windows administrator prompt."
        )
        raise PermissionError(message) from exc
