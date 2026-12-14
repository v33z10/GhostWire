"""Windows operations shared by setup, the app and its helper."""

from __future__ import annotations

import base64
import ctypes
import os
import subprocess
import sys
import threading
from pathlib import Path

_launch_lock = threading.Lock()


def wait_for_pid(pid: int, timeout_ms: int = 90_000) -> None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:
            return
        raise ctypes.WinError(error)
    try:
        if kernel.WaitForSingleObject(handle, timeout_ms) != 0:
            raise OSError("The running GhostWire process did not close.")
    finally:
        kernel.CloseHandle(handle)


def ps_literal(value: str | Path) -> str:
    # PowerShell also recognizes these Unicode characters as single quotes.
    escaped = str(value).translate(str.maketrans({quote: quote * 2 for quote in "'‘’‚‛"}))
    return f"'{escaped}'"


def windows_system_directory() -> Path:
    directory = ctypes.create_unicode_buffer(32768)
    if not 0 < ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory)) < len(directory):
        raise OSError("Could not locate the Windows system directory.")
    return Path(directory.value)


def powershell_command(script: str) -> list[str]:
    executable = windows_system_directory() / "WindowsPowerShell" / "v1.0" / "powershell.exe"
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


def start_executable(command: list[str], **kwargs) -> subprocess.Popen:
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        return subprocess.Popen(command, **kwargs)
    with _launch_lock:
        set_dll_directory = ctypes.windll.kernel32.SetDllDirectoryW
        set_dll_directory.argtypes = [ctypes.c_wchar_p]
        set_dll_directory(None)
        try:
            return subprocess.Popen(command, **kwargs)
        finally:
            set_dll_directory(bundle)


def start_frozen_executable(command: list[str], **kwargs) -> subprocess.Popen:
    return start_executable(command, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}, **kwargs)


def inherit_destination_permissions(path: Path, *, tree: bool = False) -> None:
    """Apply the destination parent's ACL after moving private staged files."""
    executable = windows_system_directory() / "icacls.exe"
    arguments = [str(executable), str(path), "/reset", "/L", "/Q"]
    if tree:
        arguments.append("/T")
    with start_executable(
        arguments, cwd=executable.parent, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
    ) as process:
        try:
            output, _ = process.communicate(timeout=90)
        except subprocess.TimeoutExpired as exc:
            process.kill()
            process.communicate()
            raise OSError(f"Windows timed out while applying inherited permissions to {path}.") from exc
    if process.returncode:
        detail = output.decode("oem", errors="replace").strip()
        raise OSError(f"Could not inherit Windows permissions for {path}. {detail}")


def start_powershell(script: str, **kwargs) -> subprocess.Popen:
    command = powershell_command(script)
    return start_executable(command, cwd=Path(command[0]).parent, creationflags=subprocess.CREATE_NO_WINDOW, **kwargs)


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


def launch_as_desktop_user(target: Path | str) -> None:
    """Ask the interactive Explorer desktop to open a file or link."""
    directory = str(target.parent) if isinstance(target, Path) else ""
    run_powershell(f"""
$shell = New-Object -ComObject Shell.Application
$windows = $shell.Windows()
$handle = 0
$desktop = $windows.FindWindowSW(0, 0, 8, [ref]$handle, 1)
if ($null -eq $desktop -or $handle -eq 0) {{ throw 'The Windows desktop is not available.' }}
$desktop.Document.Application.ShellExecute({ps_literal(target)}, '',
    {ps_literal(directory)}, 'open', 1)
""")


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
