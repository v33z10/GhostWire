param(
    [switch]$SkipApp,
    [switch]$AppOnly,
    [ValidatePattern('^[0-9A-Fa-f]{40}$')]
    [string]$SigningThumbprint,
    [string]$SignToolPath,
    [string]$TimestampUrl = 'http://timestamp.digicert.com'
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

    $versionSource = Get-Content "core\version.py" -Raw
    if ($versionSource -notmatch 'VERSION\s*=\s*"([0-9.]+)"') { throw "GhostWire version not found" }
    $appVersion = $Matches[1]
    if ($SigningThumbprint -and -not $SignToolPath) {
        $SignToolPath = (Get-Command signtool.exe -ErrorAction Stop).Source
    }

    function Sign-Binary([string]$file) {
        if (-not $SigningThumbprint) { return }
        & $SignToolPath sign /sha1 $SigningThumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $file
        if ($LASTEXITCODE -ne 0) { throw "Signing failed: $file" }
        & $SignToolPath verify /pa /tw $file
        if ($LASTEXITCODE -ne 0) { throw "Signature verification failed: $file" }
        $signature = Get-AuthenticodeSignature -LiteralPath $file
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $SigningThumbprint) {
            throw "Unexpected signing certificate: $file"
        }
    }

    function Test-PackagedStartup([string]$file, [string[]]$arguments) {
        $executable = (Resolve-Path -LiteralPath $file).Path
        $probe = Start-Process -FilePath $executable -ArgumentList $arguments -WindowStyle Hidden -PassThru
        try {
            if (-not $probe.WaitForExit(30000)) {
                Stop-Process -InputObject $probe -ErrorAction SilentlyContinue
                throw "Packaged startup check timed out: $file"
            }
            if ($probe.ExitCode -ne 0) { throw "Packaged startup check failed ($($probe.ExitCode)): $file" }
        } finally {
            $probe.Dispose()
        }
    }
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (-not $AppOnly -and -not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
        throw "The 64-bit .NET Framework C# compiler is required to build Setup."
    }
    Write-Host "Building GhostWire $appVersion"

    if (-not $SkipApp) {
        python -m PyInstaller --noconfirm --clean GhostWire.spec
        if ($LASTEXITCODE -ne 0) { throw "GhostWire build failed with exit code $LASTEXITCODE" }
    }
    if (-not (Test-Path "dist\GhostWire.exe")) { throw "dist\GhostWire.exe is missing" }
    Copy-WithRetry "dist\GhostWire.exe" "dist\GhostWire-$appVersion.exe"
    Sign-Binary "dist\GhostWire-$appVersion.exe"

    python -m PyInstaller --noconfirm --clean GhostWireNoTemp.spec
    if ($LASTEXITCODE -ne 0) { throw "No-temp build failed with exit code $LASTEXITCODE" }
    $noTempDir = "dist\GhostWire-$appVersion-NoTemp"
    if (-not (Test-Path "$noTempDir\GhostWire.exe")) { throw "$noTempDir\GhostWire.exe is missing" }
    $noTempZip = "dist\GhostWire-NoTemp-$appVersion.zip"
    Sign-Binary "$noTempDir\GhostWire.exe"
    Compress-Archive -Path "$noTempDir\*" -DestinationPath $noTempZip -Force
    if ($AppOnly) {
        Write-Host "App:     dist\GhostWire-$appVersion.exe"
        Write-Host "Fallback: $noTempZip"
        return
    }

    python -m PyInstaller --noconfirm --clean helper\GhostWireHelper.spec
    if ($LASTEXITCODE -ne 0) { throw "Helper build failed with exit code $LASTEXITCODE" }
    if (-not (Test-Path "dist\GhostWireHelper\GhostWireHelper.exe")) {
        throw "The GhostWireHelper bundle is missing"
    }
    Sign-Binary "dist\GhostWireHelper\GhostWireHelper.exe"
    Test-PackagedStartup "dist\GhostWireHelper\GhostWireHelper.exe" @("--version", "--silent")

    python -m PyInstaller --noconfirm --clean installer\GhostWireSetup.spec
    if ($LASTEXITCODE -ne 0) { throw "Setup build failed with exit code $LASTEXITCODE" }
    if (-not (Test-Path "dist\GhostWire-Setup\GhostWire-Setup.exe")) {
        throw "The GhostWire-Setup bundle is missing"
    }
    Sign-Binary "dist\GhostWire-Setup\GhostWire-Setup.exe"
    Test-PackagedStartup "dist\GhostWire-Setup\GhostWire-Setup.exe" @("--check-runtime")

    $setupZip = "build\GhostWire-Setup-$appVersion.zip"
    Compress-Archive -Path "dist\GhostWire-Setup\*" -DestinationPath $setupZip -Force
    $launcherVersion = "build\SetupLauncherVersion.cs"
    $stagedSetup = "build\GhostWire-Setup-$appVersion-next.exe"
    @(
        'using System.Reflection;'
        ('[assembly: AssemblyVersion("{0}.0")]' -f $appVersion)
        ('[assembly: AssemblyFileVersion("{0}.0")]' -f $appVersion)
        ('[assembly: AssemblyInformationalVersion("{0}")]' -f $appVersion)
    ) | Set-Content -LiteralPath $launcherVersion -Encoding ascii
    & $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ `
        /win32icon:assets\app.ico /win32manifest:installer\SetupLauncher.manifest /reference:System.IO.Compression.dll `
        /reference:System.IO.Compression.FileSystem.dll /reference:System.Windows.Forms.dll `
        "/resource:$setupZip,GhostWire.Setup.zip" "/out:$stagedSetup" `
        installer\SetupLauncher.cs $launcherVersion
    if ($LASTEXITCODE -ne 0) { throw "Setup launcher build failed with exit code $LASTEXITCODE" }
    Sign-Binary $stagedSetup
    $setupPath = "dist\GhostWire-Setup-$appVersion.exe"
    $previousSetup = $null
    if (Test-Path -LiteralPath $setupPath) {
        $previousSetup = "build\GhostWire-Setup-$appVersion-replaced-$([Guid]::NewGuid().ToString('N')).exe"
        Move-Item -LiteralPath $setupPath -Destination $previousSetup -ErrorAction Stop
    }
    try {
        Move-Item -LiteralPath $stagedSetup -Destination $setupPath -ErrorAction Stop
    } catch {
        if ($previousSetup) {
            Move-Item -LiteralPath $previousSetup -Destination $setupPath -ErrorAction Stop
        }
        throw
    }
    if ($previousSetup) {
        Remove-Item -LiteralPath $previousSetup -ErrorAction SilentlyContinue
    }
    $releaseNotes = [regex]::Match((Get-Content 'CHANGELOG.md' -Raw -Encoding UTF8),
        '(?m)^## [^\r\n]+\r?\n(?<notes>[\s\S]*?)(?=^## |\z)').Groups['notes'].Value.Trim()
    $metadata = @{
        version = $appVersion
        name = "GhostWire-Setup-$appVersion.exe"
        size = (Get-Item -LiteralPath $setupPath).Length
        digest = 'sha256:' + (Get-FileHash -LiteralPath $setupPath -Algorithm SHA256).Hash.ToLowerInvariant()
        notes = $releaseNotes
    } | ConvertTo-Json
    [IO.File]::WriteAllText((Join-Path $root 'dist\GhostWire-Update.json'), $metadata, [Text.UTF8Encoding]::new($false))
    Write-Host "App:     dist\GhostWire-$appVersion.exe"
    Write-Host "Setup:   dist\GhostWire-Setup-$appVersion.exe"
    Write-Host "Helper:  dist\GhostWireHelper\GhostWireHelper.exe"
    Write-Host "Fallback: $noTempZip"
    Write-Host 'Metadata: dist\GhostWire-Update.json'
} finally {
    Pop-Location
}
