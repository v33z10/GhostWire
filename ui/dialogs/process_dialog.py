"""Process picker: choose the game by its live UDP activity."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Callable

import customtkinter as ctk

from core.network.base import NetworkError
from core.network.udp_table import udp_process_summary
from ui.dialogs.base import BaseDialog
from ui.theme import SIZE_BODY, SIZE_SMALL
from ui.widgets import keyboard_button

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
        super().__init__(master, app, app.ui.t("process.title"), 410, 445)
        self._on_picked = on_picked
        self._candidates = []
        self._message = ""

        self.add_heading("network", app.ui.t("process.title"), app.ui.t("process.hint"))
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew", padx=18, pady=(8, 0))
        toolbar.grid_columnconfigure(0, weight=1)
        self._search = ctk.CTkEntry(toolbar, placeholder_text=self.ui.t("process.search"))
        self._search.grid(row=0, column=0, sticky="ew", padx=(0, 7))
        self._search.bind("<KeyRelease>", lambda _event: self._populate())
        self._refresh = ctk.CTkButton(toolbar, text=self.ui.t("process.refresh"), width=85, command=self._load,
                                     fg_color=self.ui.color("surface_high"), hover_color=self.ui.color("accent_soft"),
                                     text_color=self.ui.color("accent"))
        keyboard_button(self._refresh, self.ui.color("accent"))
        self._refresh.grid(row=0, column=1)

        self._list = ctk.CTkScrollableFrame(
            self,
            fg_color=app.ui.color("surface_alt"),
            corner_radius=8,
            scrollbar_button_color=app.ui.color("border_strong"),
            scrollbar_button_hover_color=app.ui.color("text_faint"),
        )
        self._list.grid(row=2, column=0, sticky="nsew", padx=18, pady=(10, 0))
        self.grid_rowconfigure(2, weight=1)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, sticky="ew", padx=18, pady=(10, 14))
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

        self._load()

    def _load(self) -> None:
        self._refresh.configure(state="disabled")
        self._candidates = []
        self._message = self.ui.t("network.probing")
        self._populate()

        def worker() -> None:
            try:
                results = udp_process_summary()
            except (NetworkError, OSError, ValueError) as exc:
                self.app.post(lambda error=str(exc): self._results([], error))
            else:
                self.app.post(lambda: self._results(results, ""))

        threading.Thread(target=worker, name="ghostwire-process-picker", daemon=True).start()

    def _results(self, items: list[dict], error: str) -> None:
        if self._closing or not self.winfo_exists():
            return
        self._candidates = items
        self._message = error or self.ui.t("process.none")
        self._refresh.configure(state="normal")
        self._populate()

    def _populate(self) -> None:
        for child in self._list.winfo_children():
            child.destroy()
        query = self._search.get().casefold().strip()
        candidates = [
            item for item in self._candidates
            if query in item["name"].casefold() or any(query == str(pid) for pid in item["pids"])
        ]
        if not candidates:
            ctk.CTkLabel(
                self._list,
                text=self.ui.t("process.no_results") if self._candidates else self._message,
                font=self.ui.theme.font(SIZE_SMALL),
                text_color=self.ui.color("text_muted"),
                anchor="w",
            ).pack(fill="x", padx=10, pady=12)
            return

        for item in candidates:
            pids = sorted(item["pids"])
            pid_list = ", ".join(map(str, pids[:4]))
            if len(pids) > 4:
                pid_list += f" +{len(pids) - 4}"
            button = ctk.CTkButton(
                self._list,
                text="",
                height=39,
                corner_radius=6,
                fg_color="transparent",
                hover_color=self.ui.color("surface_high"),
                anchor="w",
                font=self.ui.theme.font(SIZE_BODY),
                text_color=self.ui.color("text"),
                command=lambda name=item["name"]: self._pick(name),
            )
            details = self.ui.t("process.details", pids=pid_list, ports=item["sockets"])
            name = item["name"]
            if len(name) > 41:
                name = name[:38] + "…"
            button.configure(text=f"{name}\n{details}")
            keyboard_button(button, self.ui.color("accent"))
            button.pack(fill="x", padx=4, pady=1)

    def _pick(self, name: str) -> None:
        self._on_picked(name)
        self.close()
