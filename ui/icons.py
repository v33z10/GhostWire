"""Theme-aware icon access (dark-only).

Icons are pre-rendered PNGs in ``assets/icons/dark`` plus a white alpha mask
used for runtime tinting, which is how active states get the orange accent.
"""

from __future__ import annotations

import logging
from pathlib import Path
from tkinter import TclError

import customtkinter as ctk
from PIL import Image, ImageColor

LOG = logging.getLogger(__name__)

__all__ = ["IconManager"]

_SCALE = 3
APP_ICON = Path(__file__).resolve().parent.parent / "assets" / "app.ico"


def set_window_icon(window: ctk.CTk | ctk.CTkToplevel) -> None:
    try:
        window.iconbitmap(str(APP_ICON))
    except TclError:
        LOG.debug("could not set GhostWire window icon", exc_info=True)


class IconManager:
    def __init__(self, assets_dir: Path | None = None) -> None:
        root = Path(__file__).resolve().parent.parent
        self._dir = Path(assets_dir) if assets_dir else root / "assets" / "icons"
        self._masters: dict[tuple[str, str], Image.Image] = {}
        self._cache: dict[tuple[str, int, str | None], ctk.CTkImage] = {}
        self._warned: set[str] = set()

    def get(self, name: str, size: int = 16, color: str | None = None) -> ctk.CTkImage:
        key = (name, int(size), color)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        if color:
            image = self._tinted(name, color)
        else:
            image = self._load(name)
        ctk_image = ctk.CTkImage(light_image=image, dark_image=image, size=(size, size))
        self._cache[key] = ctk_image
        return ctk_image

    def exists(self, name: str) -> bool:
        return (self._dir / "dark" / f"{name}@{_SCALE}x.png").is_file()

    # ------------------------------------------------------------ internals
    def _load(self, name: str) -> Image.Image:
        key = ("dark", name)
        cached = self._masters.get(key)
        if cached is not None:
            return cached
        path = self._dir / "dark" / f"{name}@{_SCALE}x.png"
        if not path.is_file():
            self._warn(name, path)
            path = self._dir / "dark" / f"dot@{_SCALE}x.png"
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
            path = self._dir / "mask" / f"{name}@{_SCALE}x.png"
            if not path.is_file():
                self._warn(name, path)
                path = self._dir / "mask" / f"dot@{_SCALE}x.png"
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
