"""Keep-Alive byte editor."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable

import customtkinter as ctk

from core.network.patterns import parse_pattern
from ui.dialogs.base import BaseDialog
from ui.theme import SIZE_SMALL, SIZE_TINY
from ui.widgets import IconButton

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

__all__ = ["KeepAliveDialog"]


class KeepAliveDialog(BaseDialog):
    def __init__(
        self,
        master,
        app: "GhostWireApp",
        patterns: list[str],
        on_saved: Callable[[list[str]], None],
    ) -> None:
        super().__init__(master, app, app.ui.t("keepalive.dialog_title"), 600, 560)
        self._on_saved = on_saved
        self._rows: list[dict] = []

        self.add_heading(
            "code",
            app.ui.t("keepalive.dialog_title"),
            app.ui.t("keepalive.description"),
        )

        self._list = ctk.CTkScrollableFrame(
            self,
            fg_color=app.ui.pair("surface_alt"),
            corner_radius=12,
            scrollbar_button_color=app.ui.pair("border"),
            scrollbar_button_hover_color=app.ui.pair("text_faint"),
        )
        self._list.grid(row=1, column=0, sticky="nsew", padx=24, pady=(14, 0))
        self._list.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        for pattern in patterns:
            self._add_row(pattern)
        if not patterns:
            self._add_row("")

        add_button = ctk.CTkButton(
            self,
            text=app.ui.t("keepalive.add"),
            image=app.ui.icon("plus", 15, app.ui.pair("text")),
            compound="left",
            height=34,
            width=170,
            corner_radius=9,
            fg_color=app.ui.pair("surface_alt"),
            hover_color=app.ui.pair("border"),
            text_color=app.ui.pair("text"),
            font=app.ui.theme.font(SIZE_SMALL),
            command=lambda: self._add_row(""),
        )
        add_button.grid(row=2, column=0, sticky="w", padx=24, pady=(12, 0))

        self._status = ctk.CTkLabel(
            self,
            text="",
            font=app.ui.theme.font(SIZE_TINY),
            text_color=app.ui.pair("danger"),
            anchor="w",
        )
        self._status.grid(row=3, column=0, sticky="ew", padx=26, pady=(8, 0))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=4, column=0, sticky="ew", padx=24, pady=(6, 20))
        footer.grid_columnconfigure(0, weight=1)

        cancel = ctk.CTkButton(
            footer,
            text=app.ui.t("common.cancel"),
            height=36,
            width=110,
            corner_radius=9,
            fg_color="transparent",
            hover_color=app.ui.pair("surface_alt"),
            text_color=app.ui.pair("text"),
            font=app.ui.theme.font(SIZE_SMALL),
            command=self.close,
        )
        cancel.grid(row=0, column=1, sticky="e", padx=(0, 8))

        save = ctk.CTkButton(
            footer,
            text=app.ui.t("common.save"),
            height=36,
            width=120,
            corner_radius=9,
            fg_color=app.ui.pair("accent"),
            hover_color=app.ui.pair("accent_hover"),
            text_color=("#FFFFFF", "#07110D"),
            font=app.ui.theme.font(SIZE_SMALL, "bold"),
            command=self._save,
        )
        save.grid(row=0, column=2, sticky="e")

    # ------------------------------------------------------------------ rows
    def _add_row(self, value: str) -> None:
        row_frame = ctk.CTkFrame(self._list, fg_color="transparent")
        row_frame.pack(fill="x", pady=4, padx=4)
        row_frame.grid_columnconfigure(1, weight=1)

        index_label = ctk.CTkLabel(
            row_frame,
            text=f"{len(self._rows) + 1:02d}",
            font=self.ui.theme.font(SIZE_TINY, mono=True),
            text_color=self.ui.pair("text_faint"),
            width=26,
        )
        index_label.grid(row=0, column=0, sticky="w", padx=(4, 8))

        entry = ctk.CTkEntry(
            row_frame,
            height=34,
            corner_radius=9,
            fg_color=self.ui.pair("surface"),
            border_color=self.ui.pair("border"),
            border_width=1,
            text_color=self.ui.pair("text"),
            font=self.ui.theme.font(SIZE_SMALL, mono=True),
            placeholder_text=self.ui.t("keepalive.placeholder"),
        )
        entry.grid(row=0, column=1, sticky="ew")
        if value:
            entry.insert(0, value)

        delete = IconButton(
            row_frame,
            self.ui,
            "trash",
            command=lambda frame=row_frame: self._remove_row(frame),
            tooltip=lambda: self.ui.t("keepalive.delete"),
            button_size=30,
        )
        delete.grid(row=0, column=2, sticky="e", padx=(8, 0))

        self._rows.append({"frame": row_frame, "index": index_label, "entry": entry})
        entry.bind("<Return>", lambda _event: self._add_row(""))

    def _remove_row(self, frame: ctk.CTkFrame) -> None:
        remaining = []
        for row in self._rows:
            if row["frame"] is frame:
                row["frame"].destroy()
            else:
                remaining.append(row)
        self._rows = remaining
        for position, row in enumerate(self._rows, start=1):
            row["index"].configure(text=f"{position:02d}")

    # ----------------------------------------------------------------- save
    def _save(self) -> None:
        collected: list[str] = []
        invalid = False
        for row in self._rows:
            entry = row["entry"]
            text = entry.get().strip()
            if not text:
                entry.configure(border_color=self.ui.pair("border"))
                continue
            try:
                parse_pattern(text)
            except ValueError:
                entry.configure(border_color=self.ui.pair("danger"))
                invalid = True
                continue
            entry.configure(border_color=self.ui.pair("border"))
            collected.append(text)
        if invalid:
            self._status.configure(text=self.ui.t("keepalive.invalid"))
            return
        self._on_saved(collected)
        self.close()
