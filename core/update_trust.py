"""Integrity and publisher checks for staged Windows release binaries."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

from .windows_tools import ps_literal, run_powershell


class UpdateError(RuntimeError):
    """A human-readable update failure."""


def is_signed(executable: Path) -> bool:
    script = f"""
Import-Module -Name ([IO.Path]::Combine($env:PSModulePath, 'Microsoft.PowerShell.Security', 'Microsoft.PowerShell.Security.psd1'))
if ((Get-AuthenticodeSignature -LiteralPath {ps_literal(executable)}).Status -eq 'Valid') {{ 'VERIFIED' }}
"""
    try:
        return run_powershell(script) == "VERIFIED"
    except (OSError, subprocess.SubprocessError) as exc:
        raise UpdateError("Windows could not verify the installed executable.") from exc


def expected_sha256(value: str) -> str:
    match = re.fullmatch(r"sha256:([a-fA-F0-9]{64})", value.strip())
    if match is None:
        raise UpdateError("The release does not provide a valid SHA-256 digest.")
    return match[1].lower()


def verify_update_file(path: Path, digest: str, size: int) -> None:
    if size <= 0 or path.stat().st_size != size:
        raise UpdateError("The update size differs from the release metadata.")
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    if checksum.hexdigest() != expected_sha256(digest):
        raise UpdateError("The update failed SHA-256 verification.")


def verify_publisher(installed: Path, candidate: Path) -> None:
    script = f"""
Import-Module -Name ([IO.Path]::Combine($env:PSModulePath, 'Microsoft.PowerShell.Security', 'Microsoft.PowerShell.Security.psd1'))
$installed = Get-AuthenticodeSignature -LiteralPath {ps_literal(installed)}
$candidate = Get-AuthenticodeSignature -LiteralPath {ps_literal(candidate)}
if ($installed.Status -eq 'Valid' -and $candidate.Status -eq 'Valid' -and
    $installed.SignerCertificate.Thumbprint -and
    $installed.SignerCertificate.Thumbprint -eq $candidate.SignerCertificate.Thumbprint) {{
    'VERIFIED'
}}
"""
    try:
        verified = run_powershell(script) == "VERIFIED"
    except (OSError, subprocess.SubprocessError) as exc:
        raise UpdateError("Windows could not verify the update publisher.") from exc
    if not verified:
        raise UpdateError("The update and installed app must have valid signatures from the same signing certificate. Use the trusted setup to update unsigned builds or change certificates.")
