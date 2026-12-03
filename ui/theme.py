"""Design tokens: palette, typography and spacing.

CustomTkinter resolves ``(light, dark)`` tuples automatically, but GhostWire
switches whole palettes at once. Widgets therefore read explicit colours from
:class:`Theme`, which keeps light and dark variants intentionally designed
rather than auto-inverted.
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
    border: str
    text: str
    text_muted: str
    text_faint: str
    accent: str
    accent_hover: str
    accent_soft: str
    success: str
    danger: str
    danger_hover: str
    warning: str
    switch_knob: str
    overlay: str


DARK = Palette(
    name="dark",
    bg="#0C0F13",
    surface="#141A22",
    surface_alt="#1B232E",
    border="#232D3A",
    text="#E8EEF5",
    text_muted="#8C99A8",
    text_faint="#5C6977",
    accent="#5FE3C0",
    accent_hover="#7CF0D2",
    accent_soft="#12312B",
    success="#3DDC97",
    danger="#FF6B6B",
    danger_hover="#FF8080",
    warning="#F0C15D",
    switch_knob="#F2F6FA",
    overlay="#0A0D11",
)

LIGHT = Palette(
    name="light",
    bg="#F1F4F7",
    surface="#FFFFFF",
    surface_alt="#F5F8FA",
    border="#DDE4EA",
    text="#10161D",
    text_muted="#5E6B78",
    text_faint="#93A0AC",
    accent="#0EA98C",
    accent_hover="#0BC2A0",
    accent_soft="#E2F6F1",
    success="#12A66F",
    danger="#D64545",
    danger_hover="#C13A3A",
    warning="#A8720F",
    switch_knob="#FFFFFF",
    overlay="#0A0D11",
)

#: Logical font sizes (CustomTkinter applies DPI scaling on top).
SIZE_DISPLAY = 34
SIZE_TITLE = 20
SIZE_HEADING = 15
SIZE_BODY = 13
SIZE_SMALL = 12
SIZE_TINY = 11

_PREFERRED_SANS = (
    "Segoe UI Variable Display",
    "Segoe UI Variable Text",
    "Segoe UI",
    "Inter",
    "Helvetica Neue",
)
_PREFERRED_MONO = ("Cascadia Mono", "Cascadia Code", "Consolas", "JetBrains Mono", "Courier New")


class Theme:
    """Palette + font factory for one appearance mode."""

    def __init__(self, mode: str = "dark") -> None:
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

    @property
    def sans_family(self) -> str:
        if self._sans is None:
            available = self._families()
            self._sans = next(
                (name for name in _PREFERRED_SANS if name.lower() in available),
                "Segoe UI",
            )
        return self._sans

    @property
    def mono_family(self) -> str:
        if self._mono is None:
            available = self._families()
            self._mono = next(
                (name for name in _PREFERRED_MONO if name.lower() in available),
                "Consolas",
            )
        return self._mono

    def font(
        self,
        size: int = SIZE_BODY,
        weight: str = "normal",
        mono: bool = False,
        family: str | None = None,
    ) -> ctk.CTkFont:
        return ctk.CTkFont(
            family=family or (self.mono_family if mono else self.sans_family),
            size=size,
            weight=weight,
        )
