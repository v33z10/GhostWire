# Build GhostWire into a single executable.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
Set-Location $project

Write-Host "Installing build dependencies..."
python -m pip install --disable-pip-version-check --upgrade pyinstaller | Out-Null

Write-Host "Building dist\GhostWire.exe..."
python -m PyInstaller --noconfirm --clean GhostWire.spec

if (-not (Test-Path "dist\GhostWire.exe")) {
    throw "Build failed: dist\GhostWire.exe not found"
}

$size = [math]::Round((Get-Item "dist\GhostWire.exe").Length / 1MB, 1)
Write-Host "Done: dist\GhostWire.exe ($size MB)"
Write-Host "config.json is created next to the executable on first run."
