# Build GhostWire into a single executable.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
Set-Location $project

$appSource = Get-Content "ui\app.py" -Raw
if ($appSource -notmatch 'VERSION\s*=\s*"([0-9.]+)"') { throw "App version not found" }
$appVersion = $Matches[1]

function Copy-WithRetry([string]$source, [string]$destination) {
    for ($attempt = 1; $attempt -le 10; $attempt++) {
        try {
            Copy-Item -LiteralPath $source -Destination $destination -Force -ErrorAction Stop
            return
        } catch {
            if ($attempt -eq 10) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
}

Write-Host "Installing build dependencies..."
python -m pip install --disable-pip-version-check --upgrade pyinstaller | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Installing PyInstaller failed with exit code $LASTEXITCODE" }

Write-Host "Building GhostWire $appVersion..."
python -m PyInstaller --noconfirm --clean GhostWire.spec
if ($LASTEXITCODE -ne 0) { throw "GhostWire build failed with exit code $LASTEXITCODE" }

if (-not (Test-Path "dist\GhostWire.exe")) {
    throw "Build failed: dist\GhostWire.exe not found"
}

Write-Host "Building no-temp fallback..."
python -m PyInstaller --noconfirm --clean GhostWireNoTemp.spec
if ($LASTEXITCODE -ne 0) { throw "No-temp build failed with exit code $LASTEXITCODE" }

$noTempDir = "dist\GhostWire-$appVersion-NoTemp"
if (-not (Test-Path "$noTempDir\GhostWire.exe")) {
    throw "No-temp build failed: $noTempDir\GhostWire.exe not found"
}
$noTempZip = "dist\GhostWire-NoTemp-$appVersion.zip"
Compress-Archive -Path "$noTempDir\*" -DestinationPath $noTempZip -Force

Copy-WithRetry "dist\GhostWire.exe" "dist\GhostWire-$appVersion.exe"
$size = [math]::Round((Get-Item "dist\GhostWire-$appVersion.exe").Length / 1MB, 1)
Write-Host "Done: dist\GhostWire-$appVersion.exe ($size MB)"
Write-Host "Fallback: $noTempZip"
Write-Host "config.json is created next to the executable on first run."
