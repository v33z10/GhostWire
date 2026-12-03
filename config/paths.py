"""Filesystem locations and platform defaults."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "GhostWire"
CONFIG_FILENAME = "config.json"

_WINDOWS_MEDIA = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Media"

_ACTIVATION_CANDIDATES = (
    "Windows Notify System Generic.wav",
    "Windows Notify.wav",
    "notify.wav",
    "ding.wav",
)
_DEACTIVATION_CANDIDATES = (
    "Windows Ding.wav",
    "Windows Notify System Generic.wav",
    "ding.wav",
)


def app_dir() -> Path:
    """Directory the application was started from (exe dir when frozen)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def config_path() -> Path:
    """Config location; ``GHOSTWIRE_CONFIG`` overrides it (used by tests)."""
    override = os.environ.get("GHOSTWIRE_CONFIG")
    if override:
        return Path(override)
    return app_dir() / CONFIG_FILENAME


def _first_existing(candidates: tuple[str, ...]) -> str:
    for name in candidates:
        candidate = _WINDOWS_MEDIA / name
        if candidate.is_file():
            return str(candidate)
    return ""


def default_activation_sound() -> str:
    return _first_existing(_ACTIVATION_CANDIDATES)


def default_deactivation_sound() -> str:
    return _first_existing(_DEACTIVATION_CANDIDATES)
