param(
    [switch]$SkipApp
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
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
        if ($LASTEXITCODE -ne 0) { throw "GhostWire build failed with exit code $LASTEXITCODE" }
    }
    if (-not (Test-Path "dist\GhostWire.exe")) { throw "dist\GhostWire.exe is missing" }

    python -m PyInstaller --noconfirm --clean GhostWireNoTemp.spec
    if ($LASTEXITCODE -ne 0) { throw "No-temp build failed with exit code $LASTEXITCODE" }
    $noTempDir = "dist\GhostWire-$appVersion-NoTemp"
    if (-not (Test-Path "$noTempDir\GhostWire.exe")) { throw "$noTempDir\GhostWire.exe is missing" }
    $noTempZip = "dist\GhostWire-NoTemp-$appVersion.zip"
    Compress-Archive -Path "$noTempDir\*" -DestinationPath $noTempZip -Force

    python -m PyInstaller --noconfirm --clean helper\GhostWireHelper.spec
    if ($LASTEXITCODE -ne 0) { throw "Helper build failed with exit code $LASTEXITCODE" }
    if (-not (Test-Path "dist\GhostWireHelper.exe")) { throw "dist\GhostWireHelper.exe is missing" }

    python -m PyInstaller --noconfirm --clean installer\GhostWireSetup.spec
    if ($LASTEXITCODE -ne 0) { throw "Setup build failed with exit code $LASTEXITCODE" }
    if (-not (Test-Path "dist\GhostWire-Setup.exe")) { throw "dist\GhostWire-Setup.exe is missing" }

    Copy-WithRetry "dist\GhostWire-Setup.exe" "dist\GhostWire-Setup-$appVersion.exe"
    Copy-WithRetry "dist\GhostWire.exe" "dist\GhostWire-$appVersion.exe"
    Write-Host "App:     dist\GhostWire-$appVersion.exe"
    Write-Host "Setup:   dist\GhostWire-Setup-$appVersion.exe"
    Write-Host "Helper:  dist\GhostWireHelper.exe"
    Write-Host "Fallback: $noTempZip"
} finally {
    Pop-Location
}
