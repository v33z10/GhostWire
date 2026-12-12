"""Shared modal dialog chrome."""

from __future__ import annotations

import ctypes
import sys
from tkinter import TclError
from typing import TYPE_CHECKING

import customtkinter as ctk

from ui.icons import set_window_icon
from ui.theme import SIZE_TITLE
from ui.widgets import IconChip, Ui

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

__all__ = ["BaseDialog"]


class BaseDialog(ctk.CTkToplevel):
    # CustomTkinter's title-bar redraw withdraws and remaps the window.
    # Map the dialog only after Tk has assigned it to the main window.
    _deactivate_windows_window_header_manipulation = True

    def __init__(
        self,
        master,
        app: "GhostWireApp",
        title: str,
        width: int,
        height: int,
    ) -> None:
        super().__init__(master)
        self.withdraw()
        self.app = app
        self.ui: Ui = app.ui
        self._width = width
        self._height = height
        self._closing = False

        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        set_window_icon(self)
        self.configure(fg_color=app.ui.color("surface"))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self._on_escape)
        self.bind("<Map>", self._on_map)
        self.bind("<Unmap>", self._on_unmap)
        self.after(0, self._show)
        self.grid_columnconfigure(0, weight=1)

    # ------------------------------------------------------------------ API
    def add_heading(self, icon: str, text: str, subtitle: str | None = None) -> ctk.CTkFrame:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 4))
        header.grid_columnconfigure(1, weight=1)
        IconChip(header, self.ui, icon, size=27, icon_size=19).grid(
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
    def _show(self) -> None:
        if not self._closing:
            self._center()
            self.deiconify()

    def _on_map(self, event) -> None:
        if event.widget is self:
            self.after_idle(self._grab)

    def _on_unmap(self, event) -> None:
        if event.widget is self and self.grab_current() is self:
            self.grab_release()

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

    def _grab(self, show_if_hidden: bool = True) -> None:
        if self._closing or not self.winfo_viewable():
            return
        if sys.platform == "win32":
            hwnd = ctypes.c_void_p(int(self.frame(), 0))
            user32 = ctypes.windll.user32
            if not user32.IsWindowVisible(hwnd):
                # Windows can leave an owned popup hidden after Tk reports it mapped again.
                if show_if_hidden:
                    user32.ShowWindowAsync(hwnd, 4)  # SW_SHOWNOACTIVATE
                    self.after(30, self._grab, False)
                return
            dark = ctypes.c_int(ctk.get_appearance_mode() == "Dark")
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        self.lift()
        self.focus_set()
        try:
            self.grab_set()
        except TclError:
            pass  # The owner can be minimized again before Tk grants the grab.
