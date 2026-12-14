"""On-demand Windows launch for the administrator who approved Setup."""

from __future__ import annotations

import ctypes
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from .windows_tools import ps_literal, run_powershell

TASK_NAME = "GhostWire Launch"


def managed_install_dir() -> Path:
    # FOLDERID_ProgramFiles, resolved by Windows independently of the environment.
    folder_id = (ctypes.c_byte * 16).from_buffer_copy(UUID("905e63b6-c1bf-494e-b29c-65b732d3d21a").bytes_le)
    result = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(result)):
        raise OSError("Windows could not locate Program Files.")
    try:
        return Path(result.value) / "GhostWire"
    finally:
        ctypes.windll.ole32.CoTaskMemFree(result)


def prepare_managed_directory(directory: Path) -> None:
    run_powershell(f"""
$path = {ps_literal(directory)}
$owner = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetSecurityDescriptorSddlForm('O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)')
if (-not [IO.Directory]::Exists($path)) {{
    [void][IO.Directory]::CreateDirectory($path, $acl)
}}
$actual = Get-Acl -LiteralPath $path
$formatRule = {{ '{0}/{1}/{2}/{3}/{4}' -f $_.IdentityReference, $_.FileSystemRights,
    $_.InheritanceFlags, $_.PropagationFlags, $_.AccessControlType }}
$expectedRules = $acl.GetAccessRules($true, $true, $owner.GetType()) | ForEach-Object $formatRule | Sort-Object
$actualRules = $actual.GetAccessRules($true, $true, $owner.GetType()) | ForEach-Object $formatRule | Sort-Object
if (-not $actual.AreAccessRulesProtected -or $actual.GetOwner($owner.GetType()) -ne $owner -or
    ($actualRules -join '|') -ne ($expectedRules -join '|')) {{
    throw 'The GhostWire folder in Program Files does not have the required Windows permissions.'
}}
""")


def secure_program_file_owners(directory: Path, names: tuple[str, ...]) -> None:
    paths = ", ".join(ps_literal(directory / name) for name in names)
    run_powershell(f"""
$icacls = [IO.Path]::Combine([Environment]::SystemDirectory, 'icacls.exe')
foreach ($path in @({paths})) {{
    $output = & $icacls $path /setowner '*S-1-5-32-544' /T /L /Q 2>&1
    if ($LASTEXITCODE -ne 0) {{ throw "Could not protect ownership of $path. $output" }}
}}
""", timeout=90)


def task_command(script: str) -> str:
    return run_powershell(f"""
$service = New-Object -ComObject 'Schedule.Service'
$service.Connect()
$folder = $service.GetFolder('\\')
$name = {ps_literal(TASK_NAME)}
{script}
""")


def checked_task(app: Path) -> str:
    return f"""
$task = $null
try {{ $task = $folder.GetTask($name) }} catch {{
    for ($cause = $_.Exception; $null -ne $cause; $cause = $cause.InnerException) {{
        if ($cause.HResult -in @(-2147024894, -2147024893)) {{ break }}
    }}
    if ($null -eq $cause) {{ throw }}
}}
if ($null -ne $task) {{
    $definition = $task.Definition
    if ($definition.RegistrationInfo.Source -ne 'GhostWire Setup' -or $definition.Actions.Count -ne 1 -or
        $definition.Actions.Item(1).Path -ne {ps_literal(app)}) {{
        throw 'A different scheduled task already uses the GhostWire Launch name.'
    }}
}}
"""


@contextmanager
def pause_installed_launch(app: Path):
    """Block new launches while the installed files are being changed."""
    paused = task_command(checked_task(app) + """
if ($null -ne $task -and $task.Enabled) {
    $task.Enabled = $false
    'PAUSED'
}
""") == "PAUSED"
    try:
        yield
    except Exception:
        if paused:
            task_command(checked_task(app) + "\nif ($null -ne $task) { $task.Enabled = $true }")
        raise


def register_installed_launch(app: Path) -> None:
    task_command(checked_task(app) + f"""
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$definition = $service.NewTask(0)
$definition.RegistrationInfo.Source = 'GhostWire Setup'
$definition.Principal.UserId = $sid
$definition.Principal.LogonType = 3  # InteractiveToken
$definition.Principal.RunLevel = 1  # HighestAvailable
$definition.Settings.DisallowStartIfOnBatteries = $false
$definition.Settings.StopIfGoingOnBatteries = $false
$definition.Settings.ExecutionTimeLimit = 'PT0S'
$definition.Settings.MultipleInstances = 2  # IgnoreNew
$action = $definition.Actions.Create(0)  # Exec
$action.Path = {ps_literal(app)}
$action.WorkingDirectory = {ps_literal(app.parent)}
# Create or update, with an explicit ACL that gives the signed-in user read/execute only.
$security = "O:BAG:SYD:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGX;;;$sid)"
[void]$folder.RegisterTaskDefinition($name, $definition, 22, $sid, $null, 3, $security)
""")


def unregister_installed_launch(app: Path) -> None:
    task_command(checked_task(app) + "\nif ($null -ne $task) { $folder.DeleteTask($name, 0) }")


def start_installed_launch(app: Path) -> None:
    task_command(checked_task(app) + """
if ($null -eq $task -or -not $task.Enabled) { throw 'The GhostWire launch task is unavailable.' }
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$principal = $task.Definition.Principal.UserId
$owner = if ($principal.StartsWith('S-1-')) { $principal } else {
    [Security.Principal.NTAccount]::new($principal).Translate([Security.Principal.SecurityIdentifier]).Value
}
if ($owner -ne $sid) { throw 'GhostWire was installed for a different Windows account.' }
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
[void]$task.RunEx($null, 12, $session, $sid)  # Use this session and the specified user SID.
""")
