"""Settings screen: appearance, sounds, keep-alive, hotkeys and network."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import customtkinter as ctk
from tkinter import filedialog

from ui.theme import SIZE_BODY, SIZE_SMALL, SIZE_TINY
from ui.widgets import Card, IconButton, SwitchRow, TextBinder, Ui, section_title

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

LOG = logging.getLogger(__name__)

__all__ = ["SettingsView"]


def shorten_path(raw: str, limit: int = 62) -> str:
    if not raw:
        return ""
    if len(raw) <= limit:
        return raw
    half = max(8, limit // 2 - 2)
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
        self._sound_rows: dict[str, dict[str, ctk.CTkBaseClass]] = {}
        self._build()

    # ----------------------------------------------------------------- build
    def _build(self) -> None:
        self._build_appearance()
        self._build_sounds()
        self._build_keepalive()
        self._build_hotkeys()
        self._build_network()
        self._build_about()
        self.refresh()

    def _card(self, top_pad: int = 0) -> Card:
        card = Card(self, self.ui)
        card.pack(fill="x", pady=(top_pad, 12), padx=(0, 6))
        return card

    # ------------------------------------------------------------ appearance
    def _build_appearance(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        heading, title, _ = section_title(body, ui, "contrast", "settings.appearance")
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        self.texts.bind(title, "settings.appearance")

        row = 1
        ui_row = ctk.CTkFrame(body, fg_color="transparent")
        ui_row.grid(row=row, column=0, sticky="ew")
        ui_row.grid_columnconfigure(0, weight=1)

        language_label = ctk.CTkLabel(
            ui_row,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.pair("text"),
            anchor="w",
        )
        language_label.grid(row=0, column=0, sticky="w")
        self.texts.bind(language_label, "settings.language")

        self.language_control = ctk.CTkSegmentedButton(
            ui_row,
            values=["EN", "RU"],
            font=ui.theme.font(SIZE_SMALL, "bold"),
            height=32,
            corner_radius=9,
            fg_color=ui.pair("surface_alt"),
            selected_color=ui.pair("accent"),
            selected_hover_color=ui.pair("accent_hover"),
            unselected_color=ui.pair("surface_alt"),
            unselected_hover_color=ui.pair("border"),
            text_color=ui.pair("text"),
            command=self._on_language,
        )
        self.language_control.grid(row=0, column=1, sticky="e")
        row += 1

        theme_row = ctk.CTkFrame(body, fg_color="transparent")
        theme_row.grid(row=row, column=0, sticky="ew", pady=(14, 0))
        theme_row.grid_columnconfigure(0, weight=1)
        theme_label = ctk.CTkLabel(
            theme_row,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.pair("text"),
            anchor="w",
        )
        theme_label.grid(row=0, column=0, sticky="w")
        self.texts.bind(theme_label, "settings.theme")

        self.theme_control = ctk.CTkSegmentedButton(
            theme_row,
            values=[],
            font=ui.theme.font(SIZE_SMALL, "bold"),
            height=32,
            corner_radius=9,
            fg_color=ui.pair("surface_alt"),
            selected_color=ui.pair("accent"),
            selected_hover_color=ui.pair("accent_hover"),
            unselected_color=ui.pair("surface_alt"),
            unselected_hover_color=ui.pair("border"),
            text_color=ui.pair("text"),
            command=self._on_theme,
        )
        self.theme_control.grid(row=0, column=1, sticky="e")

    # ---------------------------------------------------------------- sounds
    def _build_sounds(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        heading, title, _ = section_title(body, ui, "sound-on", "sounds.title")
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 14))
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
        frame.grid(row=row, column=0, sticky="ew", pady=(4, 0))
        frame.grid_columnconfigure(1, weight=1)

        icon_label = ctk.CTkLabel(frame, text="", image=ui.icon(icon, 18, ui.pair("text_muted")), width=24)
        icon_label.grid(row=0, column=0, sticky="w", padx=(0, 10))

        title = ctk.CTkLabel(
            frame,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.pair("text"),
            anchor="w",
        )
        title.grid(row=0, column=1, sticky="w")
        self.texts.bind(title, title_key)

        switch = ctk.CTkSwitch(
            frame,
            text="",
            width=42,
            height=22,
            switch_width=40,
            switch_height=22,
            corner_radius=11,
            fg_color=ui.pair("border"),
            progress_color=ui.pair("accent"),
            button_color=ui.pair("switch_knob"),
            button_hover_color=ui.pair("switch_knob"),
            command=lambda: self.app.set_sound_enabled(kind, bool(switch.get())),
        )
        switch.grid(row=0, column=2, sticky="e", padx=(12, 14))

        choose = IconButton(
            frame,
            ui,
            "folder",
            command=lambda: self._choose_sound(kind),
            tooltip=lambda: ui.t("sounds.choose"),
            button_size=30,
        )
        choose.grid(row=0, column=3, sticky="e")
        preview = IconButton(
            frame,
            ui,
            "preview",
            command=lambda: self.app.preview_sound(kind),
            tooltip=lambda: ui.t("sounds.preview"),
            button_size=30,
        )
        preview.grid(row=0, column=4, sticky="e", padx=(2, 0))
        reset = IconButton(
            frame,
            ui,
            "reset",
            command=lambda: self.app.reset_sound(kind),
            tooltip=lambda: ui.t("sounds.reset"),
            button_size=30,
        )
        reset.grid(row=0, column=5, sticky="e", padx=(2, 0))

        path_label = ctk.CTkLabel(
            frame,
            text="",
            font=ui.theme.font(SIZE_TINY, mono=True),
            text_color=ui.pair("text_faint"),
            anchor="w",
        )
        path_label.grid(row=1, column=1, columnspan=5, sticky="w", pady=(4, 0))

        return {"switch": switch, "path": path_label, "title": title}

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

    # ------------------------------------------------------------ keep-alive
    def _build_keepalive(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        heading, title, _ = section_title(body, ui, "pulse", "keepalive.title")
        heading.grid(row=0, column=0, sticky="ew")
        self.texts.bind(title, "keepalive.title")

        self.keepalive_description = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            justify="left",
            anchor="w",
            wraplength=640,
        )
        self.keepalive_description.grid(row=1, column=0, sticky="ew", pady=(8, 12))
        self.texts.bind(self.keepalive_description, "keepalive.description")

        self.keepalive_switch = SwitchRow(
            body,
            ui,
            "keepalive.enabled",
            self.app.settings.keepalive_enabled,
            command=self.app.set_keepalive_enabled,
            hint_key="keepalive.enabled_hint",
        )
        self.keepalive_switch.grid(row=2, column=0, sticky="ew")

        actions = ctk.CTkFrame(body, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        actions.grid_columnconfigure(1, weight=1)
        configure = ctk.CTkButton(
            actions,
            text="",
            image=ui.icon("code", 15, ui.pair("text_muted")),
            compound="left",
            height=32,
            width=170,
            corner_radius=9,
            fg_color=ui.pair("surface_alt"),
            hover_color=ui.pair("border"),
            text_color=ui.pair("text"),
            font=ui.theme.font(SIZE_SMALL),
            command=self.app.open_keepalive_dialog,
        )
        configure.grid(row=0, column=0, sticky="w")
        self.texts.bind(configure, "keepalive.configure")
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
        self.hotkey_switch.grid(row=1, column=0, sticky="ew", pady=(14, 8))

        combo_row = ctk.CTkFrame(body, fg_color="transparent")
        combo_row.grid(row=2, column=0, sticky="ew")
        combo_row.grid_columnconfigure(0, weight=1)
        self.hotkey_value = ctk.CTkLabel(
            combo_row,
            text="",
            font=ui.theme.font(SIZE_BODY, mono=True),
            text_color=ui.pair("accent"),
            anchor="w",
        )
        self.hotkey_value.grid(row=0, column=0, sticky="w")
        record = ctk.CTkButton(
            combo_row,
            text="",
            image=ui.icon("keyboard", 15, ui.pair("text")),
            compound="left",
            height=32,
            width=150,
            corner_radius=9,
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
            image=ui.icon("reset", 15, ui.pair("text")),
            compound="left",
            height=32,
            width=110,
            corner_radius=9,
            fg_color="transparent",
            hover_color=ui.pair("surface_alt"),
            text_color=ui.pair("text_muted"),
            font=ui.theme.font(SIZE_SMALL),
            command=self.app.reset_hotkey,
        )
        reset.grid(row=0, column=2, sticky="e", padx=(6, 0))
        self.texts.bind(reset, "hotkey.reset")

        self.strict_switch = SwitchRow(
            body,
            ui,
            "hotkey.strict",
            self.app.settings.strict_hotkey,
            command=self.app.set_strict_hotkey,
            hint_key="hotkey.strict_hint",
        )
        self.strict_switch.grid(row=3, column=0, sticky="ew", pady=(10, 0))

    # --------------------------------------------------------------- network
    def _build_network(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(1, weight=1)
        heading, title, _ = section_title(body, ui, "network", "settings.network")
        heading.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.texts.bind(title, "settings.network")

        module_caption = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        module_caption.grid(row=1, column=0, sticky="w", pady=(14, 0))
        self.texts.bind(module_caption, "settings.network_module")
        self.network_value = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.pair("text"),
            anchor="e",
        )
        self.network_value.grid(row=1, column=1, sticky="e", pady=(14, 0))

        status_caption = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        status_caption.grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.texts.bind(status_caption, "settings.network_status")
        self.network_status = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.pair("text"),
            anchor="e",
        )
        self.network_status.grid(row=2, column=1, sticky="e", pady=(8, 0))

        self.network_note = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_faint"),
            justify="left",
            anchor="w",
            wraplength=640,
        )
        self.network_note.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        self.texts.bind(self.network_note, "settings.network_note")

    # ----------------------------------------------------------------- about
    def _build_about(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        heading, title, _ = section_title(body, ui, "info", "settings.about")
        heading.grid(row=0, column=0, sticky="ew")
        self.texts.bind(title, "settings.about")

        version = ctk.CTkLabel(
            body,
            text=self.ui.t("app.version_label", version=self.app.VERSION),
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        version.grid(row=1, column=0, sticky="w", pady=(8, 4))
        self._version_label = version

        about = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_faint"),
            justify="left",
            anchor="w",
            wraplength=640,
        )
        about.grid(row=2, column=0, sticky="ew")
        self.texts.bind(about, "settings.about_body")

    # ------------------------------------------------------------- behaviour
    def _on_language(self, value: str) -> None:
        self.app.set_language(value.lower())

    def _on_theme(self, value: str) -> None:
        self.app.set_theme("dark" if value == self.ui.t("settings.theme_dark") else "light")

    def refresh(self) -> None:
        """Re-read settings into every control."""
        settings = self.app.settings
        ui = self.ui

        themes = [ui.t("settings.theme_dark"), ui.t("settings.theme_light")]
        self.theme_control.configure(values=themes)
        self.theme_control.set(ui.t("settings.theme_dark") if settings.theme == "dark" else ui.t("settings.theme_light"))
        self.language_control.set(settings.language.upper())

        for kind, widgets in self._sound_rows.items():
            enabled, raw = settings.sound_for(kind)
            widgets["switch"].select() if enabled else widgets["switch"].deselect()
            widgets["path"].configure(
                text=shorten_path(raw) if raw else ui.t("sounds.not_found", path="—")
            )

        self.keepalive_switch.set(settings.keepalive_enabled)
        count = len(settings.keepalive_bytes)
        self.keepalive_count.configure(
            text=ui.t("keepalive.count", count=count) if count else ui.t("keepalive.empty")
        )
        self.hotkey_switch.set(settings.hotkey_enabled)
        self.strict_switch.set(settings.strict_hotkey)
        tokens = self.app.hotkey_tokens()
        self.hotkey_value.configure(
            text=ui.i18n.format_combo(tokens) if tokens else ui.t("hotkey.none")
        )

        network = self.app.controller.network
        self.network_value.configure(text=network.describe())
        active = self.app.controller.is_active
        self.network_status.configure(
            text=ui.t("status.active" if active else "status.idle"),
            text_color=ui.pair("success") if active else ui.pair("text_muted"),
        )
        self._version_label.configure(
            text=ui.t("app.version_label", version=self.app.VERSION)
        )

    def retranslate(self) -> None:
        self.texts.apply()
        for row in (self.keepalive_switch, self.hotkey_switch, self.strict_switch):
            row.retranslate()
        self.refresh()
