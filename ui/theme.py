"""Design tokens: a single dark theme with an orange accent.

The panel lives above a game, so everything is one flat dark surface, one
accent colour, and clearly separated rows. There is no light mode by design.
"""

from __future__ import annotations

import tkinter.font as tkfont
from dataclasses import dataclass

import customtkinter as ctk

__all__ = ["Palette", "Theme", "PALETTE"]


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str
    surface: str
    surface_alt: str
    surface_high: str
    border: str
    border_strong: str
    text: str
    text_muted: str
    text_faint: str
    accent: str
    accent_hover: str
    accent_soft: str
    accent_text: str
    success: str
    success_soft: str
    danger: str
    danger_hover: str
    warning: str
    warning_soft: str
    switch_knob: str
    overlay: str


PALETTE = Palette(
    name="dark",
    bg="#07080A",
    surface="#1A1F24",
    surface_alt="#23282E",
    surface_high="#2D333A",
    border="#454E58",
    border_strong="#586270",
    text="#F0F2F5",
    text_muted="#A3AAB3",
    text_faint="#8A929C",
    accent="#FF8A3D",
    accent_hover="#FFA05E",
    accent_soft="#3D2513",
    accent_text="#1A0F06",
    success="#3ED598",
    success_soft="#123026",
    danger="#FF5C6C",
    danger_hover="#FF7684",
    warning="#FFC24B",
    warning_soft="#33280F",
    switch_knob="#F5F7FA",
    overlay="#000000",
)

SIZE_DISPLAY = 30
SIZE_TITLE = 17
SIZE_HEADING = 13
SIZE_BODY = 12
SIZE_SMALL = 11
SIZE_TINY = 10

_PREFERRED_DISPLAY = ("Segoe UI Black", "Segoe UI Semibold", "Segoe UI")
_PREFERRED_SANS = ("Segoe UI", "Tahoma")
_PREFERRED_MONO = ("Consolas", "Cascadia Mono", "Courier New")


class Theme:
    def __init__(self) -> None:
        self.palette = PALETTE
        self._display: str | None = None
        self._sans: str | None = None
        self._mono: str | None = None

    @property
    def is_dark(self) -> bool:
        return True

    def color(self, attribute: str) -> str:
        return getattr(self.palette, attribute)

    # ---------------------------------------------------------- typography
    def _families(self) -> set[str]:
        try:
            return {name.lower() for name in tkfont.families()}
        except Exception:  # pragma: no cover - no root yet
            return set()

    def _pick(self, preferred: tuple[str, ...], fallback: str) -> str:
        available = self._families()
        return next((name for name in preferred if name.lower() in available), fallback)

    @property
    def display_family(self) -> str:
        if self._display is None:
            self._display = self._pick(_PREFERRED_DISPLAY, "Segoe UI")
        return self._display

    @property
    def sans_family(self) -> str:
        if self._sans is None:
            self._sans = self._pick(_PREFERRED_SANS, "Segoe UI")
        return self._sans

    @property
    def mono_family(self) -> str:
        if self._mono is None:
            self._mono = self._pick(_PREFERRED_MONO, "Consolas")
        return self._mono

    def font(
        self,
        size: int = SIZE_BODY,
        weight: str = "normal",
        mono: bool = False,
        display: bool = False,
        family: str | None = None,
    ) -> ctk.CTkFont:
        if family is None:
            family = self.mono_family if mono else (self.display_family if display else self.sans_family)
        return ctk.CTkFont(family=family, size=size, weight=weight)
