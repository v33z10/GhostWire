"""Filesystem locations: AppData for state, app directory for assets."""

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


def state_dir() -> Path:
    """Writable per-user directory: ``%APPDATA%\\GhostWire``."""
    base = os.environ.get("APPDATA")
    if base:
        return Path(base) / APP_NAME
    return app_dir()


def uses_override() -> bool:
    return bool(os.environ.get("GHOSTWIRE_CONFIG"))


def config_path() -> Path:
    """Config location; ``GHOSTWIRE_CONFIG`` overrides it (used by tests)."""
    override = os.environ.get("GHOSTWIRE_CONFIG")
    if override:
        return Path(override)
    return state_dir() / CONFIG_FILENAME


def legacy_config_path() -> Path:
    return app_dir() / CONFIG_FILENAME


def log_dir() -> Path:
    return state_dir() / "logs"


def install_manifest() -> Path:
    """``install.json`` written by the setup next to the installed exe."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "install.json"
    return app_dir() / "install.json"


def default_activation_sound() -> str:
    for name in _ACTIVATION_CANDIDATES:
        candidate = _WINDOWS_MEDIA / name
        if candidate.is_file():
            return str(candidate)
    return ""


def default_deactivation_sound() -> str:
    for name in _DEACTIVATION_CANDIDATES:
        candidate = _WINDOWS_MEDIA / name
        if candidate.is_file():
            return str(candidate)
    return ""
