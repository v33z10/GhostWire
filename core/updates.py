"""GitHub release checking and self-update plumbing."""

from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from config.paths import state_dir
from .platform import is_admin
from .update_trust import UpdateError, expected_sha256, verify_publisher

API_LATEST = "https://api.github.com/repos/v33z10/GhostWire/releases/latest"
USER_AGENT = "GhostWire-updater"
_VERSION_RE = re.compile(r"[vV]?(\d+(?:\.\d+){0,3})", re.ASCII)


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    tag: str
    name: str
    url: str
    digest: str
    size: int
    notes: str


def parse_version(value: str | None) -> tuple[int, ...]:
    if not value:
        return ()
    match = _VERSION_RE.fullmatch(value.strip())
    return tuple(map(int, match[1].split("."))) if match else ()


def is_newer(latest: str, current: str) -> bool:
    new = parse_version(latest)
    old = parse_version(current)
    if not new:
        return False
    length = max(len(new), len(old))
    return new + (0,) * (length - len(new)) > old + (0,) * (length - len(old))


def update_dir() -> Path:
    return state_dir() / "update"


def select_asset(assets: list[dict], version: str) -> dict | None:
    """Pick the portable GhostWire exe, never the setup or helper."""
    wanted = f"ghostwire-{version}.exe".lower()
    for asset in assets:
        if str(asset.get("name", "")).lower() == wanted:
            return asset
    return None


def _request(url: str, timeout: float):
    context = ssl.create_default_context()
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    return urllib.request.urlopen(request, timeout=timeout, context=context)


def check_for_update(current: str, timeout: float = 15.0) -> UpdateInfo | None:
    """Return the latest release if it is newer than ``current``."""
    try:
        with _request(API_LATEST, timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - network errors must stay typed
        raise UpdateError(str(exc)) from exc

    tag = str(payload.get("tag_name", "")).strip()
    if not tag or not is_newer(tag, current):
        return None
    version = tag.lstrip("vV")
    asset = select_asset(payload.get("assets") or [], version)
    if not asset:
        raise UpdateError("release has no portable exe asset")
    return UpdateInfo(
        version=version,
        tag=tag,
        name=str(asset.get("name", f"GhostWire-{version}.exe")),
        url=str(asset.get("browser_download_url", "")),
        digest=str(asset.get("digest") or ""),
        size=int(asset.get("size") or 0),
        notes=str(payload.get("body") or ""),
    )


def download_update(
    info: UpdateInfo,
    directory: Path | None = None,
    timeout: float = 120.0,
    progress: Callable[[int], None] | None = None,
) -> Path:
    """Download and verify the release exe; returns the local path."""
    expected = expected_sha256(info.digest)
    if info.size <= 0:
        raise UpdateError("The release does not provide a valid file size.")
    target_dir = Path(directory) if directory else update_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(info.name).name) or "GhostWire-update.exe"
    target = target_dir / safe_name
    partial = target.with_suffix(target.suffix + ".part")
    digest = hashlib.sha256()

    try:
        with _request(info.url, timeout) as response, partial.open("wb") as stream:
            content_length = response.headers.get("Content-Length")
            if content_length is not None and content_length != str(info.size):
                raise UpdateError("The update size differs from the release metadata.")
            received = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                if received > info.size:
                    raise UpdateError("The update exceeded its expected size.")
                stream.write(chunk)
                digest.update(chunk)
                if progress:
                    progress(min(99, received * 100 // info.size))
        if received != info.size:
            raise UpdateError("The update download ended early.")
        if digest.hexdigest() != expected:
            raise UpdateError("downloaded file failed SHA-256 verification")
        os.replace(partial, target)
        if progress:
            progress(100)
        return target
    except Exception:
        partial.unlink(missing_ok=True)
        raise


def helper_path() -> Path | None:
    if getattr(sys, "frozen", False):
        candidate = Path(sys.executable).with_name("GhostWireHelper.exe")
    else:
        candidate = Path(__file__).resolve().parent.parent / "dist" / "GhostWireHelper" / "GhostWireHelper.exe"
    return candidate if candidate.is_file() else None


def launch_helper(source: Path, info: UpdateInfo, restart: bool = False) -> None:
    """Start the helper that waits for this process and replaces the exe."""
    helper = helper_path()
    if helper is None or not getattr(sys, "frozen", False):
        raise UpdateError("The installed update helper could not be found.")
    if is_admin():
        raise UpdateError("Open GhostWire with standard privileges to apply the update.")
    args = [
        str(helper),
        "--apply-verified-update",
        "--source",
        str(source),
        "--digest",
        info.digest,
        "--size",
        str(info.size),
        "--pid",
        str(os.getpid()),
    ]
    if restart:
        args.append("--restart")
    try:
        subprocess.Popen(
            args,
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise UpdateError("Could not start the installed update helper.") from exc
