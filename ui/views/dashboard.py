"""Compact control panel: status, mode, session button and quick tiles."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import customtkinter as ctk

from core.models import Mode
from ui.theme import SIZE_BODY, SIZE_DISPLAY, SIZE_SMALL, SIZE_TINY
from ui.widgets import (
    IconButton,
    IconChip,
    SegmentedControl,
    TextBinder,
    Tile,
    Ui,
    add_tooltip,
    mini_switch,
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
        self._timer_visible = False
        self._build()
        self.refresh()

    # ----------------------------------------------------------------- build
    def _build(self) -> None:
        ui = self.ui
        self.grid_columnconfigure(0, weight=1, uniform="tiles")
        self.grid_columnconfigure(1, weight=1, uniform="tiles")

        self.mode_control = SegmentedControl(
            self,
            ui,
            options=[
                ("freeze", "mode.freeze", "freeze", "accent"),
                ("teleport", "mode.teleport", "teleport", "accent2"),
            ],
            value=self.app.settings.mode,
            command=self.app.set_mode,
        )
        self.mode_control.grid(row=0, column=0, columnspan=2, sticky="ew")
        add_tooltip(
            self.mode_control,
            ui,
            lambda: ui.t(f"mode.{self.mode_control.value}_hint"),
        )

        # Status line ------------------------------------------------------
        status = ctk.CTkFrame(self, fg_color="transparent")
        status.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        status.grid_columnconfigure(2, weight=1)
        self.status_dot = ctk.CTkLabel(
            status, text="", image=ui.icon("dot", 11, ui.pair("text_faint")), width=13
        )
        self.status_dot.grid(row=0, column=0, sticky="w")
        self.status_label = ctk.CTkLabel(
            status,
            text="",
            font=ui.theme.font(SIZE_DISPLAY, "bold", display=True),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        self.status_label.grid(row=0, column=1, sticky="w", padx=(7, 10))
        self.status_hint = ctk.CTkLabel(
            status,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            anchor="w",
            justify="left",
            wraplength=250,
        )
        self.status_hint.grid(row=0, column=2, sticky="w")

        # Primary action ---------------------------------------------------
        self.action_button = ctk.CTkButton(
            self,
            text="",
            height=46,
            corner_radius=12,
            font=ui.theme.font(SIZE_BODY + 2, "bold", display=True),
            image=ui.icon("play", 17, ("#FFFFFF", "#07110D")),
            compound="left",
            command=self.app.toggle_session,
        )
        self.action_button.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))

        self.timer_row = ctk.CTkFrame(self, fg_color="transparent")
        self.timer_row.grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.timer_icon = ctk.CTkLabel(
            self.timer_row, text="", image=ui.icon("timer", 13, ui.pair("text_muted")), width=15
        )
        self.timer_icon.pack(side="left", padx=(2, 6))
        self.timer_label = ctk.CTkLabel(
            self.timer_row,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.pair("text_muted"),
        )
        self.timer_label.pack(side="left")
        self.timer_row.grid_remove()

        # Tiles ------------------------------------------------------------
        self.keepalive_tile = self._build_keepalive_tile()
        self.auto_tile = self._build_auto_tile()

        self.hotkey_tile = self._build_hotkey_tile()

        self.topmost_tile = Tile(
            self, ui, "pin-top", "topmost.title", accent="accent", height=78
        )
        self.topmost_tile.grid(row=6, column=0, sticky="nsew", padx=(0, 4), pady=(8, 0))
        self.topmost_var = ctk.BooleanVar(value=self.app.settings.always_on_top)
        self.topmost_switch = mini_switch(
            self.topmost_tile.slot,
            ui,
            self.topmost_var,
            lambda: self.app.set_topmost(bool(self.topmost_var.get())),
        )
        self.topmost_switch.pack()
        add_tooltip(self.topmost_switch, ui, lambda: ui.t("topmost.hint"))

        self.sounds_tile = Tile(self, ui, "sound-on", "sounds.tile", accent="accent2", height=78)
        self.sounds_tile.grid(row=6, column=1, sticky="nsew", padx=(4, 0), pady=(8, 0))
        self.sound_on_button = IconButton(
            self.sounds_tile.slot,
            ui,
            "sound-on",
            button_size=26,
            tint=ui.pair("accent"),
            command=lambda: self.app.set_sound_enabled("activation", not self.app.settings.sound_activation_enabled),
            tooltip=lambda: ui.t("sounds.enable_activation"),
        )
        self.sound_on_button.pack(side="left", padx=(0, 2))
        self.sound_off_button = IconButton(
            self.sounds_tile.slot,
            ui,
            "sound-off",
            button_size=26,
            command=lambda: self.app.set_sound_enabled("deactivation", not self.app.settings.sound_deactivation_enabled),
            tooltip=lambda: ui.t("sounds.enable_deactivation"),
        )
        self.sound_off_button.pack(side="left")

        # Network strip ----------------------------------------------------
        bar = ctk.CTkFrame(self, fg_color="transparent", height=22)
        bar.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(9, 0))
        bar.grid_columnconfigure(1, weight=1)
        self.network_icon = ctk.CTkLabel(
            bar, text="", image=ui.icon("network", 13, ui.pair("text_faint")), width=15
        )
        self.network_icon.grid(row=0, column=0, sticky="w")
        self.network_text = ctk.CTkLabel(
            bar,
            text="",
            font=ui.theme.font(SIZE_TINY, mono=True),
            text_color=ui.pair("text_faint"),
            anchor="w",
        )
        self.network_text.grid(row=0, column=1, sticky="w", padx=(6, 6))
        self.elevate_button = ctk.CTkButton(
            bar,
            text=ui.t("network.elevate"),
            height=22,
            width=86,
            corner_radius=7,
            fg_color=ui.pair("warning_soft"),
            hover_color=ui.pair("surface_high"),
            text_color=ui.pair("warning"),
            font=ui.theme.font(SIZE_TINY, "bold"),
            command=self.app.request_elevation,
        )
        self.elevate_button.grid(row=0, column=2, sticky="e")
        self.elevate_button.grid_remove()

    def _build_keepalive_tile(self) -> Tile:
        ui = self.ui
        tile = Tile(self, ui, "pulse", "keepalive.title", accent="accent", height=78)
        tile.grid(row=4, column=0, sticky="nsew", padx=(0, 4), pady=(10, 0))

        self.keepalive_var = ctk.BooleanVar(value=self.app.settings.keepalive_enabled)
        switch = mini_switch(
            tile.slot,
            ui,
            self.keepalive_var,
            lambda: self.app.set_keepalive_enabled(bool(self.keepalive_var.get())),
        )
        switch.pack(anchor="e")
        add_tooltip(switch, ui, lambda: ui.t("keepalive.description"))

        self.bytes_button = IconButton(
            tile.slot,
            ui,
            "code",
            button_size=24,
            command=self.app.open_keepalive_dialog,
            tooltip=lambda: ui.t("keepalive.configure"),
        )
        self.bytes_button.pack(anchor="e", pady=(3, 0))

        self.keepalive_sub = ctk.CTkLabel(
            tile,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_faint"),
            anchor="w",
        )
        self.keepalive_sub.grid(row=1, column=1, sticky="w")
        return tile

    def _build_auto_tile(self) -> Tile:
        ui = self.ui
        tile = Tile(self, ui, "timer", "auto.title", accent="accent2", height=78)
        tile.grid(row=4, column=1, sticky="nsew", padx=(4, 0), pady=(10, 0))

        self.auto_var = ctk.BooleanVar(value=self.app.settings.auto_shutdown_enabled)
        switch = mini_switch(
            tile.slot,
            ui,
            self.auto_var,
            lambda: self.app.set_auto_enabled(bool(self.auto_var.get())),
        )
        switch.pack(anchor="e")

        self.seconds_entry = ctk.CTkEntry(
            tile.slot,
            width=54,
            height=23,
            corner_radius=7,
            fg_color=ui.pair("surface_alt"),
            border_color=ui.pair("border"),
            border_width=1,
            text_color=ui.pair("text"),
            font=ui.theme.font(SIZE_TINY, mono=True),
            justify="center",
        )
        self.seconds_entry.pack(anchor="e", pady=(3, 0))
        self.seconds_entry.insert(0, str(self.app.settings.auto_shutdown_seconds))
        self.seconds_entry.bind("<Return>", self._commit_seconds)
        self.seconds_entry.bind("<FocusOut>", self._commit_seconds)
        add_tooltip(self.seconds_entry, ui, lambda: ui.t("auto.seconds"))
        return tile

    def _build_hotkey_tile(self) -> ctk.CTkFrame:
        ui = self.ui
        frame = ctk.CTkFrame(
            self,
            fg_color=ui.pair("surface"),
            corner_radius=14,
            border_width=1,
            border_color=ui.pair("border"),
            height=78,
        )
        frame.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        frame.grid_propagate(False)
        frame.grid_columnconfigure(1, weight=1)

        chip = IconChip(frame, ui, "keyboard", "accent2")
        chip.grid(row=0, column=0, rowspan=2, padx=11, pady=11, sticky="w")

        self.hotkey_title = ctk.CTkLabel(
            frame,
            text=ui.t("hotkey.title"),
            font=ui.theme.font(SIZE_BODY, "bold"),
            text_color=ui.pair("text"),
            anchor="w",
        )
        self.hotkey_title.grid(row=0, column=1, sticky="w")
        self.hotkey_combo = ctk.CTkLabel(
            frame,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.pair("accent2"),
            anchor="e",
        )
        self.hotkey_combo.grid(row=0, column=2, sticky="e", padx=(4, 2))
        self.record_button = IconButton(
            frame,
            ui,
            "keyboard",
            button_size=26,
            command=self.app.open_hotkey_dialog,
            tooltip=lambda: ui.t("hotkey.record"),
        )
        self.record_button.grid(row=0, column=3, sticky="e", padx=(2, 0))
        self.reset_button = IconButton(
            frame,
            ui,
            "reset",
            button_size=26,
            command=self.app.reset_hotkey,
            tooltip=lambda: ui.t("hotkey.reset"),
        )
        self.reset_button.grid(row=0, column=4, sticky="e", padx=(1, 9))

        self.strict_label = ctk.CTkLabel(
            frame,
            text=ui.t("hotkey.strict"),
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        self.strict_label.grid(row=1, column=1, sticky="w")
        self.strict_var = ctk.BooleanVar(value=self.app.settings.strict_hotkey)
        self.strict_switch = mini_switch(
            frame,
            ui,
            self.strict_var,
            lambda: self.app.set_strict_hotkey(bool(self.strict_var.get())),
        )
        self.strict_switch.grid(row=1, column=2, columnspan=3, sticky="e", padx=(0, 11))
        add_tooltip(self.strict_switch, ui, lambda: ui.t("hotkey.strict_hint"))
        return frame

    # ------------------------------------------------------------- behaviour
    def _commit_seconds(self, _event=None) -> None:
        self.app.set_auto_seconds(self.seconds_entry.get().strip())

    # ----------------------------------------------------------------- state
    def refresh(self) -> None:
        app = self.app
        settings = app.settings
        controller = app.controller
        ui = self.ui
        active = controller.is_active

        status_key = "status.active" if active else "status.idle"
        if self._changed("status", status_key):
            color = ui.pair("success") if active else ui.pair("text_muted")
            self.status_label.configure(text=ui.t(status_key), text_color=color)
            self.status_dot.configure(image=ui.icon("dot", 11, color))
            hint = (
                ui.t("status.active_hint", mode=ui.t(f"mode.{controller.mode.value}"))
                if active
                else ui.t("status.idle_hint")
            )
            self.status_hint.configure(text=hint)

        if self._changed("action", active):
            if active:
                self.action_button.configure(
                    text=ui.t("action.stop"),
                    fg_color=ui.pair("danger"),
                    hover_color=ui.pair("danger_hover"),
                    text_color=("#FFFFFF", "#1A0B10"),
                    image=ui.icon("stop", 17, ("#FFFFFF", "#1A0B10")),
                )
            else:
                self.action_button.configure(
                    text=ui.t("action.start"),
                    fg_color=ui.pair("accent"),
                    hover_color=ui.pair("accent_hover"),
                    text_color=("#FFFFFF", "#07110D"),
                    image=ui.icon("play", 17, ("#FFFFFF", "#07110D")),
                )

        self.mode_control.set_value(settings.mode)
        mode = Mode.coerce(settings.mode)
        if self._changed("mode", mode.value):
            self.mode_control.restyle()

        remaining = controller.remaining_seconds() if active else None
        show_timer = bool(active and settings.auto_shutdown_enabled and remaining is not None)
        if show_timer:
            if not self._timer_visible:
                self.timer_row.grid()
                self._timer_visible = True
            text = ui.t("timer.remaining", time=_format_clock(remaining or 0))
            if self._changed("timer", text):
                self.timer_label.configure(text=text)
        else:
            if self._timer_visible:
                self.timer_row.grid_remove()
                self._timer_visible = False

        combo_text = app.hotkey_label()
        if self._changed("combo", combo_text):
            self.hotkey_combo.configure(
                text=combo_text,
                text_color=ui.pair("accent2") if settings.hotkey else ui.pair("text_faint"),
            )

        self.keepalive_var.set(bool(settings.keepalive_enabled))
        self.auto_var.set(bool(settings.auto_shutdown_enabled))
        self.topmost_var.set(bool(settings.always_on_top))
        self.strict_var.set(bool(settings.strict_hotkey))

        entry_state = "normal" if settings.auto_shutdown_enabled else "disabled"
        if self.seconds_entry.cget("state") != entry_state:
            self.seconds_entry.configure(state=entry_state)

        count = len(settings.keepalive_bytes)
        keepalive_sub = (
            ui.t("keepalive.count", count=count)
            if settings.keepalive_enabled
            else ui.t("common.disabled")
        )
        if self._changed("keepalive_sub", keepalive_sub):
            self.keepalive_sub.configure(text=keepalive_sub)

        if self.seconds_entry.get().strip() != str(settings.auto_shutdown_seconds):
            if self.focus_get() is not self.seconds_entry:
                self.seconds_entry.delete(0, "end")
                self.seconds_entry.insert(0, str(settings.auto_shutdown_seconds))

        self._paint_sound_button(self.sound_on_button, "sound-on", settings.sound_activation_enabled)
        self._paint_sound_button(self.sound_off_button, "sound-off", settings.sound_deactivation_enabled)

        state = app.network_state()
        if self._changed("network_state", (state["text"], state["kind"], state["elevate"])):
            color = {
                "ok": ui.pair("success"),
                "warning": ui.pair("warning"),
                "muted": ui.pair("text_faint"),
            }.get(state["kind"], ui.pair("text_faint"))
            self.network_text.configure(text=state["text"], text_color=color)
            self.network_icon.configure(image=ui.icon("network", 13, color))
            if state["elevate"]:
                self.elevate_button.grid()
            else:
                self.elevate_button.grid_remove()

    def _paint_sound_button(self, button: IconButton, icon: str, enabled: bool) -> None:
        tint = self.ui.pair("accent") if enabled else self.ui.pair("text_faint")
        key = (icon, enabled)
        if self._changed(f"sound:{icon}", key):
            button.set_icon(icon, tint)

    def _changed(self, key: str, value: object) -> bool:
        if self._last.get(key) == value:
            return False
        self._last[key] = value
        return True

    def retranslate(self) -> None:
        self.texts.apply()
        self.mode_control.retranslate()
        self.keepalive_tile.retranslate()
        self.auto_tile.retranslate()
        self.topmost_tile.retranslate()
        self.sounds_tile.retranslate()
        self.hotkey_title.configure(text=self.ui.t("hotkey.title"))
        self.strict_label.configure(text=self.ui.t("hotkey.strict"))
        self.elevate_button.configure(text=self.ui.t("network.elevate"))
        self._last.clear()
        self.refresh()
