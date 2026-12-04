param(
    [switch]$SkipApp
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $appSource = Get-Content "ui\app.py" -Raw
    if ($appSource -notmatch 'VERSION\s*=\s*"([0-9.]+)"') { throw "app version not found" }
    $appVersion = $Matches[1]
    $installerSource = Get-Content "installer\version.py" -Raw
    if ($installerSource -notmatch 'VERSION\s*=\s*"([0-9.]+)"') { throw "installer version not found" }
    $installerVersion = $Matches[1]
    if ($appVersion -ne $installerVersion) {
        throw "Version mismatch: app=$appVersion installer=$installerVersion"
    }
    Write-Host "Building GhostWire $appVersion"

    if (-not $SkipApp) {
        python -m PyInstaller --noconfirm --clean GhostWire.spec
    }
    if (-not (Test-Path "dist\GhostWire.exe")) { throw "dist\GhostWire.exe is missing" }

    python -m PyInstaller --noconfirm --clean helper\GhostWireHelper.spec
    if (-not (Test-Path "dist\GhostWireHelper.exe")) { throw "dist\GhostWireHelper.exe is missing" }

    python -m PyInstaller --noconfirm --clean installer\GhostWireSetup.spec
    if (-not (Test-Path "dist\GhostWire-Setup.exe")) { throw "dist\GhostWire-Setup.exe is missing" }

    Copy-Item "dist\GhostWire-Setup.exe" "dist\GhostWire-Setup-$appVersion.exe" -Force
    Copy-Item "dist\GhostWire.exe" "dist\GhostWire-$appVersion.exe" -Force
    Write-Host "App:     dist\GhostWire-$appVersion.exe"
    Write-Host "Setup:   dist\GhostWire-Setup-$appVersion.exe"
    Write-Host "Helper:  dist\GhostWireHelper.exe"
} finally {
    Pop-Location
}
