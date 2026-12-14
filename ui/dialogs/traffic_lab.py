"""Run the localhost UDP lab and display its live probes."""

from __future__ import annotations

import ctypes
import logging
import sys
import time
import tkinter as tk
from collections import deque
from ctypes import wintypes

import customtkinter as ctk

from config.lab import DIRECTIONS, KEY_MODES, MAX_PROFILES, PRESETS, RANGES, LabProfile, valid_profile_name
from core.traffic_lab import PROBE_PAYLOAD_SIZES, LabStats, TrafficLab
from core.windows_shell import window_work_area
from ui.dialogs.base import BaseDialog
from ui.traffic_chart import TrafficChart
from ui.widgets import keyboard_button

LOG = logging.getLogger(__name__)
SAMPLE_INTERVAL = 0.25


class _LabHud(tk.Toplevel):
    def __init__(self, owner) -> None:
        super().__init__(owner)
        self.withdraw()
        ui = owner.ui
        self.configure(background=ui.color("surface"))
        self.overrideredirect(True)
        self.attributes("-topmost", True, "-alpha", 0.88)
        self._caption = tk.Label(self, background=ui.color("surface"), foreground=ui.color("text"),
                                 font=ui.theme.font(12, "bold", mono=True), anchor="w")
        self._caption.pack(fill="x", padx=12, pady=(7, 3))
        self._bar = ctk.CTkProgressBar(self, height=4, fg_color=ui.color("border"),
                                       progress_color=ui.color("accent"))
        self._bar.pack(fill="x", padx=12, pady=(0, 8))
        try:
            self.update_idletasks()
            _, _, right, bottom = window_work_area(owner.winfo_rootx(), owner.winfo_rooty(),
                                                    owner.winfo_width(), owner.winfo_height())
            width, height = 235, self.winfo_reqheight()
            self.geometry(f"{width}x{height}+{right - width - 16}+{bottom - height - 16}")
            self._set_click_through()
            self.deiconify()
        except (OSError, tk.TclError):
            self.destroy()
            raise

    def _set_click_through(self) -> None:
        user = ctypes.WinDLL("user32", use_last_error=True)
        user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user.GetWindowLongW.restype = ctypes.c_long
        user.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        user.SetWindowLongW.restype = ctypes.c_long
        window = int(self.frame(), 0)
        extended_style = -20
        styles = 0x00080000 | 0x00000020 | 0x08000000  # Layered, transparent, no activation
        previous = user.GetWindowLongW(window, extended_style)
        ctypes.set_last_error(0)
        if not user.SetWindowLongW(window, extended_style, previous | styles) and ctypes.get_last_error():
            raise ctypes.WinError(ctypes.get_last_error())

    def update_timer(self, text: str, fraction: float) -> None:
        self._caption.configure(text=text)
        self._bar.set(fraction)


class TrafficLabDialog(BaseDialog):
    def __init__(self, app) -> None:
        ui = app.ui
        title = ui.t("lab.title")
        super().__init__(app, app, title, 500, 530)
        self.add_heading("pulse", title, ui.t("lab.scope"))
        self._session: TrafficLab | None = None
        self._hud: _LabHud | None = None
        self._after: str | None = None
        self._key_down = False
        self._held_run = False
        self._samples: deque[tuple[int, int, int]] = deque(maxlen=40)
        self._fields: dict[str, ctk.CTkEntry] = {}
        self._inputs = []

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="ew", padx=18, pady=(6, 14))
        body.grid_columnconfigure(0, weight=1)
        controls = ctk.CTkFrame(body, fg_color="transparent")
        controls.grid(row=0, column=0, sticky="ew")
        controls.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="lab")

        self._label(controls, "lab.scenario").grid(row=0, column=0, columnspan=4, sticky="w")
        self._presets = self._menu(controls, [], command=self._use_preset)
        self._presets.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(0, 5))
        self._name = ctk.CTkEntry(controls, placeholder_text=ui.t("lab.profile_name"))
        self._name.grid(row=2, column=0, columnspan=2, sticky="ew", padx=(0, 6), pady=(0, 6))
        self._inputs.append(self._name)
        self._button(controls, "lab.save", self._save_profile).grid(
            row=2, column=2, sticky="ew", padx=(0, 6), pady=(0, 6))
        self._delete = self._button(controls, "lab.delete", self._delete_profile, editable=False)
        self._delete.grid(row=2, column=3, sticky="ew", pady=(0, 6))

        self._directions = {ui.t(f"lab.{key}"): key for key in DIRECTIONS}
        self._key_modes = {ui.t(f"lab.{key}"): key for key in KEY_MODES}
        self._label(controls, "lab.direction").grid(row=3, column=0, columnspan=2, sticky="w")
        self._label(controls, "lab.keyboard").grid(row=3, column=2, columnspan=2, sticky="w")
        self._direction = self._menu(controls, list(self._directions))
        self._direction.grid(row=4, column=0, columnspan=2, sticky="ew", padx=(0, 6))
        self._key_mode = self._menu(controls, list(self._key_modes))
        self._key_mode.grid(row=4, column=2, columnspan=2, sticky="ew")
        for column, key in enumerate(RANGES):
            self._label(controls, f"lab.{key}").grid(row=5, column=column, sticky="w", pady=(6, 0))
            entry = ctk.CTkEntry(controls, width=75)
            entry.grid(row=6, column=column, sticky="ew", padx=(0, 6) if column < 3 else 0)
            self._fields[key] = entry
            self._inputs.append(entry)

        self._show_hud = tk.BooleanVar(self)
        self._hud_choice = ctk.CTkCheckBox(controls, text=ui.t("lab.hud"), variable=self._show_hud,
                                          fg_color=ui.color("accent"), hover_color=ui.color("accent_hover"))
        self._hud_choice.grid(row=7, column=0, columnspan=4, sticky="w", pady=8)
        if sys.platform == "win32":
            self._inputs.append(self._hud_choice)
        else:
            self._hud_choice.configure(state="disabled")
        self._action = self._button(body, "lab.start", self._toggle, editable=False)
        self._action.configure(fg_color=ui.color("accent"), hover_color=ui.color("accent_hover"),
                               text_color=ui.color("accent_text"), height=31)
        self._action.grid(row=1, column=0, sticky="ew")

        self._status = self._label(body, "lab.ready")
        self._status.configure(wraplength=458, justify="left")
        self._status.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        self._progress = ctk.CTkProgressBar(body, height=4, fg_color=ui.color("border"),
                                            progress_color=ui.color("accent"))
        self._progress.grid(row=3, column=0, sticky="ew", pady=(3, 0))
        self._progress.set(0)
        self._build_results(body)

        self._refresh_profiles()
        self._use_preset(self._presets.get())
        self.bind("<KeyPress-F8>", self._press)
        self.bind("<KeyRelease-F8>", self._release)
        self.bind("<FocusOut>", lambda _event: self.after_idle(self._check_focus), add="+")
        self.fit_to_content()

    def _build_results(self, parent) -> None:
        ui = self.ui
        card = ctk.CTkFrame(parent, fg_color=ui.color("surface_alt"), corner_radius=8)
        card.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        results = ctk.CTkFrame(card, fg_color="transparent")
        results.pack(fill="x", padx=10, pady=7)
        results.grid_columnconfigure((0, 1, 2, 3), weight=1)
        for column, key in enumerate(("flow", "payload", "received", "bytes_received")):
            label = self._label(results, f"lab.{key}")
            label.grid(row=0, column=column, sticky="w" if column == 0 else "e")

        self._received = []
        for row, (direction, size, color) in enumerate(
            zip(("inbound", "outbound"), PROBE_PAYLOAD_SIZES, ("success", "accent")), start=1
        ):
            direction_label = self._label(results, f"lab.{direction}")
            direction_label.configure(text_color=ui.color(color))
            direction_label.grid(row=row, column=0, sticky="w")
            payload = self._label(results, "")
            payload.configure(text=ui.t("lab.byte_count", size=size), text_color=ui.color("text"))
            payload.grid(row=row, column=1, sticky="e")
            counts = (self._label(results, ""), self._label(results, ""))
            for column, label in enumerate(counts, start=2):
                label.configure(text_color=ui.color("text"))
                label.grid(row=row, column=column, sticky="e")
            self._received.append(counts)

        self._totals = self._label(results, "")
        self._totals.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(5, 0))
        self._chart = TrafficChart(results, ui, height=62)
        self._chart.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(2, 0))
        self._show_stats(LabStats(0, 0, 0, 0, 0, 0, 0))

    def _show_stats(self, stats: LabStats) -> None:
        for (packets_label, bytes_label), packets, total_bytes in zip(
            self._received, (stats.packets_in, stats.packets_out), (stats.bytes_in, stats.bytes_out)
        ):
            packets_label.configure(text=str(packets))
            bytes_label.configure(text=self.ui.t("lab.byte_count", size=total_bytes))
        self._totals.configure(text=self.ui.t("lab.totals", lost=stats.lost, queued=stats.queued,
                                               released=stats.released))

    def _label(self, parent, key: str) -> ctk.CTkLabel:
        return ctk.CTkLabel(parent, text=self.ui.t(key) if key else "", anchor="w", height=19,
                            text_color=self.ui.color("text_muted"), font=self.ui.theme.font(11))

    def _menu(self, parent, values: list[str], command=None) -> ctk.CTkOptionMenu:
        menu = ctk.CTkOptionMenu(parent, values=values, command=command, fg_color=self.ui.color("surface_alt"),
                                 button_color=self.ui.color("surface_high"), button_hover_color=self.ui.color("border"))
        self._inputs.append(menu)
        return menu

    def _button(self, parent, key, command, *, editable: bool = True) -> ctk.CTkButton:
        button = ctk.CTkButton(parent, text=self.ui.t(key), command=command, width=72,
                               fg_color=self.ui.color("surface_high"), hover_color=self.ui.color("border"))
        keyboard_button(button, self.ui.color("accent"))
        if editable:
            self._inputs.append(button)
        return button

    def _refresh_profiles(self, selected: str | None = None) -> None:
        self._builtins = {self.ui.t(f"lab.preset_{key}"): profile for key, profile in PRESETS.items()}
        self._saved = {self.ui.t("lab.saved_profile", name=name): name for name in self.app.settings.lab_profiles}
        self._presets.configure(values=[*self._builtins, *self._saved])
        self._presets.set(selected or next(iter(self._builtins)))
        self._sync_delete()

    def _sync_delete(self) -> None:
        enabled = self._session is None and self._presets.get() in self._saved
        self._delete.configure(state="normal" if enabled else "disabled")

    def _use_preset(self, selection: str) -> None:
        name = self._saved.get(selection, "")
        profile = LabProfile(**self.app.settings.lab_profiles[name]) if name else self._builtins[selection]
        self._name.delete(0, "end")
        if name:
            self._name.insert(0, name)
        self._direction.set(self.ui.t(f"lab.{profile.direction}"))
        self._key_mode.set(self.ui.t(f"lab.{profile.key_mode}"))
        self._show_hud.set(profile.hud)
        for key, entry in self._fields.items():
            entry.delete(0, "end")
            entry.insert(0, str(getattr(profile, key)))
        self._sync_delete()
        self._status.configure(text=self.ui.t("lab.ready"))

    def _profile(self) -> LabProfile | None:
        values = {}
        for key, entry in self._fields.items():
            minimum, maximum = RANGES[key]
            raw = entry.get().strip()
            if len(raw) > 4 or not raw.isdecimal() or not minimum <= int(raw) <= maximum:
                self._status.configure(text=self.ui.t("lab.invalid_value", field=self.ui.t(f"lab.{key}"),
                                                       minimum=minimum, maximum=maximum))
                entry.focus_set()
                return None
            values[key] = int(raw)
        return LabProfile(direction=self._directions[self._direction.get()],
                          key_mode=self._key_modes[self._key_mode.get()], hud=self._show_hud.get(), **values)

    def _save_profile(self) -> None:
        profile = self._profile()
        if profile is None:
            return
        name = self._name.get().strip()
        if not valid_profile_name(name):
            self._status.configure(text=self.ui.t("lab.invalid_name"))
            return
        profiles = self.app.settings.lab_profiles
        if name not in profiles and len(profiles) >= MAX_PROFILES:
            self._status.configure(text=self.ui.t("lab.profile_limit", limit=MAX_PROFILES))
            return
        if self.app.save_lab_profiles({**profiles, name: profile.to_dict()}):
            self._refresh_profiles(self.ui.t("lab.saved_profile", name=name))
            self._status.configure(text=self.ui.t("lab.saved"))

    def _delete_profile(self) -> None:
        name = self._saved[self._presets.get()]
        profiles = {key: value for key, value in self.app.settings.lab_profiles.items() if key != name}
        if self.app.save_lab_profiles(profiles):
            self._refresh_profiles()
            self._use_preset(self._presets.get())

    def _set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        for widget in self._inputs:
            widget.configure(state=state)
        self._sync_delete()
        self._action.configure(text=self.ui.t("lab.stop" if running else "lab.start"))

    def _toggle(self) -> None:
        if self._session is None:
            self._start()
        else:
            self._stop("stopped")

    def _start(self, *, held: bool = False) -> None:
        profile = self._profile()
        if profile is None:
            return
        now = time.monotonic()
        try:
            self._session = TrafficLab(profile, now)
        except OSError as error:
            self._status.configure(text=self.ui.t("lab.error", error=error))
            return
        self._held_run = held
        self._samples.clear()
        self._chart.set_samples(())
        self._show_stats(self._session.stats)
        self._last_counts = (0, 0)
        self._next_sample = now + SAMPLE_INTERVAL
        self._set_running(True)
        if profile.hud and sys.platform == "win32":
            try:
                self._hud = _LabHud(self)
            except (OSError, tk.TclError):
                LOG.warning("Could not display the UDP lab HUD", exc_info=True)
        self._tick()

    def _tick(self) -> None:
        self._after = None
        session = self._session
        if session is None:
            return
        now = time.monotonic()
        if now >= session.deadline:
            self._stop("timeout")
            return
        try:
            session.tick(now)
        except OSError as error:
            self._stop("error", error=error)
            return
        if now >= self._next_sample:
            self._sample()
            self._next_sample = now + SAMPLE_INTERVAL
        remaining = session.deadline - now
        text = self.ui.t("lab.countdown", seconds=remaining)
        fraction = remaining / session.profile.seconds
        self._status.configure(text=text)
        self._progress.set(fraction)
        if self._hud is not None:
            self._hud.update_timer(text, fraction)
        self._after = self.after(40, self._tick)

    def _sample(self) -> None:
        stats = self._session.stats
        prev_in, prev_out = self._last_counts
        self._samples.append((stats.packets_in - prev_in, stats.packets_out - prev_out, stats.queued))
        self._last_counts = (stats.packets_in, stats.packets_out)
        self._chart.set_samples(tuple(self._samples))
        self._show_stats(stats)

    def _stop(self, reason: str, *, error: OSError | None = None) -> None:
        if self._session is None:
            return
        try:
            if error is None:
                self._session.flush()
        except OSError as exc:
            reason, error = "error", exc
        self._sample()
        self._cleanup()
        self._set_running(False)
        self._progress.set(0)
        self._status.configure(text=self.ui.t(f"lab.{reason}", error=error))

    def _cleanup(self) -> None:
        if self._after is not None:
            self.after_cancel(self._after)
            self._after = None
        if self._hud is not None:
            self._hud.destroy()
            self._hud = None
        if self._session is not None:
            self._session.close()
            self._session = None
        self._held_run = False

    def _press(self, _event) -> str:
        if not self._key_down:
            self._key_down = True
            if self._key_modes[self._key_mode.get()] == "toggle":
                self._toggle()
            elif self._session is None:
                self._start(held=True)
        return "break"

    def _release(self, _event) -> str:
        self._key_down = False
        if self._held_run:
            self._stop("stopped")
        return "break"

    def _check_focus(self) -> None:
        if self._closing:
            return
        focused = self.focus_get()
        if focused is None or focused.winfo_toplevel() is not self:
            self._release(None)

    def close(self) -> None:
        self._stop("stopped")
        super().close()

    def destroy(self) -> None:
        self._cleanup()
        super().destroy()
