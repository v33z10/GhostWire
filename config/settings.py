"""Typed application settings with defensive (de)serialisation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .lab import load_lab_profiles
from .paths import default_activation_sound, default_deactivation_sound

VALID_LANGUAGES = ("en", "ru")
VALID_THEMES = ("dark", "light")
VALID_MODES = ("freeze", "teleport")
VALID_MODULES = ("null", "process", "pydivert")

_GEOMETRY_RE = re.compile(r"^\d{2,5}x\d{2,5}((?:\+-|[+-])\d{1,5}){2}$")

MAX_KEEPALIVE_PATTERNS = 64
MAX_PATTERN_LENGTH = 256


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    return default


def _as_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(minimum, min(maximum, number))


def _as_choice(value: Any, allowed: tuple[str, ...], default: str) -> str:
    if isinstance(value, str) and value in allowed:
        return value
    return default


def _as_text(value: Any, default: str = "", limit: int = 1024) -> str:
    if not isinstance(value, str):
        return default
    return value[:limit]


@dataclass
class Settings:
    """Everything GhostWire persists between runs."""

    language: str = "en"
    theme: str = "dark"
    mode: str = "freeze"

    keepalive_enabled: bool = False
    keepalive_size: int = 180

    auto_shutdown_enabled: bool = False
    auto_shutdown_seconds: int = 15

    hotkey_enabled: bool = True
    hotkey: str = "ctrl+shift+g"
    stop_hotkey: str = ""
    strict_hotkey: bool = True

    always_on_top: bool = True
    auto_update: bool = True
    auto_download: bool = False

    sound_activation_enabled: bool = True
    sound_activation_path: str = field(default_factory=default_activation_sound)
    sound_deactivation_enabled: bool = True
    sound_deactivation_path: str = field(default_factory=default_deactivation_sound)

    network_module: str = "process"
    network_process: str = "RobloxPlayerBeta.exe, Windows10Universal.exe"
    window_geometry: str = ""
    lab_profiles: dict[str, dict] = field(default_factory=dict)

    # ------------------------------------------------------------------ I/O
    def to_dict(self) -> dict[str, Any]:
        return {item.name: getattr(self, item.name) for item in fields(self)}

    @classmethod
    def from_dict(cls, data: Any) -> "Settings":
        defaults = cls()
        if not isinstance(data, dict):
            return defaults

        settings = cls(
            language=_as_choice(data.get("language"), VALID_LANGUAGES, defaults.language),
            theme=_as_choice(data.get("theme"), VALID_THEMES, defaults.theme),
            mode=_as_choice(data.get("mode"), VALID_MODES, defaults.mode),
            keepalive_enabled=_as_bool(data.get("keepalive_enabled"), defaults.keepalive_enabled),
            keepalive_size=_as_int(
                data.get("keepalive_size"), defaults.keepalive_size, 1, 9999
            ),
            auto_shutdown_enabled=_as_bool(
                data.get("auto_shutdown_enabled"), defaults.auto_shutdown_enabled
            ),
            auto_shutdown_seconds=_as_int(
                data.get("auto_shutdown_seconds"), defaults.auto_shutdown_seconds, 1, 3600
            ),
            hotkey_enabled=_as_bool(data.get("hotkey_enabled"), defaults.hotkey_enabled),
            hotkey=_as_text(data.get("hotkey"), defaults.hotkey, 128),
            stop_hotkey=_as_text(data.get("stop_hotkey"), defaults.stop_hotkey, 128),
            strict_hotkey=_as_bool(data.get("strict_hotkey"), defaults.strict_hotkey),
            always_on_top=_as_bool(data.get("always_on_top"), defaults.always_on_top),
            auto_update=_as_bool(data.get("auto_update"), defaults.auto_update),
            auto_download=_as_bool(data.get("auto_download", data.get("auto_update")), defaults.auto_download),
            sound_activation_enabled=_as_bool(
                data.get("sound_activation_enabled"), defaults.sound_activation_enabled
            ),
            sound_activation_path=_as_text(
                data.get("sound_activation_path"), defaults.sound_activation_path, 4096
            ),
            sound_deactivation_enabled=_as_bool(
                data.get("sound_deactivation_enabled"), defaults.sound_deactivation_enabled
            ),
            sound_deactivation_path=_as_text(
                data.get("sound_deactivation_path"), defaults.sound_deactivation_path, 4096
            ),
            network_module=_as_choice(data.get("network_module"), VALID_MODULES, defaults.network_module),
            network_process=_as_text(
                data.get("network_process"), defaults.network_process, 256
            ).strip()
            or defaults.network_process,
            window_geometry=_as_text(data.get("window_geometry"), "", 64),
            lab_profiles=load_lab_profiles(data.get("lab_profiles")),
        )
        if settings.window_geometry and not _GEOMETRY_RE.match(settings.window_geometry):
            settings.window_geometry = ""
        return settings

    def copy(self) -> "Settings":
        return Settings.from_dict(self.to_dict())

    def process_names(self) -> tuple[str, ...]:
        """Target process image names (comma or semicolon separated)."""
        raw = self.network_process.replace(";", ",").split(",")
        names = tuple(name.strip() for name in raw if name.strip())
        return names or ("RobloxPlayerBeta.exe", "Windows10Universal.exe")

    # -------------------------------------------------------------- helpers
    def sound_for(self, kind: str) -> tuple[bool, str]:
        """Return ``(enabled, path)`` for ``"activation"`` or ``"deactivation"``."""
        if kind == "activation":
            return self.sound_activation_enabled, self.sound_activation_path
        return self.sound_deactivation_enabled, self.sound_deactivation_path

    def resolved_sound(self, kind: str) -> Path | None:
        enabled, raw = self.sound_for(kind)
        if not enabled or not raw:
            return None
        path = Path(raw)
        return path if path.is_file() else None
