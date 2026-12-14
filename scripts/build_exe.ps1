# Build just the portable EXE and NoTemp ZIP with the shared release build.
param(
    [string]$SigningThumbprint,
    [string]$SignToolPath,
    [string]$TimestampUrl = 'http://timestamp.digicert.com'
)

$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'build_installer.ps1') -AppOnly @PSBoundParameters
