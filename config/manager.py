"""Persistence for :class:`~config.settings.Settings`.

Writes are atomic (temp file + ``os.replace``) so a crash mid-save can never
leave a truncated ``config.json`` behind.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .paths import config_path
from .settings import Settings

__all__ = ["ConfigManager"]


class ConfigManager:
    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path else config_path()
        self.last_error: str | None = None

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> Settings:
        """Read settings, falling back to defaults for missing/broken files."""
        self.last_error = None
        if not self._path.is_file():
            return Settings()
        try:
            raw = self._path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError) as exc:
            self.last_error = str(exc)
            self._quarantine()
            return Settings()
        if not isinstance(data, dict):
            self.last_error = "config root is not an object"
            return Settings()
        return Settings.from_dict(data)

    def save(self, settings: Settings) -> bool:
        """Persist ``settings``; returns ``False`` and records ``last_error`` on failure."""
        self.last_error = None
        payload = json.dumps(settings.to_dict(), indent=2, ensure_ascii=False) + "\n"
        directory = self._path.parent
        try:
            directory.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=directory,
                prefix=".config-",
                suffix=".tmp",
                delete=False,
            )
            try:
                with handle as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(handle.name, self._path)
            finally:
                if os.path.exists(handle.name):
                    try:
                        os.unlink(handle.name)
                    except OSError:
                        pass
            return True
        except OSError as exc:
            self.last_error = str(exc)
            return False

    def _quarantine(self) -> None:
        """Keep a broken file around for inspection instead of silently dropping it."""
        try:
            backup = self._path.with_suffix(".json.broken")
            os.replace(self._path, backup)
        except OSError:
            pass
