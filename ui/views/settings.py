"""Settings: language, traffic backend, hotkeys, sounds."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import customtkinter as ctk
from tkinter import filedialog

from hotkeys.model import ordered_tokens, parse_combo
from ui.theme import SIZE_BODY, SIZE_SMALL, SIZE_TINY
from ui.widgets import (
    Card,
    IconButton,
    SwitchRow,
    TextBinder,
    Ui,
    keyboard_button,
    mini_switch,
    section_title,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

LOG = logging.getLogger(__name__)

__all__ = ["SettingsView"]


def shorten_path(raw: str, limit: int = 44) -> str:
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
            scrollbar_button_color=app.ui.color("border_strong"),
            scrollbar_button_hover_color=app.ui.color("text_faint"),
        )
        self.texts = TextBinder(self.ui)
        self._sound_rows: dict[str, dict] = {}
        self._build()

    def _card(self, top_pad: int = 0) -> Card:
        card = Card(self, self.ui, padding=(12, 10))
        card.pack(fill="x", pady=(top_pad, 8), padx=(0, 4))
        return card

    def _build(self) -> None:
        self._build_language()
        self._build_traffic()
        self._build_hotkeys()
        self._build_sounds()
        self._build_tools()
        self._build_updates()
        self._build_about()
        self.refresh()

    # ------------------------------------------------------------- language
    def _build_language(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        heading, title, _ = section_title(body, ui, "globe", "settings.language")
        heading.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.texts.bind(title, "settings.language")

        label = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.color("text_muted"),
            anchor="w",
        )
        label.grid(row=1, column=0, sticky="w")
        self.texts.bind(label, "settings.language_hint")
        self.language_control = ctk.CTkSegmentedButton(
            body,
            values=["EN", "RU"],
            width=120,
            height=26,
            corner_radius=7,
            font=ui.theme.font(SIZE_SMALL, "bold"),
            fg_color=ui.color("surface_alt"),
            selected_color=ui.color("accent"),
            selected_hover_color=ui.color("accent_hover"),
            unselected_color=ui.color("surface_alt"),
            unselected_hover_color=ui.color("surface_high"),
            text_color=ui.color("text"),
            command=lambda value: self.app.set_language(value.lower()),
        )
        self.language_control.grid(row=1, column=1, sticky="e")

    # -------------------------------------------------------------- traffic
    def _build_traffic(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)

        heading, title, _ = section_title(body, ui, "network", "settings.traffic")
        heading.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.texts.bind(title, "settings.traffic")

        backend = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.color("text_muted"),
            anchor="w",
        )
        backend.grid(row=1, column=0, sticky="w")
        self.texts.bind(backend, "settings.backend")
        self.module_control = ctk.CTkSegmentedButton(
            body,
            values=[],
            width=190,
            height=26,
            corner_radius=7,
            font=ui.theme.font(SIZE_SMALL, "bold"),
            fg_color=ui.color("surface_alt"),
            selected_color=ui.color("accent"),
            selected_hover_color=ui.color("accent_hover"),
            unselected_color=ui.color("surface_alt"),
            unselected_hover_color=ui.color("surface_high"),
            text_color=ui.color("text"),
            command=self._on_module,
        )
        self.module_control.grid(row=1, column=1, sticky="e")

        process_label = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.color("text_muted"),
            anchor="w",
        )
        process_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 3))
        self.texts.bind(process_label, "settings.process")

        entry_row = ctk.CTkFrame(body, fg_color="transparent")
        entry_row.grid(row=3, column=0, columnspan=2, sticky="ew")
        entry_row.grid_columnconfigure(0, weight=1)
        self.process_entry = ctk.CTkEntry(
            entry_row,
            height=28,
            corner_radius=7,
            fg_color=ui.color("surface_alt"),
            border_color=ui.color("border_strong"),
            border_width=1,
            text_color=ui.color("text"),
            font=ui.theme.font(SIZE_BODY, mono=True),
            placeholder_text=ui.t("settings.process_hint"),
        )
        self.process_entry.grid(row=0, column=0, sticky="ew")
        self.process_entry.insert(0, self.app.settings.network_process)
        for target in (self.process_entry, self.process_entry._entry):
            target.bind("<Return>", self._commit_process)
            target.bind("<FocusOut>", self._commit_process)
        detect = ctk.CTkButton(
            entry_row,
            text=ui.t("settings.detect"),
            height=28,
            width=74,
            corner_radius=7,
            fg_color=ui.color("surface_alt"),
            hover_color=ui.color("surface_high"),
            text_color=ui.color("text"),
            font=ui.theme.font(SIZE_BODY),
            command=self.app.open_process_picker,
        )
        detect.grid(row=0, column=1, sticky="e", padx=(6, 0))

        admin_row = ctk.CTkFrame(body, fg_color="transparent")
        admin_row.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        admin_row.grid_columnconfigure(1, weight=1)
        self.admin_icon = ctk.CTkLabel(
            admin_row, text="", image=ui.icon("shield", 16, ui.color("warning")), width=20
        )
        self.admin_icon.grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.admin_status = ctk.CTkLabel(
            admin_row,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.color("warning"),
            anchor="w",
        )
        self.admin_status.grid(row=0, column=1, sticky="w")
        self.elevate_button = ctk.CTkButton(
            admin_row,
            text=ui.t("settings.elevate"),
            height=24,
            width=150,
            corner_radius=6,
            fg_color=ui.color("accent_soft"),
            hover_color=ui.color("surface_high"),
            text_color=ui.color("accent"),
            font=ui.theme.font(SIZE_SMALL, "bold"),
            command=self.app.request_elevation,
        )
        self.elevate_button.grid(row=0, column=2, sticky="e")

        note = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.color("text_faint"),
            justify="left",
            anchor="w",
            wraplength=330,
        )
        note.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.texts.bind(note, "settings.traffic_note")

    # -------------------------------------------------------------- hotkeys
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
        self.hotkey_switch.grid(row=1, column=0, sticky="ew", pady=(6, 4))

        combo_row = ctk.CTkFrame(body, fg_color="transparent")
        combo_row.grid(row=2, column=0, sticky="ew")
        combo_row.grid_columnconfigure(0, weight=1)
        self.hotkey_value = ctk.CTkLabel(
            combo_row,
            text="",
            font=ui.theme.font(SIZE_BODY, mono=True),
            text_color=ui.color("accent"),
            anchor="w",
        )
        self.hotkey_value.grid(row=0, column=0, sticky="w")
        record = IconButton(
            combo_row,
            ui,
            "keyboard",
            button_size=26,
            command=self.app.open_hotkey_dialog,
            tooltip=lambda: ui.t("hotkey.record"),
        )
        record.grid(row=0, column=1, sticky="e")
        reset = IconButton(
            combo_row,
            ui,
            "reset",
            button_size=26,
            command=self.app.reset_hotkey,
            tooltip=lambda: ui.t("hotkey.reset"),
        )
        reset.grid(row=0, column=2, sticky="e", padx=(2, 0))

        self.strict_switch = SwitchRow(
            body,
            ui,
            "hotkey.strict",
            self.app.settings.strict_hotkey,
            command=self.app.set_strict_hotkey,
            hint_key="hotkey.strict_hint",
        )
        self.strict_switch.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        stop_row = ctk.CTkFrame(body, fg_color="transparent")
        stop_row.grid(row=4, column=0, sticky="ew", pady=(7, 0))
        stop_row.grid_columnconfigure(0, weight=1)
        self.stop_hotkey_value = ctk.CTkLabel(stop_row, text="", anchor="w", font=ui.theme.font(SIZE_SMALL))
        self.stop_hotkey_value.grid(row=0, column=0, sticky="w")
        stop_record = IconButton(stop_row, ui, "stop", button_size=26, command=self.app.open_stop_hotkey_dialog,
                                 tooltip=lambda: ui.t("hotkey.record_stop"))
        stop_record.grid(row=0, column=1, sticky="e")
        stop_clear = IconButton(stop_row, ui, "reset", button_size=26, command=self.app.reset_stop_hotkey,
                                tooltip=lambda: ui.t("hotkey.reset"))
        stop_clear.grid(row=0, column=2, sticky="e", padx=(2, 0))
        self._tool_button(body, "hotkey.test", self.app.test_hotkey).grid(row=5, column=0, sticky="ew", pady=(6, 0))

    def _tool_button(self, parent, key, command) -> ctk.CTkButton:
        ui = self.ui
        button = ctk.CTkButton(parent, text=ui.t(key), command=command, width=85, height=28,
                               fg_color=ui.color("surface_alt"), text_color=ui.color("text"),
                               hover_color=ui.color("surface_high"), font=ui.theme.font(SIZE_SMALL))
        keyboard_button(button, ui.color("accent"))
        self.texts.bind(button, key)
        return button

    def _build_tools(self) -> None:
        ui = self.ui
        body = self._card().content
        for column in range(2):
            body.grid_columnconfigure(column, weight=1, uniform="tools")
        heading, title, _ = section_title(body, ui, "info", "tools.title")
        heading.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.texts.bind(title, "tools.title")
        for index, (key, command) in enumerate((
            ("tools.logs", self.app.open_log_folder), ("tools.diagnostics", self.app.open_diagnostics),
            ("tools.history", self.app.open_history), ("tools.export", self.app.export_settings),
            ("tools.import", self.app.import_settings), ("tools.reset", self.app.reset_selected_settings),
            ("lab.title", self.app.open_traffic_lab),
        )):
            self._tool_button(body, key, command).grid(row=1 + index // 2, column=index % 2, sticky="ew",
                                                       padx=(0, 3) if index % 2 == 0 else (3, 0), pady=(6, 0))

    # --------------------------------------------------------------- sounds
    def _build_sounds(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        heading, title, _ = section_title(body, ui, "sound-on", "sounds.title")
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 6))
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
        frame.grid(row=row, column=0, sticky="ew", pady=(2, 0))
        frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="", image=ui.icon(icon, 16, ui.color("text_muted")), width=20).grid(
            row=0, column=0, sticky="w", padx=(0, 6)
        )
        title = ctk.CTkLabel(
            frame, text="", font=ui.theme.font(SIZE_BODY), text_color=ui.color("text"), anchor="w"
        )
        title.grid(row=0, column=1, sticky="w")
        self.texts.bind(title, title_key)

        var = ctk.BooleanVar(value=True)
        switch = mini_switch(
            frame, ui, var, lambda: self.app.set_sound_enabled(kind, bool(var.get()))
        )
        switch.grid(row=0, column=2, sticky="e", padx=(4, 4))

        choose = IconButton(
            frame,
            ui,
            "folder",
            button_size=24,
            command=lambda: self._choose_sound(kind),
            tooltip=lambda: ui.t("sounds.choose"),
        )
        choose.grid(row=0, column=3, sticky="e")
        preview = IconButton(
            frame,
            ui,
            "preview",
            button_size=24,
            command=lambda: self.app.preview_sound(kind),
            tooltip=lambda: ui.t("sounds.preview"),
        )
        preview.grid(row=0, column=4, sticky="e", padx=(1, 0))
        reset = IconButton(
            frame,
            ui,
            "reset",
            button_size=24,
            command=lambda: self.app.reset_sound(kind),
            tooltip=lambda: ui.t("sounds.reset"),
        )
        reset.grid(row=0, column=5, sticky="e", padx=(1, 0))

        path_label = ctk.CTkLabel(
            frame,
            text="",
            font=ui.theme.font(SIZE_TINY, mono=True),
            text_color=ui.color("text_faint"),
            anchor="w",
        )
        path_label.grid(row=1, column=1, columnspan=5, sticky="w", pady=(1, 0))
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

    # --------------------------------------------------------------- updates
    def _build_updates(self) -> None:
        ui = self.ui
        card = self._card()
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        heading, title, _ = section_title(body, ui, "reset", "settings.updates")
        heading.grid(row=0, column=0, sticky="ew")
        self.texts.bind(title, "settings.updates")

        self._update_version = ctk.CTkLabel(
            body,
            text=ui.t("update.installed", version=self.app.VERSION),
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.color("text_muted"),
            anchor="w",
        )
        self._update_version.grid(row=1, column=0, sticky="w", pady=(5, 4))

        self.update_switch = SwitchRow(
            body,
            ui,
            "update.auto",
            self.app.settings.auto_update,
            command=self.app.set_auto_update,
            icon="reset",
        )
        self.update_switch.grid(row=2, column=0, sticky="ew")
        self.download_switch = SwitchRow(body, ui, "update.auto_download", self.app.settings.auto_download,
                                         command=self.app.set_auto_download)
        self.download_switch.grid(row=3, column=0, sticky="ew")

        self.update_status = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.color("text_muted"),
            anchor="w",
            justify="left",
            wraplength=330,
        )
        self.update_status.grid(row=4, column=0, sticky="ew", pady=(5, 4))

        buttons = ctk.CTkFrame(body, fg_color="transparent")
        buttons.grid(row=5, column=0, sticky="ew")
        buttons.grid_columnconfigure(1, weight=1)
        self.update_check_button = ctk.CTkButton(
            buttons,
            text=ui.t("update.check"),
            height=30,
            corner_radius=7,
            font=ui.theme.font(SIZE_SMALL, "bold"),
            fg_color=ui.color("surface_alt"),
            hover_color=ui.color("surface_high"),
            text_color=ui.color("text"),
            command=lambda: self.app.check_updates(manual=True),
        )
        self.update_check_button.grid(row=0, column=0, sticky="w")
        self.texts.bind(self.update_check_button, "update.check")
        keyboard_button(self.update_check_button, ui.color("accent"))
        self.update_action_button = ctk.CTkButton(
            buttons,
            text="",
            height=30,
            corner_radius=7,
            font=ui.theme.font(SIZE_SMALL, "bold"),
            fg_color=ui.color("accent"),
            hover_color=ui.color("accent_hover"),
            text_color=ui.color("accent_text"),
            command=self.app.update_action,
        )
        self.update_action_button.grid(row=0, column=1, sticky="e")
        keyboard_button(self.update_action_button, ui.color("text"))
        self.update_action_button.grid_remove()
        self._release_button = self._tool_button(body, "update.release", self.app.open_release)
        self._release_button.grid(row=6, column=0, sticky="ew", pady=(6, 0))
        self._release_notes = ctk.CTkTextbox(body, height=105, wrap="word", fg_color=ui.color("surface_alt"),
                                           font=ui.theme.font(SIZE_SMALL))
        self._release_notes.grid(row=7, column=0, sticky="ew", pady=(6, 0))
        self._release_notes.grid_remove()
        self._displayed_notes = ""

    def _refresh_updates(self) -> None:
        ui = self.ui
        snapshot = self.app.update_snapshot()
        self._update_version.configure(text=ui.t("update.installed", version=self.app.VERSION))
        self.update_switch.set(self.app.settings.auto_update)
        self.download_switch.set(self.app.settings.auto_download)
        self.update_status.configure(text=str(snapshot["text"]))
        state = str(snapshot["state"])
        color = {
            "latest": ui.color("success"),
            "ready": ui.color("success"),
            "available": ui.color("accent"),
            "downloading": ui.color("accent"),
            "error": ui.color("danger"),
            "download_error": ui.color("danger"),
            "install_error": ui.color("danger"),
        }.get(state, ui.color("text_muted"))
        self.update_status.configure(text_color=color)
        self.update_check_button.configure(state="disabled" if snapshot["busy"] else "normal")
        action = str(snapshot["action"])
        if action:
            label = ui.t("update.restart" if action == "restart" else "update.download")
            self.update_action_button.configure(text=label)
            self.update_action_button.grid()
        else:
            self.update_action_button.grid_remove()
        notes = snapshot["notes"]
        if notes != self._displayed_notes:
            self._displayed_notes = notes
            self._release_notes.configure(state="normal")
            self._release_notes.delete("1.0", "end")
            self._release_notes.insert("1.0", notes)
            self._release_notes.configure(state="disabled")
        if notes:
            self._release_notes.grid()
        else:
            self._release_notes.grid_remove()

    # ---------------------------------------------------------------- about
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
            text_color=ui.color("text_muted"),
            anchor="w",
        )
        self._version_label.grid(row=1, column=0, sticky="w", pady=(6, 2))
        about = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.color("text_faint"),
            justify="left",
            anchor="w",
            wraplength=330,
        )
        about.grid(row=2, column=0, sticky="ew")
        self.texts.bind(about, "settings.about_body")

    # ------------------------------------------------------------ behaviour
    def _on_module(self, value: str) -> None:
        process = value == self.ui.t("settings.backend_process")
        self.app.set_network_module("process" if process else "null")

    def _commit_process(self, _event=None) -> None:
        self.app.set_network_process(self.process_entry.get().strip())

    # ---------------------------------------------------------------- state
    def refresh(self) -> None:
        settings = self.app.settings
        ui = self.ui

        self.language_control.set(settings.language.upper())
        modules = [ui.t("settings.backend_process"), ui.t("settings.backend_simulation")]
        self.module_control.configure(values=modules)
        self.module_control.set(modules[0] if settings.network_module != "null" else modules[1])

        if not self._entry_focused(self.process_entry):
            if self.process_entry.get().strip() != settings.network_process:
                self.process_entry.delete(0, "end")
                self.process_entry.insert(0, settings.network_process)

        elevated = self.app.is_elevated()
        self.admin_status.configure(
            text=ui.t("settings.admin_yes") if elevated else ui.t("settings.admin_no"),
            text_color=ui.color("success") if elevated else ui.color("warning"),
        )
        self.admin_icon.configure(
            image=ui.icon("shield", 14, ui.color("success") if elevated else ui.color("warning"))
        )
        if elevated:
            self.elevate_button.grid_remove()
        else:
            self.elevate_button.grid()

        for kind, widgets in self._sound_rows.items():
            enabled, raw = settings.sound_for(kind)
            widgets["var"].set(bool(enabled))
            widgets["path"].configure(text=shorten_path(raw) if raw else "—")

        self.hotkey_switch.set(settings.hotkey_enabled)
        self.strict_switch.set(settings.strict_hotkey)
        self.hotkey_value.configure(text=self.app.hotkey_label())
        stop = ordered_tokens(parse_combo(settings.stop_hotkey) or ())
        self.stop_hotkey_value.configure(text=ui.t("hotkey.stop_value",
                                                  combo=ui.i18n.format_combo(stop) if stop else ui.t("hotkey.none")))
        self._version_label.configure(text=ui.t("app.version_label", version=self.app.VERSION))
        self._refresh_updates()

    def _entry_focused(self, entry) -> bool:
        widget = self.focus_get()
        while widget is not None:
            if widget is entry:
                return True
            widget = getattr(widget, "master", None)
        return False

    def retranslate(self) -> None:
        self.texts.apply()
        for row in (self.hotkey_switch, self.strict_switch, self.update_switch, self.download_switch):
            row.retranslate()
        self.refresh()
