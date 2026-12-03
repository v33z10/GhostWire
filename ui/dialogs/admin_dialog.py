"""Administrator requirement dialog."""

from __future__ import annotations

from typing import TYPE_CHECKING

import customtkinter as ctk

from ui.dialogs.base import BaseDialog
from ui.theme import SIZE_SMALL

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

__all__ = ["AdminDialog"]


class AdminDialog(BaseDialog):
    """Shown when Start is pressed without administrator rights."""

    def __init__(self, master, app: "GhostWireApp") -> None:
        super().__init__(master, app, app.ui.t("admin.title"), 430, 250)
        ui = app.ui

        self.add_heading("shield", ui.t("admin.title"), ui.t("admin.body"))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=1, column=0, sticky="ew", padx=18, pady=(14, 18))
        footer.grid_columnconfigure(0, weight=1)

        ctk.CTkButton(
            footer,
            text=ui.t("admin.continue"),
            height=34,
            width=110,
            corner_radius=7,
            fg_color="transparent",
            hover_color=ui.color("surface_high"),
            text_color=ui.color("text_muted"),
            font=ui.theme.font(SIZE_SMALL),
            command=self.close,
        ).grid(row=0, column=1, sticky="e", padx=(0, 6))

        ctk.CTkButton(
            footer,
            text=ui.t("admin.elevate"),
            height=34,
            width=190,
            corner_radius=7,
            fg_color=ui.color("accent"),
            hover_color=ui.color("accent_hover"),
            text_color=ui.color("accent_text"),
            font=ui.theme.font(SIZE_SMALL, "bold"),
            command=self._elevate,
        ).grid(row=0, column=2, sticky="e")
        self.fit_to_content()

    def _elevate(self) -> None:
        self.close()
        self.app.request_elevation()
