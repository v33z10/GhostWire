"""Shared modal dialog chrome."""

from __future__ import annotations

from typing import TYPE_CHECKING

import customtkinter as ctk

from ui.theme import SIZE_TITLE
from ui.widgets import IconChip, Ui

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

__all__ = ["BaseDialog"]


class BaseDialog(ctk.CTkToplevel):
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
        self._closing = False

        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        self.configure(fg_color=app.ui.color("surface"))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self._on_escape)
        self.after(10, self._center)
        self.after(90, self._grab)
        self.grid_columnconfigure(0, weight=1)

    # ------------------------------------------------------------------ API
    def add_heading(self, icon: str, text: str, subtitle: str | None = None) -> ctk.CTkFrame:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 4))
        header.grid_columnconfigure(1, weight=1)
        IconChip(header, self.ui, icon, size=24, icon_size=12).grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        title = ctk.CTkLabel(
            header,
            text=text,
            font=self.ui.theme.font(SIZE_TITLE, "bold", display=True),
            text_color=self.ui.color("text"),
            anchor="w",
        )
        title.grid(row=0, column=1, sticky="w")
        if subtitle:
            ctk.CTkLabel(
                header,
                text=subtitle,
                font=self.ui.theme.font(11),
                text_color=self.ui.color("text_muted"),
                anchor="w",
                justify="left",
                wraplength=self._width - 70,
            ).grid(row=1, column=1, sticky="w", pady=(3, 0))
        return header

    def _on_escape(self, _event=None) -> None:
        self.close()

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.withdraw()
        except Exception:
            pass
        # CustomTkinter buttons schedule short click/hover animations; destroying
        # the window in the same callback makes those animations hit dead
        # widgets. Withdraw first and destroy a moment later.
        try:
            self.after(200, self._finalize_destroy)
        except Exception:  # pragma: no cover
            self._finalize_destroy()

    def _finalize_destroy(self) -> None:
        try:
            self.destroy()
        except Exception:
            pass

    def fit_to_content(self, min_height: int = 140) -> None:
        """Shrink the dialog to its actual content instead of fixed padding."""
        try:
            self.update_idletasks()
            self._height = max(min_height, self.winfo_reqheight())
            self._center()
        except Exception:  # pragma: no cover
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
            self.attributes("-topmost", True)
            self.lift()
            self.focus_force()
            self.grab_set()
        except Exception:  # pragma: no cover
            pass
