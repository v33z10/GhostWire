"""Configuration package: typed settings, paths and persistence."""

from __future__ import annotations

from .manager import ConfigManager
from .paths import app_dir, config_path, default_activation_sound, default_deactivation_sound
from .settings import Settings

__all__ = [
    "ConfigManager",
    "Settings",
    "app_dir",
    "config_path",
    "default_activation_sound",
    "default_deactivation_sound",
]
