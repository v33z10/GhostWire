"""Design tokens for the compact GhostWire panel.

The window is meant to sit above a game, so the palette leans on two
distinguishable accents (aqua for Freeze, violet for Teleport) instead of a
single monotone highlight, and typography mixes a technical display face with a
neutral UI face.
"""

from __future__ import annotations

import tkinter.font as tkfont
from dataclasses import dataclass

import customtkinter as ctk

__all__ = ["Palette", "Theme", "DARK", "LIGHT"]


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str
    surface: str
    surface_alt: str
    surface_high: str
    border: str
    text: str
    text_muted: str
    text_faint: str
    accent: str
    accent_hover: str
    accent_soft: str
    accent2: str
    accent2_hover: str
    accent2_soft: str
    success: str
    success_soft: str
    danger: str
    danger_hover: str
    danger_soft: str
    warning: str
    warning_soft: str
    switch_knob: str
    overlay: str


DARK = Palette(
    name="dark",
    bg="#080B11",
    surface="#101621",
    surface_alt="#161E2B",
    surface_high="#1C2636",
    border="#222D3D",
    text="#EAF0F9",
    text_muted="#94A1B4",
    text_faint="#5E6B7D",
    accent="#5EEAD4",
    accent_hover="#88F4E2",
    accent_soft="#0D2B29",
    accent2="#A78BFA",
    accent2_hover="#BEA8FF",
    accent2_soft="#211A38",
    success="#34D399",
    success_soft="#0C2A23",
    danger="#FB7185",
    danger_hover="#FF8C9D",
    danger_soft="#31161D",
    warning="#FBBF24",
    warning_soft="#2C2310",
    switch_knob="#F2F6FB",
    overlay="#05080D",
)

LIGHT = Palette(
    name="light",
    bg="#F1F4F9",
    surface="#FFFFFF",
    surface_alt="#EDF1F8",
    surface_high="#E5EBF4",
    border="#D8E0EA",
    text="#0E1520",
    text_muted="#586577",
    text_faint="#93A0B1",
    accent="#0FAF9B",
    accent_hover="#0CC7B0",
    accent_soft="#DEF8F3",
    accent2="#7C5CFA",
    accent2_hover="#6A48F0",
    accent2_soft="#EEE8FF",
    success="#0E9F6E",
    success_soft="#E0F7EE",
    danger="#E11D48",
    danger_hover="#C81A3F",
    danger_soft="#FDE7EC",
    warning="#B45309",
    warning_soft="#FDF0DA",
    switch_knob="#FFFFFF",
    overlay="#05080D",
)

#: Logical font sizes; CustomTkinter applies DPI scaling on top.
SIZE_DISPLAY = 27
SIZE_TITLE = 18
SIZE_HEADING = 14
SIZE_BODY = 12
SIZE_SMALL = 11
SIZE_TINY = 10

_PREFERRED_DISPLAY = ("Bahnschrift", "Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI")
_PREFERRED_SANS = (
    "Segoe UI Variable Text",
    "Segoe UI Variable Display",
    "Segoe UI",
    "Tahoma",
)
_PREFERRED_MONO = ("Cascadia Mono", "Cascadia Code", "Consolas", "Courier New")


class Theme:
    """Palette and font factory for one appearance mode."""

    def __init__(self, mode: str = "dark") -> None:
        self._display: str | None = None
        self._sans: str | None = None
        self._mono: str | None = None
        self.set_mode(mode)

    # ------------------------------------------------------------- palette
    def set_mode(self, mode: str) -> None:
        self.mode = "light" if str(mode).lower() == "light" else "dark"
        self.palette = LIGHT if self.mode == "light" else DARK

    @property
    def is_dark(self) -> bool:
        return self.palette is DARK

    @property
    def colors(self) -> Palette:
        return self.palette

    def pair(self, attribute: str) -> tuple[str, str]:
        """``(light, dark)`` colour tuple for CustomTkinter widgets."""
        return (getattr(LIGHT, attribute), getattr(DARK, attribute))

    # ---------------------------------------------------------- typography
    def _families(self) -> set[str]:
        try:
            return {name.lower() for name in tkfont.families()}
        except Exception:  # pragma: no cover - no root yet (unit tests)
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
