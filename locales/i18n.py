"""Localisation core.

Catalogs live in ``locales/<code>.json`` as nested objects. Lookup uses dotted
paths (``"status.idle"``), so adding a language means dropping one JSON file
next to the existing ones — no code changes required.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Callable, Iterable

from . import LOCALES_DIR

__all__ = ["I18n", "LOCALES_DIR"]

Listener = Callable[[str], None]


class I18n:
    """Loads catalogs and resolves translated strings at runtime."""

    def __init__(
        self,
        locales_dir: Path | None = None,
        language: str = "en",
        fallback: str = "en",
    ) -> None:
        self._dir = Path(locales_dir) if locales_dir else LOCALES_DIR
        self._fallback = fallback
        self._catalogs: dict[str, dict] = {}
        self._listeners: list[Listener] = []
        self._lock = threading.RLock()
        self._missing: set[str] = set()
        self._load_catalogs()
        self._language = language if language in self._catalogs else self._default_language()

    # -- catalog loading ----------------------------------------------------
    def _load_catalogs(self) -> None:
        for path in sorted(self._dir.glob("*.json")):
            try:
                with path.open("r", encoding="utf-8") as handle:
                    data = json.load(handle)
                if isinstance(data, dict):
                    self._catalogs[path.stem] = data
            except (OSError, json.JSONDecodeError):
                # A broken catalog must not prevent the application from starting.
                continue
        if not self._catalogs:
            self._catalogs[self._fallback] = {}

    def _default_language(self) -> str:
        return self._fallback if self._fallback in self._catalogs else next(iter(self._catalogs))

    # -- public API ---------------------------------------------------------
    @property
    def language(self) -> str:
        with self._lock:
            return self._language

    def available_languages(self) -> list[str]:
        with self._lock:
            return sorted(self._catalogs)

    def set_language(self, code: str) -> bool:
        """Switch the active language. Returns ``True`` when it changed."""
        with self._lock:
            if code not in self._catalogs or code == self._language:
                return False
            self._language = code
        self._notify(code)
        return True

    def subscribe(self, callback: Listener) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def unsubscribe(self, callback: Listener) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def _notify(self, code: str) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(code)
            except Exception:  # pragma: no cover - UI listeners must not break i18n
                continue

    def t(self, key: str, **kwargs: object) -> str:
        """Translate ``key`` and interpolate ``kwargs`` with ``str.format``."""
        text = self._lookup(self._language, key)
        if text is None:
            text = self._lookup(self._fallback, key)
        if text is None:
            with self._lock:
                self._missing.add(key)
            return key
        if kwargs:
            try:
                return text.format(**kwargs)
            except (KeyError, IndexError, ValueError):
                return text
        return text

    def _lookup(self, language: str, key: str) -> str | None:
        with self._lock:
            catalog = self._catalogs.get(language)
        if not catalog:
            return None
        node: object = catalog
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return None
            node = node[part]
        return node if isinstance(node, str) else None

    def format_combo(self, tokens: Iterable[str]) -> str:
        """Render key tokens as a localised shortcut label."""
        parts: list[str] = []
        for token in tokens:
            if token.startswith("mouse_"):
                parts.append(self.t(f"hotkey.mouse.{token[6:]}"))
            elif token in _NAMED_KEYS:
                parts.append(self.t(f"hotkey.keys.{token}"))
            else:
                parts.append(token.upper())
        return " + ".join(parts)


_NAMED_KEYS = {
    "ctrl",
    "alt",
    "shift",
    "win",
    "space",
    "enter",
    "esc",
    "tab",
    "backspace",
    "delete",
    "insert",
    "home",
    "end",
    "pageup",
    "pagedown",
    "up",
    "down",
    "left",
    "right",
    "printscreen",
    "pause",
    "capslock",
}
