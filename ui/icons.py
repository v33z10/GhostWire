"""Theme-aware icon access.

Assets are pre-rendered PNGs (``@1x``/``@2x``/``@3x``) in two colour variants,
plus a white alpha mask used for runtime tinting (status colours, destructive
actions). ``CTkImage`` receives both variants and swaps them automatically when
the appearance mode changes, so theme switching needs no manual re-render.
"""

from __future__ import annotations

import logging
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageColor

LOG = logging.getLogger(__name__)

__all__ = ["IconManager"]

_MASTER_SCALE = 3


class IconManager:
    def __init__(self, assets_dir: Path | None = None) -> None:
        root = Path(__file__).resolve().parent.parent
        self._icons_dir = Path(assets_dir) if assets_dir else root / "assets" / "icons"
        self._masters: dict[tuple[str, str], Image.Image] = {}
        self._cache: dict[tuple[str, int, str | None], ctk.CTkImage] = {}
        self._warned: set[str] = set()

    # ------------------------------------------------------------------ API
    def get(
        self,
        name: str,
        size: int = 18,
        color: str | tuple[str, str] | None = None,
    ) -> ctk.CTkImage:
        """Return a cached ``CTkImage`` for ``name`` at logical ``size`` px.

        ``color`` tints the mask variant, which is how ACTIVE/IDLE and Stop get
        their semantic colours without shipping extra PNG sets. A
        ``(light, dark)`` tuple produces a properly themed tint.
        """
        key = (name, int(size), color if isinstance(color, tuple) else color)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        if color:
            if isinstance(color, tuple):
                light = self._tinted(name, color[0])
                dark = self._tinted(name, color[1])
            else:
                light = dark = self._tinted(name, color)
            ctk_image = ctk.CTkImage(light_image=light, dark_image=dark, size=(size, size))
        else:
            light = self._load("light", name)
            dark = self._load("dark", name)
            ctk_image = ctk.CTkImage(light_image=light, dark_image=dark, size=(size, size))

        self._cache[key] = ctk_image
        return ctk_image

    def exists(self, name: str) -> bool:
        return (self._icons_dir / "dark" / f"{name}@{_MASTER_SCALE}x.png").is_file()

    # ------------------------------------------------------------ internals
    def _load(self, theme: str, name: str) -> Image.Image:
        key = (theme, name)
        cached = self._masters.get(key)
        if cached is not None:
            return cached
        path = self._icons_dir / theme / f"{name}@{_MASTER_SCALE}x.png"
        if not path.is_file():
            self._warn(name, path)
            path = self._icons_dir / theme / f"dot@{_MASTER_SCALE}x.png"
        try:
            image = Image.open(path).convert("RGBA")
        except OSError:
            image = Image.new("RGBA", (72, 72), (0, 0, 0, 0))
        self._masters[key] = image
        return image

    def _tinted(self, name: str, color: str) -> Image.Image:
        key = ("mask", name)
        mask = self._masters.get(key)
        if mask is None:
            path = self._icons_dir / "mask" / f"{name}@{_MASTER_SCALE}x.png"
            if not path.is_file():
                self._warn(name, path)
                path = self._icons_dir / "mask" / f"dot@{_MASTER_SCALE}x.png"
            try:
                mask = Image.open(path).convert("RGBA")
            except OSError:
                mask = Image.new("RGBA", (72, 72), (0, 0, 0, 0))
            self._masters[key] = mask
        try:
            rgb = ImageColor.getrgb(color)
        except ValueError:
            rgb = (255, 255, 255)
        tinted = Image.new("RGBA", mask.size, (*rgb, 255))
        tinted.putalpha(mask.getchannel("A"))
        return tinted

    def _warn(self, name: str, path: Path) -> None:
        if name in self._warned:
            return
        self._warned.add(name)
        LOG.warning("missing icon asset %s (%s)", name, path)
