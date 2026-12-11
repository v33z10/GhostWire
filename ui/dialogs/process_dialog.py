"""Process picker: choose the game by its live UDP activity."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable

import customtkinter as ctk

from core.network.base import NetworkError
from core.network.udp_table import udp_process_summary
from ui.dialogs.base import BaseDialog
from ui.theme import SIZE_BODY, SIZE_SMALL

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

__all__ = ["ProcessPickerDialog"]


class ProcessPickerDialog(BaseDialog):
    def __init__(
        self,
        master,
        app: "GhostWireApp",
        on_picked: Callable[[str], None],
    ) -> None:
        super().__init__(master, app, app.ui.t("process.title"), 390, 400)
        self._on_picked = on_picked

        self.add_heading("network", app.ui.t("process.title"), app.ui.t("process.hint"))

        self._list = ctk.CTkScrollableFrame(
            self,
            fg_color=app.ui.color("surface_alt"),
            corner_radius=8,
            scrollbar_button_color=app.ui.color("border_strong"),
            scrollbar_button_hover_color=app.ui.color("text_faint"),
        )
        self._list.grid(row=1, column=0, sticky="nsew", padx=18, pady=(10, 0))
        self.grid_rowconfigure(1, weight=1)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=18, pady=(10, 14))
        footer.grid_columnconfigure(0, weight=1)
        ctk.CTkButton(
            footer,
            text=app.ui.t("common.cancel"),
            height=30,
            width=100,
            corner_radius=7,
            fg_color="transparent",
            hover_color=app.ui.color("surface_high"),
            text_color=app.ui.color("text"),
            font=app.ui.theme.font(SIZE_SMALL),
            command=self.close,
        ).grid(row=0, column=1, sticky="e")

        self._populate()

    def _populate(self) -> None:
        for child in self._list.winfo_children():
            child.destroy()
        message = self.ui.t("process.none")
        try:
            candidates = udp_process_summary()
        except NetworkError as exc:
            candidates = []
            message = self.ui.t(f"error.code.{exc.code}", error=str(exc))
        if not candidates:
            ctk.CTkLabel(
                self._list,
                text=message,
                font=self.ui.theme.font(SIZE_SMALL),
                text_color=self.ui.color("text_muted"),
                anchor="w",
            ).pack(fill="x", padx=10, pady=12)
            return

        for item in candidates[:40]:
            button = ctk.CTkButton(
                self._list,
                text="",
                height=34,
                corner_radius=6,
                fg_color="transparent",
                hover_color=self.ui.color("surface_high"),
                anchor="w",
                font=self.ui.theme.font(SIZE_BODY),
                text_color=self.ui.color("text"),
                command=lambda name=item["name"]: self._pick(name),
            )
            button.configure(text=f"{item['name']}    ·    {item['sockets']}")
            button.pack(fill="x", padx=4, pady=1)

    def _pick(self, name: str) -> None:
        self._on_picked(name)
        self.close()
