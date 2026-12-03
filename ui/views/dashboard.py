"""Main control screen: status, mode, session button and quick settings."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import customtkinter as ctk

from core.models import Mode
from ui.theme import SIZE_BODY, SIZE_DISPLAY, SIZE_SMALL, SIZE_TINY
from ui.widgets import (
    Card,
    IconButton,
    SegmentedControl,
    SwitchRow,
    TextBinder,
    Ui,
    add_tooltip,
    section_title,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

LOG = logging.getLogger(__name__)

__all__ = ["DashboardView"]


def _format_clock(seconds: float) -> str:
    total = max(0, int(seconds + 0.999))
    return f"{total // 60:02d}:{total % 60:02d}"


class DashboardView(ctk.CTkFrame):
    def __init__(self, master, app: "GhostWireApp") -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.ui: Ui = app.ui
        self.texts = TextBinder(self.ui)
        self._last: dict[str, object] = {}

        self.grid_columnconfigure(0, weight=3, uniform="dashboard")
        self.grid_columnconfigure(1, weight=2, uniform="dashboard")
        self.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")

        self._build_hero(left)
        self._build_session_card(left)
        self._build_quick(right)
        self.refresh()

    # ------------------------------------------------------------------ hero
    def _build_hero(self, parent) -> None:
        ui = self.ui
        card = Card(parent, ui)
        card.pack(fill="both", expand=True)
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=0)
        body.grid_rowconfigure(2, weight=1)

        # Status block.
        status_frame = ctk.CTkFrame(body, fg_color="transparent")
        status_frame.grid(row=0, column=0, sticky="w")
        top = ctk.CTkFrame(status_frame, fg_color="transparent")
        top.pack(anchor="w")
        self.status_icon = ctk.CTkLabel(top, text="", image=ui.icon("dot", 16, ui.pair("text_faint")), width=20)
        self.status_icon.pack(side="left", padx=(0, 8))
        self.status_label = ctk.CTkLabel(
            top,
            text="",
            font=ui.theme.font(SIZE_DISPLAY, "bold"),
            text_color=ui.pair("text_muted"),
        )
        self.status_label.pack(side="left")
        self.status_hint = ctk.CTkLabel(
            status_frame,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        self.status_hint.pack(anchor="w", pady=(2, 0))

        # Mode block.
        mode_frame = ctk.CTkFrame(body, fg_color="transparent")
        mode_frame.grid(row=0, column=1, sticky="ne", padx=(20, 0))
        self.mode_caption = ctk.CTkLabel(
            mode_frame,
            text="",
            font=ui.theme.font(SIZE_TINY, "bold"),
            text_color=ui.pair("text_faint"),
            anchor="e",
        )
        self.mode_caption.pack(anchor="e", pady=(2, 6))
        self.mode_control = SegmentedControl(
            mode_frame,
            ui,
            options=[
                ("freeze", "mode.freeze", "freeze"),
                ("teleport", "mode.teleport", "teleport"),
            ],
            value=self.app.settings.mode,
            command=self.app.set_mode,
        )
        self.mode_control.pack(anchor="e")
        self.mode_hint = ctk.CTkLabel(
            mode_frame,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            anchor="e",
            justify="right",
            wraplength=250,
        )
        self.mode_hint.pack(anchor="e", pady=(8, 0))

        divider = ctk.CTkFrame(body, height=1, fg_color=ui.pair("border"))
        divider.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(22, 20))

        # Primary action.
        action = ctk.CTkFrame(body, fg_color="transparent")
        action.grid(row=2, column=0, columnspan=2, sticky="ew")
        action.grid_columnconfigure(0, weight=1)

        self.action_button = ctk.CTkButton(
            action,
            text="",
            height=54,
            corner_radius=14,
            font=ui.theme.font(SIZE_BODY + 2, "bold"),
            image=ui.icon("play", 18, ("#FFFFFF", "#07110D")),
            compound="left",
            command=self.app.toggle_session,
        )
        self.action_button.grid(row=0, column=0, sticky="ew", padx=(0, 14))
        self._timer_visible = False

        self.timer_chip = ctk.CTkFrame(
            action,
            fg_color=ui.pair("surface_alt"),
            corner_radius=12,
            border_width=1,
            border_color=ui.pair("border"),
            height=54,
            width=186,
        )
        self.timer_chip.grid(row=0, column=1, sticky="e")
        self.timer_chip.grid_propagate(False)
        chip_inner = ctk.CTkFrame(self.timer_chip, fg_color="transparent")
        chip_inner.place(relx=0.5, rely=0.5, anchor="center")
        self.timer_icon = ctk.CTkLabel(
            chip_inner, text="", image=ui.icon("timer", 16, ui.pair("text_muted")), width=18
        )
        self.timer_icon.pack(side="left", padx=(0, 8))
        self.timer_label = ctk.CTkLabel(
            chip_inner,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.pair("text_muted"),
        )
        self.timer_label.pack(side="left")

        self.hotkey_hint = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_faint"),
            anchor="w",
        )
        self.hotkey_hint.grid(row=3, column=0, columnspan=2, sticky="w", pady=(12, 0))

        self.texts.bind(self.mode_caption, "mode.label")
        self.texts.bind(self.hotkey_hint, "action.hotkey_hint", combo=self._hotkey_text)

    # ----------------------------------------------------------- session card
    def _build_session_card(self, parent) -> None:
        ui = self.ui
        card = Card(parent, ui)
        card.pack(fill="x", pady=(16, 0))
        body = card.content
        body.grid_columnconfigure(1, weight=1)

        heading, self.session_title, _ = section_title(body, ui, "network", "settings.network")
        heading.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 12))

        self.network_value = self._info_row(body, 1, "network", "settings.network_module")
        self.hotkey_value = self._info_row(body, 2, "keyboard", "hotkey.title")
        self.keepalive_value = self._info_row(body, 3, "pulse", "keepalive.title")

        self.texts.bind(self.session_title, "settings.network")

    def _info_row(self, parent, row: int, icon: str, label_key: str) -> ctk.CTkLabel:
        ui = self.ui
        ctk.CTkLabel(parent, text="", image=ui.icon(icon, 15, ui.pair("text_faint")), width=20).grid(
            row=row, column=0, sticky="w", pady=5
        )
        label = ctk.CTkLabel(
            parent,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        label.grid(row=row, column=1, sticky="w", padx=(8, 12), pady=5)
        self.texts.bind(label, label_key)
        value = ctk.CTkLabel(
            parent,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.pair("text"),
            anchor="e",
        )
        value.grid(row=row, column=2, sticky="e", pady=5)
        return value

    # ------------------------------------------------------------ quick panel
    def _build_quick(self, parent) -> None:
        ui = self.ui
        card = Card(parent, ui)
        card.pack(fill="both", expand=True)
        body = card.content
        body.grid_columnconfigure(0, weight=1)
        self._divider_rows: list[int] = []

        heading, title, _ = section_title(body, ui, "sliders", "quick.title")
        heading.grid(row=0, column=0, sticky="ew")
        self.texts.bind(title, "quick.title")

        row = 1

        # Keep-Alive -----------------------------------------------------
        self.keepalive_row = SwitchRow(
            body,
            ui,
            "keepalive.title",
            self.app.settings.keepalive_enabled,
            command=self.app.set_keepalive_enabled,
            icon="pulse",
        )
        self.keepalive_row.grid(row=row, column=0, sticky="ew", pady=(18, 0))
        row += 1

        keepalive_actions = ctk.CTkFrame(body, fg_color="transparent")
        keepalive_actions.grid(row=row, column=0, sticky="ew", pady=(6, 0))
        keepalive_actions.grid_columnconfigure(2, weight=1)
        self.bytes_button = ctk.CTkButton(
            keepalive_actions,
            text="",
            image=ui.icon("code", 15, ui.pair("text_muted")),
            compound="left",
            height=30,
            corner_radius=9,
            fg_color=ui.pair("surface_alt"),
            hover_color=ui.pair("border"),
            text_color=ui.pair("text_muted"),
            font=ui.theme.font(SIZE_SMALL),
            command=self.app.open_keepalive_dialog,
        )
        self.bytes_button.grid(row=0, column=0, sticky="w")
        self.texts.bind(self.bytes_button, "keepalive.configure")
        self.info_button = IconButton(
            keepalive_actions,
            ui,
            "info",
            button_size=30,
            tooltip=lambda: ui.t("keepalive.description"),
        )
        self.info_button.grid(row=0, column=1, sticky="w", padx=(6, 0))
        self.bytes_count = ctk.CTkLabel(
            keepalive_actions,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_faint"),
            anchor="e",
        )
        self.bytes_count.grid(row=0, column=2, sticky="e")
        row += 1

        self._divider(body, row)
        row += 1

        # Auto-shutdown --------------------------------------------------
        self.auto_row = SwitchRow(
            body,
            ui,
            "auto.title",
            self.app.settings.auto_shutdown_enabled,
            command=self.app.set_auto_enabled,
            icon="timer",
        )
        self.auto_row.grid(row=row, column=0, sticky="ew")
        row += 1

        auto_edit = ctk.CTkFrame(body, fg_color="transparent")
        auto_edit.grid(row=row, column=0, sticky="ew", pady=(6, 0))
        auto_edit.grid_columnconfigure(1, weight=1)
        self.seconds_entry = ctk.CTkEntry(
            auto_edit,
            width=78,
            height=32,
            corner_radius=9,
            fg_color=ui.pair("surface_alt"),
            border_color=ui.pair("border"),
            border_width=1,
            text_color=ui.pair("text"),
            font=ui.theme.font(SIZE_SMALL, mono=True),
            justify="center",
        )
        self.seconds_entry.grid(row=0, column=0, sticky="w")
        self.seconds_entry.insert(0, str(self.app.settings.auto_shutdown_seconds))
        self.seconds_entry.bind("<Return>", self._commit_seconds)
        self.seconds_entry.bind("<FocusOut>", self._commit_seconds)
        self.seconds_caption = ctk.CTkLabel(
            auto_edit,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_faint"),
            anchor="w",
        )
        self.seconds_caption.grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.texts.bind(self.seconds_caption, "auto.seconds")
        row += 1

        self._divider(body, row)
        row += 1

        # Hotkey ---------------------------------------------------------
        hotkey_head = ctk.CTkFrame(body, fg_color="transparent")
        hotkey_head.grid(row=row, column=0, sticky="ew")
        hotkey_head.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            hotkey_head, text="", image=ui.icon("keyboard", 18, ui.pair("text_muted")), width=22
        ).grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.hotkey_label = ctk.CTkLabel(
            hotkey_head,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.pair("text"),
            anchor="w",
        )
        self.hotkey_label.grid(row=0, column=1, sticky="w")
        self.texts.bind(self.hotkey_label, "hotkey.title")

        self.hotkey_combo = ctk.CTkLabel(
            hotkey_head,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.pair("accent"),
            anchor="e",
        )
        self.hotkey_combo.grid(row=0, column=2, sticky="e", padx=(8, 4))
        self.record_button = IconButton(
            hotkey_head,
            ui,
            "keyboard",
            command=self.app.open_hotkey_dialog,
            tooltip=lambda: ui.t("hotkey.record"),
            button_size=30,
            tint=ui.pair("text_muted"),
        )
        self.record_button.grid(row=0, column=3, sticky="e")
        self.reset_button = IconButton(
            hotkey_head,
            ui,
            "reset",
            command=self.app.reset_hotkey,
            tooltip=lambda: ui.t("hotkey.reset"),
            button_size=30,
        )
        self.reset_button.grid(row=0, column=4, sticky="e", padx=(2, 0))
        row += 1

        self.hotkey_enabled_row = SwitchRow(
            body,
            ui,
            "hotkey.enabled",
            self.app.settings.hotkey_enabled,
            command=self.app.set_hotkey_enabled,
        )
        self.hotkey_enabled_row.grid(row=row, column=0, sticky="ew", pady=(6, 0))
        row += 1

        self.strict_row = SwitchRow(
            body,
            ui,
            "hotkey.strict",
            self.app.settings.strict_hotkey,
            command=self.app.set_strict_hotkey,
            hint_key="hotkey.strict_hint",
        )
        self.strict_row.grid(row=row, column=0, sticky="ew", pady=(2, 0))
        row += 1

        self._divider(body, row)
        row += 1

        # Always on top --------------------------------------------------
        self.topmost_row = SwitchRow(
            body,
            ui,
            "topmost.title",
            self.app.settings.always_on_top,
            command=self.app.set_topmost,
            icon="pin-top",
        )
        self.topmost_row.grid(row=row, column=0, sticky="ew")
        row += 1

        self._divider(body, row)
        row += 1

        # Sounds ---------------------------------------------------------
        self.sound_activation_row = SwitchRow(
            body,
            ui,
            "sounds.enable_activation",
            self.app.settings.sound_activation_enabled,
            command=lambda value: self.app.set_sound_enabled("activation", value),
            icon="sound-on",
        )
        self.sound_activation_row.grid(row=row, column=0, sticky="ew")
        row += 1
        self.sound_deactivation_row = SwitchRow(
            body,
            ui,
            "sounds.enable_deactivation",
            self.app.settings.sound_deactivation_enabled,
            command=lambda value: self.app.set_sound_enabled("deactivation", value),
            icon="sound-off",
        )
        self.sound_deactivation_row.grid(row=row, column=0, sticky="ew", pady=(2, 0))

        # Extra vertical space (larger windows) is spread between the sections
        # instead of pooling at the bottom of the card.
        for index in range(1, row + 1):
            if index not in self._divider_rows:
                body.grid_rowconfigure(index, weight=1)

        for switch_row in (self.keepalive_row, self.auto_row):
            add_tooltip(
                switch_row.switch,
                self.ui,
                lambda key=switch_row.text_key: self.ui.t(key),
            )

    def _divider(self, parent, row: int) -> None:
        self._divider_rows.append(row)
        ctk.CTkFrame(parent, height=1, fg_color=self.ui.pair("border")).grid(
            row=row, column=0, sticky="ew", pady=14
        )

    # ------------------------------------------------------------- behaviour
    def _hotkey_text(self) -> str:
        parsed = self.app.hotkey_tokens()
        if not parsed:
            return self.ui.t("hotkey.none")
        return self.ui.i18n.format_combo(parsed)

    def _commit_seconds(self, _event=None) -> None:
        raw = self.seconds_entry.get().strip()
        self.app.set_auto_seconds(raw)

    # ----------------------------------------------------------------- state
    def refresh(self) -> None:
        """Synchronise the whole view with the controller/settings."""
        app = self.app
        settings = app.settings
        controller = app.controller
        ui = self.ui
        active = controller.is_active

        # Status ---------------------------------------------------------
        status_key = "status.active" if active else "status.idle"
        if self._changed("status", status_key):
            color = ui.pair("success") if active else ui.pair("text_muted")
            self.status_label.configure(text=ui.t(status_key), text_color=color)
            self.status_icon.configure(image=ui.icon("dot", 16, color))
            hint = (
                ui.t("status.active_hint", mode=ui.t(f"mode.{controller.mode.value}"))
                if active
                else ui.t("status.idle_hint")
            )
            self.status_hint.configure(text=hint)

        # Action button --------------------------------------------------
        if self._changed("action", active):
            if active:
                self.action_button.configure(
                    text=ui.t("action.stop"),
                    fg_color=ui.pair("danger"),
                    hover_color=ui.pair("danger_hover"),
                    text_color=("#FFFFFF", "#1A0B0B"),
                    image=ui.icon("stop", 18, ("#FFFFFF", "#1A0B0B")),
                )
            else:
                self.action_button.configure(
                    text=ui.t("action.start"),
                    fg_color=ui.pair("accent"),
                    hover_color=ui.pair("accent_hover"),
                    text_color=("#FFFFFF", "#07110D"),
                    image=ui.icon("play", 18, ("#FFFFFF", "#07110D")),
                )

        # Mode -----------------------------------------------------------
        self.mode_control.set_value(settings.mode)
        mode = Mode.coerce(settings.mode)
        if self._changed("mode", mode.value):
            self.mode_hint.configure(text=ui.t(f"mode.{mode.value}_hint"))
            self.mode_control.restyle()

        # Timer ----------------------------------------------------------
        remaining = controller.remaining_seconds() if active else None
        show_timer = bool(active and settings.auto_shutdown_enabled and remaining is not None)
        if show_timer:
            if not self._timer_visible:
                self.timer_chip.grid()
                self._timer_visible = True
            text = ui.t("timer.remaining", time=_format_clock(remaining or 0))
            if self._changed("timer", text):
                self.timer_label.configure(text=text)
        else:
            if self._timer_visible:
                self.timer_chip.grid_remove()
                self._timer_visible = False

        # Hotkey ---------------------------------------------------------
        combo_text = self._hotkey_text()
        if self._changed("combo", combo_text):
            self.hotkey_combo.configure(
                text=combo_text,
                text_color=ui.pair("text_faint") if not settings.hotkey else ui.pair("accent"),
            )
            self.hotkey_hint.configure(
                text=ui.t("action.hotkey_hint", combo=combo_text) if settings.hotkey_enabled else ""
            )

        # Toggles --------------------------------------------------------
        self.keepalive_row.set(settings.keepalive_enabled)
        self.auto_row.set(settings.auto_shutdown_enabled)
        self.hotkey_enabled_row.set(settings.hotkey_enabled)
        self.strict_row.set(settings.strict_hotkey)
        self.topmost_row.set(settings.always_on_top)
        self.sound_activation_row.set(settings.sound_activation_enabled)
        self.sound_deactivation_row.set(settings.sound_deactivation_enabled)

        if self.seconds_entry.get().strip() != str(settings.auto_shutdown_seconds):
            if self.focus_get() is not self.seconds_entry:
                self.seconds_entry.delete(0, "end")
                self.seconds_entry.insert(0, str(settings.auto_shutdown_seconds))

        # Info rows ------------------------------------------------------
        network = controller.network
        network_text = network.describe()
        if self._changed("network", network_text):
            self.network_value.configure(text=network_text)
        if self._changed("hotkey_value", combo_text):
            self.hotkey_value.configure(text=combo_text if settings.hotkey else ui.t("hotkey.none"))
        count = len(settings.keepalive_bytes)
        keepalive_text = (
            ui.t("keepalive.count", count=count)
            if settings.keepalive_enabled
            else ui.t("common.disabled")
        )
        if self._changed("keepalive_value", keepalive_text):
            self.keepalive_value.configure(text=keepalive_text)
        bytes_text = ui.t("keepalive.count", count=count) if count else ui.t("keepalive.empty")
        if self._changed("bytes_count", bytes_text):
            self.bytes_count.configure(text=bytes_text)
        self.bytes_button.configure(
            text_color=ui.pair("text") if settings.keepalive_enabled else ui.pair("text_muted")
        )

    def _changed(self, key: str, value: object) -> bool:
        if self._last.get(key) == value:
            return False
        self._last[key] = value
        return True

    def retranslate(self) -> None:
        self.texts.apply()
        self.mode_control.retranslate()
        for row in (
            self.keepalive_row,
            self.auto_row,
            self.hotkey_enabled_row,
            self.strict_row,
            self.topmost_row,
            self.sound_activation_row,
            self.sound_deactivation_row,
        ):
            row.retranslate()
        self._last.clear()
        self.refresh()
