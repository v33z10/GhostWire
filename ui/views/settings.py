"""Settings screen: appearance, traffic backend, sounds, hotkeys, keep-alive."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import customtkinter as ctk
from tkinter import filedialog

from ui.theme import SIZE_BODY, SIZE_SMALL, SIZE_TINY
from ui.widgets import (
    Card,
    IconChip,
    IconButton,
    SwitchRow,
    TextBinder,
    Ui,
    add_tooltip,
    mini_switch,
    section_title,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

LOG = logging.getLogger(__name__)

__all__ = ["SettingsView"]


def shorten_path(raw: str, limit: int = 48) -> str:
    if not raw:
        return ""
    if len(raw) <= limit:
        return raw
    half = max(6, limit // 2 - 2)
    return f"{raw[:half]}…{raw[-half:]}"


class SettingsView(ctk.CTkScrollableFrame):
    def __init__(self, master, app: "GhostWireApp") -> None:
        self.app = app
        self.ui: Ui = app.ui
        super().__init__(
            master,
            fg_color="transparent",
            corner_radius=0,
            scrollbar_button_color=app.ui.pair("border"),
            scrollbar_button_hover_color=app.ui.pair("text_faint"),
        )
        self.texts = TextBinder(self.ui)
        self._sound_rows: dict[str, dict] = {}
        self._build()

    # ----------------------------------------------------------------- build
    def _card(self, top_pad: int = 0) -> Card:
        card = Card(self, self.ui, padding=(14, 12))
        card.pack(fill="x", pady=(top_pad, 9), padx=(0, 4))
        return card

    def _build(self) -> None:
        self._build_appearance()
        self._build_traffic()
        self._build_keepalive()
        self._build_hotkeys()
        self._build_sounds()
        self._build_about()
        self.refresh()

    # ------------------------------------------------------------ appearance
    def _build_appearance(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)

        heading, title, _ = section_title(body, ui, "contrast", "settings.appearance")
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.texts.bind(title, "settings.appearance")

        row = 1
        language_label = ctk.CTkLabel(
            body, text="", font=ui.theme.font(SIZE_BODY), text_color=ui.pair("text"), anchor="w"
        )
        language_label.grid(row=row, column=0, sticky="w")
        self.texts.bind(language_label, "settings.language")
        self.language_control = self._segmented(
            body, ["EN", "RU"], self._on_language, width=120
        )
        self.language_control.grid(row=row, column=1, sticky="e")
        row += 1

        theme_label = ctk.CTkLabel(
            body, text="", font=ui.theme.font(SIZE_BODY), text_color=ui.pair("text"), anchor="w"
        )
        theme_label.grid(row=row, column=0, sticky="w", pady=(8, 0))
        self.texts.bind(theme_label, "settings.theme")
        self.theme_control = self._segmented(body, [], self._on_theme, width=180)
        self.theme_control.grid(row=row, column=1, sticky="e", pady=(8, 0))

    def _segmented(self, master, values: list[str], command, width: int) -> ctk.CTkSegmentedButton:
        ui = self.ui
        return ctk.CTkSegmentedButton(
            master,
            values=values,
            width=width,
            height=28,
            corner_radius=8,
            font=ui.theme.font(SIZE_SMALL, "bold"),
            fg_color=ui.pair("surface_alt"),
            selected_color=ui.pair("accent"),
            selected_hover_color=ui.pair("accent_hover"),
            unselected_color=ui.pair("surface_alt"),
            unselected_hover_color=ui.pair("surface_high"),
            text_color=ui.pair("text"),
            command=command,
        )

    # --------------------------------------------------------------- traffic
    def _build_traffic(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)

        heading, title, _ = section_title(body, ui, "network", "settings.traffic")
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.texts.bind(title, "settings.traffic")

        backend_label = ctk.CTkLabel(
            body, text="", font=ui.theme.font(SIZE_BODY), text_color=ui.pair("text"), anchor="w"
        )
        backend_label.grid(row=1, column=0, sticky="w")
        self.texts.bind(backend_label, "settings.backend")
        self.module_control = self._segmented(body, [], self._on_module, width=210)
        self.module_control.grid(row=1, column=1, sticky="e")

        process_label = ctk.CTkLabel(
            body, text="", font=ui.theme.font(SIZE_SMALL), text_color=ui.pair("text_muted"), anchor="w"
        )
        process_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(12, 4))
        self.texts.bind(process_label, "settings.process")

        self.process_entry = ctk.CTkEntry(
            body,
            height=30,
            corner_radius=8,
            fg_color=ui.pair("surface_alt"),
            border_color=ui.pair("border"),
            border_width=1,
            text_color=ui.pair("text"),
            font=ui.theme.font(SIZE_SMALL, mono=True),
            placeholder_text=ui.t("settings.process_hint"),
        )
        self.process_entry.grid(row=3, column=0, columnspan=2, sticky="ew")
        self.process_entry.insert(0, self.app.settings.network_process)
        self.process_entry.bind("<Return>", self._commit_process)
        self.process_entry.bind("<FocusOut>", self._commit_process)

        admin_row = ctk.CTkFrame(body, fg_color="transparent")
        admin_row.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        admin_row.grid_columnconfigure(1, weight=1)
        self.admin_chip = IconChip(admin_row, ui, "shield", "accent", size=24, icon_size=13)
        self.admin_chip.grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.admin_status = ctk.CTkLabel(
            admin_row,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        self.admin_status.grid(row=0, column=1, sticky="w")
        self.elevate_button = ctk.CTkButton(
            admin_row,
            text="",
            height=26,
            width=170,
            corner_radius=8,
            fg_color=ui.pair("warning_soft"),
            hover_color=ui.pair("surface_high"),
            text_color=ui.pair("warning"),
            font=ui.theme.font(SIZE_TINY, "bold"),
            command=self.app.request_elevation,
        )
        self.elevate_button.grid(row=0, column=2, sticky="e")
        self.texts.bind(self.elevate_button, "settings.elevate")

        self.traffic_note = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_faint"),
            justify="left",
            anchor="w",
            wraplength=380,
        )
        self.traffic_note.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.texts.bind(self.traffic_note, "settings.traffic_note")

    # ------------------------------------------------------------ keep-alive
    def _build_keepalive(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)

        heading, title, _ = section_title(body, ui, "pulse", "keepalive.title")
        heading.grid(row=0, column=0, sticky="ew")
        self.texts.bind(title, "keepalive.title")

        self.keepalive_switch = SwitchRow(
            body,
            ui,
            "keepalive.enabled",
            self.app.settings.keepalive_enabled,
            command=self.app.set_keepalive_enabled,
            hint_key="keepalive.enabled_hint",
        )
        self.keepalive_switch.grid(row=1, column=0, sticky="ew", pady=(8, 0))

        actions = ctk.CTkFrame(body, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        actions.grid_columnconfigure(1, weight=1)
        configure = ctk.CTkButton(
            actions,
            text=ui.t("keepalive.configure"),
            image=ui.icon("code", 14, ui.pair("text_muted")),
            compound="left",
            height=28,
            width=160,
            corner_radius=8,
            fg_color=ui.pair("surface_alt"),
            hover_color=ui.pair("border"),
            text_color=ui.pair("text"),
            font=ui.theme.font(SIZE_SMALL),
            command=self.app.open_keepalive_dialog,
        )
        configure.grid(row=0, column=0, sticky="w")
        self.keepalive_count = ctk.CTkLabel(
            actions,
            text="",
            font=ui.theme.font(SIZE_TINY, mono=True),
            text_color=ui.pair("text_faint"),
            anchor="e",
        )
        self.keepalive_count.grid(row=0, column=1, sticky="e")

    # --------------------------------------------------------------- hotkeys
    def _build_hotkeys(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)

        heading, title, _ = section_title(body, ui, "keyboard", "hotkey.title")
        heading.grid(row=0, column=0, sticky="ew")
        self.texts.bind(title, "hotkey.title")

        self.hotkey_switch = SwitchRow(
            body,
            ui,
            "hotkey.enabled",
            self.app.settings.hotkey_enabled,
            command=self.app.set_hotkey_enabled,
        )
        self.hotkey_switch.grid(row=1, column=0, sticky="ew", pady=(8, 6))

        combo_row = ctk.CTkFrame(body, fg_color="transparent")
        combo_row.grid(row=2, column=0, sticky="ew")
        combo_row.grid_columnconfigure(0, weight=1)
        self.hotkey_value = ctk.CTkLabel(
            combo_row,
            text="",
            font=ui.theme.font(SIZE_BODY, mono=True),
            text_color=ui.pair("accent2"),
            anchor="w",
        )
        self.hotkey_value.grid(row=0, column=0, sticky="w")
        record = ctk.CTkButton(
            combo_row,
            text="",
            image=ui.icon("keyboard", 14, ui.pair("text")),
            compound="left",
            height=28,
            width=136,
            corner_radius=8,
            fg_color=ui.pair("surface_alt"),
            hover_color=ui.pair("border"),
            text_color=ui.pair("text"),
            font=ui.theme.font(SIZE_SMALL),
            command=self.app.open_hotkey_dialog,
        )
        record.grid(row=0, column=1, sticky="e")
        self.texts.bind(record, "hotkey.record")
        reset = ctk.CTkButton(
            combo_row,
            text="",
            image=ui.icon("reset", 14, ui.pair("text")),
            height=28,
            width=34,
            corner_radius=8,
            fg_color="transparent",
            hover_color=ui.pair("surface_alt"),
            text_color=ui.pair("text_muted"),
            font=ui.theme.font(SIZE_SMALL),
            command=self.app.reset_hotkey,
        )
        reset.grid(row=0, column=2, sticky="e", padx=(4, 0))
        add_tooltip(reset, ui, lambda: ui.t("hotkey.reset"))

        self.strict_switch = SwitchRow(
            body,
            ui,
            "hotkey.strict",
            self.app.settings.strict_hotkey,
            command=self.app.set_strict_hotkey,
            hint_key="hotkey.strict_hint",
        )
        self.strict_switch.grid(row=3, column=0, sticky="ew", pady=(8, 0))

    # ---------------------------------------------------------------- sounds
    def _build_sounds(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)

        heading, title, _ = section_title(body, ui, "sound-on", "sounds.title")
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.texts.bind(title, "sounds.title")

        self._sound_rows["activation"] = self._sound_row(
            body, 1, "activation", "sounds.activation", "sound-on"
        )
        self._sound_rows["deactivation"] = self._sound_row(
            body, 2, "deactivation", "sounds.deactivation", "sound-off"
        )

    def _sound_row(self, parent, row: int, kind: str, title_key: str, icon: str) -> dict:
        ui = self.ui
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", pady=(3, 0))
        frame.grid_columnconfigure(1, weight=1)

        icon_label = ctk.CTkLabel(
            frame, text="", image=ui.icon(icon, 15, ui.pair("text_muted")), width=20
        )
        icon_label.grid(row=0, column=0, sticky="w", padx=(0, 8))

        title = ctk.CTkLabel(
            frame, text="", font=ui.theme.font(SIZE_BODY), text_color=ui.pair("text"), anchor="w"
        )
        title.grid(row=0, column=1, sticky="w")
        self.texts.bind(title, title_key)

        var = ctk.BooleanVar(value=True)
        switch = mini_switch(
            frame,
            ui,
            var,
            lambda: self.app.set_sound_enabled(kind, bool(var.get())),
        )
        switch.grid(row=0, column=2, sticky="e", padx=(6, 6))

        choose = IconButton(
            frame,
            ui,
            "folder",
            button_size=26,
            command=lambda: self._choose_sound(kind),
            tooltip=lambda: ui.t("sounds.choose"),
        )
        choose.grid(row=0, column=3, sticky="e")
        preview = IconButton(
            frame,
            ui,
            "preview",
            button_size=26,
            command=lambda: self.app.preview_sound(kind),
            tooltip=lambda: ui.t("sounds.preview"),
        )
        preview.grid(row=0, column=4, sticky="e", padx=(1, 0))
        reset = IconButton(
            frame,
            ui,
            "reset",
            button_size=26,
            command=lambda: self.app.reset_sound(kind),
            tooltip=lambda: ui.t("sounds.reset"),
        )
        reset.grid(row=0, column=5, sticky="e", padx=(1, 0))

        path_label = ctk.CTkLabel(
            frame,
            text="",
            font=ui.theme.font(SIZE_TINY, mono=True),
            text_color=ui.pair("text_faint"),
            anchor="w",
        )
        path_label.grid(row=1, column=1, columnspan=5, sticky="w", pady=(2, 0))

        return {"switch": switch, "var": var, "path": path_label, "title": title}

    def _choose_sound(self, kind: str) -> None:
        path = filedialog.askopenfilename(
            parent=self.app,
            title=self.ui.t("sounds.choose"),
            filetypes=[
                (self.ui.t("sounds.filetypes"), "*.wav *.mp3 *.ogg *.flac *.m4a"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.app.set_sound_path(kind, path)

    # ----------------------------------------------------------------- about
    def _build_about(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        heading, title, _ = section_title(body, ui, "info", "settings.about")
        heading.grid(row=0, column=0, sticky="ew")
        self.texts.bind(title, "settings.about")
        self._version_label = ctk.CTkLabel(
            body,
            text=ui.t("app.version_label", version=self.app.VERSION),
            font=ui.theme.font(SIZE_TINY, mono=True),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        self._version_label.grid(row=1, column=0, sticky="w", pady=(6, 2))
        about = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_faint"),
            justify="left",
            anchor="w",
            wraplength=380,
        )
        about.grid(row=2, column=0, sticky="ew")
        self.texts.bind(about, "settings.about_body")

    # ------------------------------------------------------------- behaviour
    def _on_language(self, value: str) -> None:
        self.app.set_language(value.lower())

    def _on_theme(self, value: str) -> None:
        self.app.set_theme("dark" if value == self.ui.t("settings.theme_dark") else "light")

    def _on_module(self, value: str) -> None:
        process = value == self.ui.t("settings.backend_process")
        self.app.set_network_module("process" if process else "null")

    def _commit_process(self, _event=None) -> None:
        self.app.set_network_process(self.process_entry.get().strip())

    # ----------------------------------------------------------------- state
    def refresh(self) -> None:
        settings = self.app.settings
        ui = self.ui

        self.language_control.set(settings.language.upper())
        themes = [ui.t("settings.theme_dark"), ui.t("settings.theme_light")]
        self.theme_control.configure(values=themes)
        self.theme_control.set(
            ui.t("settings.theme_dark") if settings.theme == "dark" else ui.t("settings.theme_light")
        )

        modules = [ui.t("settings.backend_process"), ui.t("settings.backend_simulation")]
        self.module_control.configure(values=modules)
        self.module_control.set(
            modules[0] if settings.network_module != "null" else modules[1]
        )
        if self.focus_get() is not self.process_entry:
            current = self.process_entry.get().strip()
            if current != settings.network_process:
                self.process_entry.delete(0, "end")
                self.process_entry.insert(0, settings.network_process)

        elevated = self.app.is_elevated()
        self.admin_status.configure(
            text=ui.t("settings.admin_yes") if elevated else ui.t("settings.admin_no"),
            text_color=ui.pair("success") if elevated else ui.pair("warning"),
        )
        self.admin_chip.set(accent="accent" if elevated else "warning")
        if elevated:
            self.elevate_button.grid_remove()
        else:
            self.elevate_button.grid()

        for kind, widgets in self._sound_rows.items():
            enabled, raw = settings.sound_for(kind)
            widgets["var"].set(bool(enabled))
            widgets["path"].configure(text=shorten_path(raw) if raw else "—")

        self.keepalive_switch.set(settings.keepalive_enabled)
        count = len(settings.keepalive_bytes)
        self.keepalive_count.configure(
            text=ui.t("keepalive.count", count=count) if count else ui.t("keepalive.empty")
        )
        self.hotkey_switch.set(settings.hotkey_enabled)
        self.strict_switch.set(settings.strict_hotkey)
        self.hotkey_value.configure(text=self.app.hotkey_label())
        self._version_label.configure(text=ui.t("app.version_label", version=self.app.VERSION))

    def retranslate(self) -> None:
        self.texts.apply()
        for row in (self.keepalive_switch, self.hotkey_switch, self.strict_switch):
            row.retranslate()
        self.refresh()
