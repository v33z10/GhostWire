"""Translation catalogs and the runtime translator."""

from __future__ import annotations

from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parent

from .i18n import I18n  # noqa: E402  (import after LOCALES_DIR to avoid a cycle)

__all__ = ["I18n", "LOCALES_DIR"]
