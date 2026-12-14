"""GitHub release checking and self-update plumbing."""

from __future__ import annotations

import hashlib
import ctypes
import json
import os
import re
import ssl
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from config.paths import state_dir
from .install_files import check_file
from .platform import run_as_admin
from .update_trust import UpdateError, expected_sha256, is_signed, verify_publisher, verify_update_file

API_LATEST = "https://api.github.com/repos/v33z10/GhostWire/releases/latest"
RELEASES = "https://github.com/v33z10/GhostWire/releases"
METADATA_NAME = "GhostWire-Update.json"
USER_AGENT = "GhostWire-updater"
_VERSION_RE = re.compile(r"[vV]?(\d+(?:\.\d+){0,3})", re.ASCII)
_METADATA_LIMIT = 1024 * 1024
_retry_api_at = 0.0
_rate_lock = threading.Lock()


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    tag: str
    name: str
    url: str
    digest: str
    size: int
    notes: str

    @property
    def release_url(self) -> str:
        return f"{RELEASES}/tag/{urllib.parse.quote(self.tag, safe='')}"

    @property
    def has_package(self) -> bool:
        return self.size > 0 and bool(re.fullmatch(r"sha256:[a-fA-F0-9]{64}", self.digest))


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
    """Pick the installer that updates the whole installed bundle."""
    wanted = f"ghostwire-setup-{version}.exe".lower()
    for asset in assets:
        if isinstance(asset, dict) and str(asset.get("name", "")).lower() == wanted:
            return asset
    return None


def _request(url: str, timeout: float):
    context = ssl.create_default_context()
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
        if url == API_LATEST else {"User-Agent": USER_AGENT},
    )
    return urllib.request.urlopen(request, timeout=timeout, context=context)


def _read_metadata(response) -> dict:
    data = response.read(_METADATA_LIMIT + 1)
    if len(data) > _METADATA_LIMIT:
        raise ValueError("Release metadata is too large")
    payload = json.loads(data)
    if not isinstance(payload, dict):
        raise ValueError("Invalid release metadata")
    return payload


def _release_info(tag: str, current: str, data: dict, notes: str = "") -> UpdateInfo | None:
    if not is_newer(tag, current):
        return None
    version = tag.lstrip("vV")
    name = f"GhostWire-Setup-{version}.exe"
    size = data.get("size")
    return UpdateInfo(
        version=version,
        tag=tag,
        name=name,
        url=f"{RELEASES}/download/{tag}/{name}",
        digest=str(data.get("digest") or ""),
        size=size if type(size) is int and 0 < size <= 512 * 1024 * 1024 else 0,
        notes=notes[:4000],
    )


def _public_release(current: str, timeout: float) -> UpdateInfo | None:
    with _request(f"{RELEASES}/latest", timeout) as response:
        release_url = response.geturl()
    base = f"{RELEASES}/tag/"
    tag = urllib.parse.unquote(release_url[len(base):]) if release_url.startswith(base) else ""
    if not parse_version(tag):
        raise UpdateError("The public GitHub release page did not return a version.")
    if not is_newer(tag, current):
        return None
    manifest_url = f"{RELEASES}/download/{tag}/{METADATA_NAME}"
    try:
        with _request(manifest_url, timeout) as response:
            data = _read_metadata(response)
        if data.get("version") == tag.lstrip("vV") and data.get("name") == f"GhostWire-Setup-{tag.lstrip('vV')}.exe":
            return _release_info(tag, current, data, str(data.get("notes") or ""))
    except urllib.error.HTTPError as error:
        error.close()
    except (OSError, ValueError):
        pass
    return _release_info(tag, current, {})


def check_for_update(current: str, timeout: float = 15.0) -> UpdateInfo | None:
    """Check GitHub REST or public release files on an API rate limit."""
    global _retry_api_at
    with _rate_lock:
        try_api = time.time() >= _retry_api_at
    try:
        if try_api:
            try:
                with _request(API_LATEST, timeout) as response:
                    payload = _read_metadata(response)
                tag = str(payload.get("tag_name") or "").strip()
                if not is_newer(tag, current):
                    return None
                assets = payload.get("assets")
                asset = select_asset(assets, tag.lstrip("vV")) if isinstance(assets, list) else None
                info = _release_info(tag, current, asset or {}, str(payload.get("body") or ""))
                if info and info.has_package:
                    return info
            except urllib.error.HTTPError as error:
                if error.code not in {403, 429}:
                    raise
                headers = error.headers or {}
                now = time.time()
                retry_after = str(headers.get("Retry-After", ""))
                resets_at = str(headers.get("X-RateLimit-Reset", ""))
                retry_after = int(retry_after) if retry_after.isdecimal() and len(retry_after) <= 8 else 60
                resets_at = int(resets_at) if resets_at.isdecimal() and len(resets_at) <= 12 else 0
                with _rate_lock:
                    _retry_api_at = max(_retry_api_at, now + retry_after, resets_at)
                error.close()
        return _public_release(current, timeout)
    except (OSError, ValueError) as exc:
        raise UpdateError(str(exc)) from exc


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
    if safe_name in {".", ".."}:
        raise UpdateError("Invalid update filename.")
    target = target_dir / safe_name
    try:
        verify_update_file(target, info.digest, info.size)
    except (OSError, UpdateError):
        pass
    else:
        if progress:
            progress(100)
        return target
    partial = None
    digest = hashlib.sha256()

    try:
        with _request(info.url, timeout) as response, tempfile.NamedTemporaryFile(
            dir=target_dir, prefix=".ghostwire-", suffix=".part", delete=False,
        ) as stream:
            partial = Path(stream.name)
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
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)


def launch_installer(source: Path, info: UpdateInfo) -> None:
    """Revalidate the installer and keep it read-only until Windows starts it."""
    if not getattr(sys, "frozen", False):
        raise UpdateError("An installation of GhostWire is required.")
    if source.resolve().parent != update_dir().resolve() or source.name != info.name or not check_file(source):
        raise UpdateError("The downloaded installer could not be identified.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                   ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    kernel.CreateFileW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.CreateFileW(str(source), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise UpdateError("Could not lock the downloaded installer for verification.")
    try:
        verify_update_file(source, info.digest, info.size)
        verify_publisher(Path(sys.executable), source)
        run_as_admin(
            source, ["--silent", "--upgrade", "--dir", str(Path(sys.executable).parent),
                     "--wait-pid", str(os.getpid())], source.parent,
        )
    except OSError as exc:
        raise UpdateError("Could not start the verified installer.") from exc
    finally:
        kernel.CloseHandle(handle)
