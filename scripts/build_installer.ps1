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
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
        throw "The 64-bit .NET Framework C# compiler is required to build Setup."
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
    if (-not (Test-Path "dist\GhostWireHelper\GhostWireHelper.exe")) {
        throw "The GhostWireHelper bundle is missing"
    }

    python -m PyInstaller --noconfirm --clean installer\GhostWireSetup.spec
    if ($LASTEXITCODE -ne 0) { throw "Setup build failed with exit code $LASTEXITCODE" }
    if (-not (Test-Path "dist\GhostWire-Setup\GhostWire-Setup.exe")) {
        throw "The GhostWire-Setup bundle is missing"
    }

    $setupZip = "build\GhostWire-Setup-$appVersion.zip"
    Compress-Archive -Path "dist\GhostWire-Setup\*" -DestinationPath $setupZip -Force
    $launcherVersion = "build\SetupLauncherVersion.cs"
    @(
        'using System.Reflection;'
        ('[assembly: AssemblyVersion("{0}.0")]' -f $appVersion)
        ('[assembly: AssemblyFileVersion("{0}.0")]' -f $appVersion)
        ('[assembly: AssemblyInformationalVersion("{0}")]' -f $appVersion)
    ) | Set-Content -LiteralPath $launcherVersion -Encoding ascii
    & $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ `
        /win32icon:assets\app.ico /reference:System.IO.Compression.dll `
        /reference:System.IO.Compression.FileSystem.dll /reference:System.Windows.Forms.dll `
        "/resource:$setupZip,GhostWire.Setup.zip" "/out:dist\GhostWire-Setup-$appVersion.exe" `
        installer\SetupLauncher.cs $launcherVersion
    if ($LASTEXITCODE -ne 0) { throw "Setup launcher build failed with exit code $LASTEXITCODE" }
    Copy-WithRetry "dist\GhostWire.exe" "dist\GhostWire-$appVersion.exe"
    Write-Host "App:     dist\GhostWire-$appVersion.exe"
    Write-Host "Setup:   dist\GhostWire-Setup-$appVersion.exe"
    Write-Host "Helper:  dist\GhostWireHelper\GhostWireHelper.exe"
    Write-Host "Fallback: $noTempZip"
} finally {
    Pop-Location
}
