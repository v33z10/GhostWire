"""Shared modal dialog chrome."""

from __future__ import annotations

from typing import TYPE_CHECKING

import customtkinter as ctk

from ui.theme import SIZE_TITLE
from ui.widgets import Ui

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

__all__ = ["BaseDialog"]


class BaseDialog(ctk.CTkToplevel):
    """Modal window: themed, centred over the main window, closes on Escape."""

    def __init__(
        self,
        master,
        app: "GhostWireApp",
        title: str,
        width: int,
        height: int,
    ) -> None:
        super().__init__(master)
        self.app = app
        self.ui: Ui = app.ui
        self._width = width
        self._height = height

        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        self.configure(fg_color=app.ui.pair("surface"))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())
        try:
            self.after(10, self._center)
            self.after(90, self._grab)
        except Exception:  # pragma: no cover - window teardown race
            pass

        self.grid_columnconfigure(0, weight=1)

    # ------------------------------------------------------------------ API
    def add_heading(self, icon: str, text: str, subtitle: str | None = None) -> ctk.CTkFrame:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 6))
        header.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            header,
            text="",
            image=self.ui.icon(icon, 20, self.ui.pair("accent")),
            width=26,
        ).grid(row=0, column=0, sticky="w", padx=(0, 10))
        title = ctk.CTkLabel(
            header,
            text=text,
            font=self.ui.theme.font(SIZE_TITLE, "bold"),
            text_color=self.ui.pair("text"),
            anchor="w",
        )
        title.grid(row=0, column=1, sticky="w")
        if subtitle:
            ctk.CTkLabel(
                header,
                text=subtitle,
                font=self.ui.theme.font(12),
                text_color=self.ui.pair("text_muted"),
                anchor="w",
                justify="left",
                wraplength=self._width - 80,
            ).grid(row=1, column=1, sticky="w", pady=(4, 0))
        return header

    def close(self) -> None:
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

    # -------------------------------------------------------------- internals
    def _center(self) -> None:
        try:
            self.update_idletasks()
            master = self.master
            master.update_idletasks()
            x = master.winfo_rootx() + max(0, (master.winfo_width() - self._width) // 2)
            y = master.winfo_rooty() + max(0, (master.winfo_height() - self._height) // 2)
            self.geometry(f"{self._width}x{self._height}+{x}+{y}")
        except Exception:  # pragma: no cover
            self.geometry(f"{self._width}x{self._height}")

    def _grab(self) -> None:
        try:
            # The main window may itself be topmost; the modal must stay above it.
            self.attributes("-topmost", True)
            self.lift()
            self.focus_force()
            self.grab_set()
        except Exception:  # pragma: no cover
            pass
