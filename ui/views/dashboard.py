"""Compact control panel: one column of clearly separated rows."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import customtkinter as ctk

from core.models import Mode
from core.network.packet_profile import PROFILE_SECONDS
from ui.theme import SIZE_BODY, SIZE_DISPLAY, SIZE_SMALL, SIZE_TINY
from ui.widgets import (
    Card,
    IconButton,
    SegmentedControl,
    TextBinder,
    Ui,
    add_tooltip,
    keyboard_button,
    mini_switch,
    separator,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

LOG = logging.getLogger(__name__)

__all__ = ["DashboardView"]

_ROW_HEIGHT = 30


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
        self.grid_columnconfigure(0, weight=1)

        self.mode_control = SegmentedControl(
            self,
            ui,
            options=[
                ("freeze", "mode.freeze", "freeze"),
                ("teleport", "mode.teleport", "teleport"),
            ],
            value=self.app.settings.mode,
            command=self.app.set_mode,
        )
        self.mode_control.grid(row=0, column=0, sticky="ew")
        add_tooltip(self.mode_control, ui, lambda: ui.t(f"mode.{self.mode_control.value}_hint"))

        self._build_status()
        self._build_action()
        self._build_settings()
        self._build_network_bar()

    # --------------------------------------------------------------- status
    def _build_status(self) -> None:
        ui = self.ui
        card = Card(self, ui, padding=(10, 7))
        card.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        body = card.content
        body.grid_columnconfigure(1, weight=1)

        self.status_dot = ctk.CTkLabel(
            body, text="", image=ui.icon("dot", 13, ui.color("text_faint")), width=15
        )
        self.status_dot.grid(row=0, column=0, sticky="w")
        self.status_label = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_DISPLAY, "bold", display=True),
            text_color=ui.color("text_muted"),
            anchor="w",
        )
        self.status_label.grid(row=0, column=1, sticky="w", padx=(8, 8))
        self.timer_label = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(16, "bold", mono=True),
            text_color=ui.color("accent"),
            anchor="e",
        )
        self.timer_label.grid(row=0, column=2, sticky="e")
        self.status_hint = ctk.CTkLabel(
            body,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.color("text_muted"),
            anchor="w",
            justify="left",
            height=16,
        )
        self.status_hint.grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 0))

    # --------------------------------------------------------------- action
    def _build_action(self) -> None:
        ui = self.ui
        self.action_button = ctk.CTkButton(
            self,
            text="",
            height=46,
            corner_radius=10,
            font=ui.theme.font(SIZE_BODY + 2, "bold", display=True),
            image=ui.icon("play", 16, ui.color("accent_text")),
            compound="left",
            command=self.app.toggle_session,
        )
        self.action_button.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        keyboard_button(self.action_button, ui.color("text"))

    # ------------------------------------------------------------- settings
    def _row_shell(self, parent, row: int, icon: str) -> tuple[ctk.CTkFrame, ctk.CTkLabel]:
        frame = ctk.CTkFrame(parent, fg_color="transparent", height=_ROW_HEIGHT)
        frame.grid(row=row, column=0, sticky="ew")
        frame.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            frame, text="", image=self.ui.icon(icon, 17, self.ui.color("text_muted")), width=20
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))
        label = ctk.CTkLabel(
            frame,
            text="",
            font=self.ui.theme.font(SIZE_BODY),
            text_color=self.ui.color("text"),
            anchor="w",
        )
        label.grid(row=0, column=1, sticky="w")
        return frame, label

    def _build_settings(self) -> None:
        ui = self.ui
        card = Card(self, ui, padding=(10, 2))
        card.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        body = card.content
        body.grid_columnconfigure(0, weight=1)

        # Keep-Alive -----------------------------------------------------
        row, label = self._row_shell(body, 0, "pulse")
        self.texts.bind(label, "keepalive.title")
        self.keepalive_size_entry = self._number_entry(row, 2, self.app.settings.keepalive_size)
        for target in (self.keepalive_size_entry, self.keepalive_size_entry._entry):
            target.bind("<Return>", self._commit_keepalive)
            target.bind("<FocusOut>", self._commit_keepalive)
        self.keepalive_unit = ctk.CTkLabel(
            row,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.color("text_faint"),
            width=30,
            anchor="w",
        )
        self.keepalive_unit.grid(row=0, column=3, sticky="w", padx=(2, 0))
        self.texts.bind(self.keepalive_unit, "keepalive.unit")
        self.profile_button = ctk.CTkButton(
            row, width=84, height=22, corner_radius=6, font=ui.theme.font(SIZE_TINY, "bold"),
            fg_color=ui.color("surface_high"), hover_color=ui.color("accent_soft"),
            text_color=ui.color("accent"), command=self.app.start_packet_profile,
        )
        self.profile_button.grid(row=0, column=4, sticky="e", padx=(0, 8))
        keyboard_button(self.profile_button, ui.color("accent"))
        add_tooltip(self.profile_button, ui, lambda: ui.t("profiler.hint"))
        self.keepalive_var = ctk.BooleanVar(value=self.app.settings.keepalive_enabled)
        self.keepalive_switch = mini_switch(
            row,
            ui,
            self.keepalive_var,
            lambda: self.app.set_keepalive_enabled(bool(self.keepalive_var.get())),
        )
        self.keepalive_switch.grid(row=0, column=5, sticky="e")
        add_tooltip(self.keepalive_switch, ui, lambda: ui.t("keepalive.description"))

        self.profile_suggestion_row = ctk.CTkFrame(row, fg_color="transparent")
        self.profile_suggestion_row.grid(row=1, column=1, columnspan=5, sticky="ew", pady=(1, 4))
        self.profile_suggestion_row.grid_columnconfigure(0, weight=1)
        self.profile_suggestion_label = ctk.CTkLabel(
            self.profile_suggestion_row, text="", height=24, anchor="w", justify="left",
            font=ui.theme.font(SIZE_TINY), text_color=ui.color("text_muted"), wraplength=250,
        )
        self.profile_suggestion_label.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        add_tooltip(self.profile_suggestion_label, ui, lambda: ui.t("profiler.suggestion_hint"))
        self.profile_apply_button = ctk.CTkButton(
            self.profile_suggestion_row, width=86, height=22, corner_radius=6,
            font=ui.theme.font(SIZE_TINY, "bold"), fg_color=ui.color("surface_high"),
            hover_color=ui.color("accent_soft"), text_color=ui.color("accent"),
            command=self.app.apply_packet_profile_suggestion,
        )
        self.profile_apply_button.grid(row=0, column=1, sticky="e")
        self.texts.bind(self.profile_apply_button, "profiler.apply")
        keyboard_button(self.profile_apply_button, ui.color("accent"))
        self.profile_suggestion_row.grid_remove()

        self._separator(body, 1)

        # Auto-shutdown --------------------------------------------------
        row, label = self._row_shell(body, 2, "timer")
        self.texts.bind(label, "auto.title")
        self.seconds_entry = self._number_entry(row, 2, self.app.settings.auto_shutdown_seconds)
        for target in (self.seconds_entry, self.seconds_entry._entry):
            target.bind("<Return>", self._commit_seconds)
            target.bind("<FocusOut>", self._commit_seconds)
        self.seconds_unit = ctk.CTkLabel(
            row,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.color("text_faint"),
            width=30,
            anchor="w",
        )
        self.seconds_unit.grid(row=0, column=3, sticky="w", padx=(2, 8))
        self.texts.bind(self.seconds_unit, "auto.unit")
        self.auto_var = ctk.BooleanVar(value=self.app.settings.auto_shutdown_enabled)
        self.auto_switch = mini_switch(
            row,
            ui,
            self.auto_var,
            lambda: self.app.set_auto_enabled(bool(self.auto_var.get())),
        )
        self.auto_switch.grid(row=0, column=4, sticky="e")

        self._separator(body, 3)

        # Hotkey ---------------------------------------------------------
        row, label = self._row_shell(body, 4, "keyboard")
        self.texts.bind(label, "hotkey.title")
        self.hotkey_value = ctk.CTkLabel(
            row,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.color("accent"),
            anchor="e",
        )
        self.hotkey_value.grid(row=0, column=2, sticky="e", padx=(4, 4))
        self.record_button = IconButton(
            row,
            ui,
            "keyboard",
            button_size=26,
            command=self.app.open_hotkey_dialog,
            tooltip=lambda: ui.t("hotkey.record"),
        )
        self.record_button.grid(row=0, column=3, sticky="e", padx=(0, 2))
        self.reset_button = IconButton(
            row,
            ui,
            "reset",
            button_size=26,
            command=self.app.reset_hotkey,
            tooltip=lambda: ui.t("hotkey.reset"),
        )
        self.reset_button.grid(row=0, column=4, sticky="e")

        self._separator(body, 5)

        # Strict mode ----------------------------------------------------
        row, label = self._row_shell(body, 6, "shield")
        self.texts.bind(label, "hotkey.strict")
        self.strict_var = ctk.BooleanVar(value=self.app.settings.strict_hotkey)
        self.strict_switch = mini_switch(
            row,
            ui,
            self.strict_var,
            lambda: self.app.set_strict_hotkey(bool(self.strict_var.get())),
        )
        self.strict_switch.grid(row=0, column=4, sticky="e")
        add_tooltip(self.strict_switch, ui, lambda: ui.t("hotkey.strict_hint"))

        self._separator(body, 7)

        # Always on top --------------------------------------------------
        row, label = self._row_shell(body, 8, "pin-top")
        self.texts.bind(label, "topmost.title")
        self.topmost_var = ctk.BooleanVar(value=self.app.settings.always_on_top)
        self.topmost_switch = mini_switch(
            row,
            ui,
            self.topmost_var,
            lambda: self.app.set_topmost(bool(self.topmost_var.get())),
        )
        self.topmost_switch.grid(row=0, column=4, sticky="e")
        add_tooltip(self.topmost_switch, ui, lambda: ui.t("topmost.hint"))

    def _number_entry(self, parent, column: int, value: int) -> ctk.CTkEntry:
        entry = ctk.CTkEntry(
            parent,
            width=56,
            height=26,
            corner_radius=6,
            fg_color=self.ui.color("surface_alt"),
            border_color=self.ui.color("border_strong"),
            border_width=1,
            text_color=self.ui.color("text"),
            font=self.ui.theme.font(SIZE_SMALL, mono=True),
            justify="center",
        )
        entry.grid(row=0, column=column, sticky="e", padx=(4, 0))
        entry.insert(0, str(value))
        return entry

    def _separator(self, parent, row: int) -> None:
        separator(parent, self.ui).grid(row=row, column=0, sticky="ew")

    # ------------------------------------------------------------ network bar
    def _build_network_bar(self) -> None:
        ui = self.ui
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        bar.grid_columnconfigure(1, weight=1)
        self.network_icon = ctk.CTkLabel(
            bar, text="", image=ui.icon("shield", 13, ui.color("text_faint")), width=15
        )
        self.network_icon.grid(row=0, column=0, sticky="w")
        self.network_text = ctk.CTkLabel(
            bar,
            text="",
            font=ui.theme.font(13, "bold"),
            text_color=ui.color("text_faint"),
            anchor="w",
            height=22,
            justify="left",
            wraplength=355,
        )
        self.network_text.grid(row=0, column=1, sticky="w", padx=(6, 6))
        self.elevate_button = ctk.CTkButton(
            bar,
            text=ui.t("network.elevate"),
            height=22,
            width=92,
            corner_radius=6,
            fg_color=ui.color("accent_soft"),
            hover_color=ui.color("surface_high"),
            text_color=ui.color("accent"),
            font=ui.theme.font(SIZE_TINY, "bold"),
            command=self.app.request_elevation,
        )
        self.elevate_button.grid(row=0, column=2, sticky="e")
        self.elevate_button.grid_remove()

    # ------------------------------------------------------------- behaviour
    def _commit_seconds(self, _event=None) -> None:
        self.app.set_auto_seconds(self.seconds_entry.get().strip())

    def _commit_keepalive(self, _event=None) -> None:
        self.app.set_keepalive_size(self.keepalive_size_entry.get().strip())

    def show_keepalive_size(self) -> None:
        size = str(self.app.settings.keepalive_size)
        if self.keepalive_size_entry.get().strip() != size:
            self.keepalive_size_entry.delete(0, "end")
            self.keepalive_size_entry.insert(0, size)

    def _refresh_profile_suggestion(self, state: str) -> None:
        profile = self.app.profile_suggestion
        if not self._changed("profile_suggestion", (profile, state)):
            return
        if profile is None:
            if self.profile_suggestion_row.winfo_manager():
                self.profile_suggestion_row.grid_remove()
                self.after_idle(self.app._fit_height)
            return
        key = "profiler.suggestion_fallback" if profile.fallback else "profiler.suggestion"
        self.profile_suggestion_label.configure(
            text=self.ui.t(key, threshold=profile.proposed_threshold,
                           count=profile.proposed_bypass_count, total=profile.packet_count)
        )
        self.profile_apply_button.configure(state=state)
        self.profile_suggestion_row.grid()
        self.after_idle(self.app._fit_height)

    # ----------------------------------------------------------------- state
    def refresh(self) -> None:
        app = self.app
        settings = app.settings
        controller = app.controller
        ui = self.ui
        active = controller.is_active
        starting = app.is_starting
        profile_seconds = app.profile_seconds_left
        profiling = profile_seconds is not None

        simulated = active and controller.network.name == "null"
        status_key = ("status.starting" if starting else "status.simulated" if simulated
                      else "status.active" if active else "status.idle")
        if self._changed("status", (status_key, controller.mode, profiling)):
            color = ui.color("success") if active else ui.color("text_muted")
            self.status_label.configure(text=ui.t(status_key), text_color=color)
            self.status_dot.configure(image=ui.icon("dot", 11, color))
            hint = (
                ui.t("status.simulation_hint" if simulated else "status.active_hint",
                     mode=ui.t(f"mode.{controller.mode.value}"))
                if active
                else ui.t("profiler.running" if profiling else "network.probing" if starting else "status.idle_hint")
            )
            self.status_hint.configure(text=hint)

        if self._changed("action", (active, starting)):
            if active or starting:
                self.action_button.configure(
                    text=ui.t("common.cancel" if starting else "action.stop"),
                    fg_color=ui.color("danger"),
                    hover_color=ui.color("danger_hover"),
                    text_color="#FFFFFF",
                    image=ui.icon("stop", 16, "#FFFFFF"),
                )
            else:
                self.action_button.configure(
                    text=ui.t("action.start"),
                    fg_color=ui.color("accent"),
                    hover_color=ui.color("accent_hover"),
                    text_color=ui.color("accent_text"),
                    image=ui.icon("play", 16, ui.color("accent_text")),
                )

        self.mode_control.set_value(settings.mode)
        mode = Mode.coerce(settings.mode)
        if self._changed("mode", mode.value):
            self.mode_control.restyle()

        remaining = controller.remaining_seconds() if active else None
        show_timer = bool(active and settings.auto_shutdown_enabled and remaining is not None)
        if show_timer:
            text = _format_clock(remaining or 0)
            if self._changed("timer", text):
                self.timer_label.configure(text=text)
        elif self._changed("timer", ""):
            self.timer_label.configure(text="")

        self.keepalive_var.set(bool(settings.keepalive_enabled))
        self.auto_var.set(bool(settings.auto_shutdown_enabled))
        self.strict_var.set(bool(settings.strict_hotkey))
        self.topmost_var.set(bool(settings.always_on_top))

        if not self._entry_focused(self.keepalive_size_entry):
            self.show_keepalive_size()
        profile_state = "normal" if (
            profile_seconds is None and not active and not starting and controller.network.name == "process"
        ) else "disabled"
        profile_text = (
            ui.t("profiler.button", seconds=PROFILE_SECONDS) if profile_seconds is None
            else ui.t("profiler.countdown", seconds=profile_seconds)
        )
        if self._changed("profiler", (profile_text, profile_state)):
            self.profile_button.configure(text=profile_text, state=profile_state)
        self._refresh_profile_suggestion(profile_state)
        if self.seconds_entry.get().strip() != str(settings.auto_shutdown_seconds):
            if not self._entry_focused(self.seconds_entry):
                self.seconds_entry.delete(0, "end")
                self.seconds_entry.insert(0, str(settings.auto_shutdown_seconds))

        combo = app.hotkey_label()
        if self._changed("hotkey", combo):
            self.hotkey_value.configure(
                text=combo,
                text_color=ui.color("accent") if settings.hotkey else ui.color("text_muted"),
            )

        state = app.network_state()
        if self._changed("network", (state["text"], state["kind"], state["elevate"])):
            color = {
                "ok": ui.color("success"),
                "warning": ui.color("warning"),
                "muted": ui.color("text_faint"),
            }.get(state["kind"], ui.color("text_faint"))
            self.network_text.configure(text=state["text"], text_color=color)
            self.network_icon.configure(image=ui.icon("shield", 13, color))
            if state["elevate"]:
                self.elevate_button.grid()
            else:
                self.elevate_button.grid_remove()

    def _entry_focused(self, entry) -> bool:
        """True while the caret is inside ``entry`` (including its inner Tk widget)."""
        widget = self.focus_get()
        while widget is not None:
            if widget is entry:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _changed(self, key: str, value: object) -> bool:
        if self._last.get(key) == value:
            return False
        self._last[key] = value
        return True

    def retranslate(self) -> None:
        self.texts.apply()
        self.mode_control.retranslate()
        self.elevate_button.configure(text=self.ui.t("network.elevate"))
        self._last.clear()
        self.refresh()
