"""Dialogs for diagnostics, local testing, history and settings transfer."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.loopback import run_loopback
from core.session_history import export_session
from ui.dialogs.base import BaseDialog
from ui.widgets import keyboard_button


def _button(parent, ui, key, command) -> ctk.CTkButton:
    button = ctk.CTkButton(parent, text=ui.t(key), command=command, fg_color=ui.color("surface_high"),
                           hover_color=ui.color("accent_soft"), text_color=ui.color("text"))
    keyboard_button(button, ui.color("accent"))
    return button


class MaintenanceDialog(BaseDialog):
    def __init__(self, app) -> None:
        ui = app.ui
        super().__init__(app, app, ui.t("tools.diagnostics"), 440, 415)
        self.add_heading("info", ui.t("tools.diagnostics"))
        self._report = app.diagnostic_report()
        details = ctk.CTkTextbox(self, height=153, wrap="word", fg_color=ui.color("surface_alt"),
                                 font=ui.theme.font(12))
        details.grid(row=1, column=0, sticky="ew", padx=18, pady=(6, 8))
        details.insert("1.0", self._report)
        details.configure(state="disabled")
        _button(self, ui, "tools.copy_report", self._copy).grid(row=2, column=0, sticky="ew", padx=18)
        self._test_button = _button(self, ui, "tools.loopback", self._run)
        self._test_button.grid(row=3, column=0, sticky="ew", padx=18, pady=(8, 0))
        self._test_status = ctk.CTkLabel(self, text=ui.t("tools.loopback_hint"),
                                         wraplength=395, justify="left", anchor="w")
        self._test_status.grid(row=4, column=0, sticky="ew", padx=18, pady=(8, 12))

    def _copy(self) -> None:
        self.app.clipboard_clear()
        self.app.clipboard_append(self._report)
        self.app.show_toast(self.ui.t("tools.copied"))

    def _run(self) -> None:
        if self.app.controller.is_active:
            self._test_status.configure(text=self.ui.t("tools.stop_first"))
            return
        native = self.app.is_elevated()
        self._test_button.configure(state="disabled")
        self._test_status.configure(text=self.ui.t("tools.testing"))

        def worker() -> None:
            try:
                report = run_loopback(native=native)
            except (OSError, RuntimeError) as exc:
                self.app.post(lambda error=str(exc): self._result(None, error))
            else:
                self.app.post(lambda: self._result(report, ""))

        threading.Thread(target=worker, name="ghostwire-local-test", daemon=True).start()

    def _result(self, result, error: str) -> None:
        if self._closing or not self.winfo_exists():
            return
        self._test_button.configure(state="normal")
        if result is None:
            self._test_status.configure(text=self.ui.t("tools.test_error", error=error))
            return
        passed = result.reached_before and result.blocked_during and result.reached_after and result.timeout_restored
        self._test_status.configure(text=self.ui.t(
            "tools.test_result", backend=self.ui.t("tools.native" if result.native else "tools.simulation"),
            result=self.ui.t("tools.passed" if passed else "tools.failed"), ms=round(result.stop_ms, 1),
        ))


class HistoryDialog(BaseDialog):
    def __init__(self, app) -> None:
        ui = app.ui
        super().__init__(app, app, ui.t("tools.history"), 460, 412)
        self.add_heading("timer", ui.t("tools.history"))
        records = list(reversed(app.history.records))
        self._records = {
            f"{index + 1}. {record.started.replace('T', ' ')[:19]} · {record.mode}": record
            for index, record in enumerate(records)
        }
        if not self._records:
            ctk.CTkLabel(self, text=ui.t("tools.history_empty")).grid(row=1, column=0, padx=18, pady=10)
            self.fit_to_content()
            return
        self._chooser = ctk.CTkOptionMenu(self, values=list(self._records), command=self._show_record,
                                         fg_color=ui.color("surface_high"), button_color=ui.color("accent_soft"),
                                         button_hover_color=ui.color("accent"))
        self._chooser.grid(row=1, column=0, sticky="ew", padx=18, pady=8)
        self._summary = ctk.CTkLabel(self, text="", justify="left", anchor="w", wraplength=410)
        self._summary.grid(row=2, column=0, sticky="ew", padx=18)
        self._chart = tk.Canvas(self, width=410, height=152, background=ui.color("surface_alt"), highlightthickness=0)
        self._chart.grid(row=3, column=0, sticky="ew", padx=18, pady=8)
        self._chart.bind("<Configure>", lambda _event: self._draw())
        self._export = _button(self, ui, "tools.export_csv", self._write_csv)
        self._export.grid(row=4, column=0, sticky="ew", padx=18, pady=(0, 12))
        self._show_record(next(iter(self._records)))

    def _show_record(self, key: str) -> None:
        self._record = self._records[key]
        record = self._record
        _, seen, held, errors = record.samples[-1] if record.samples else (0, 0, 0, 0)
        reason = self.ui.t(f"tools.reason_{record.reason}")
        if reason == f"tools.reason_{record.reason}":
            reason = record.reason
        self._summary.configure(text=self.ui.t("tools.history_summary", duration=record.duration, reason=reason,
                                               seen=seen, held=held, errors=errors,
                                               stop=round(record.stop_ms, 1) if record.stop_ms is not None else "—"))
        self._draw()

    def _draw(self) -> None:
        if not hasattr(self, "_record"):
            return
        chart = self._chart
        chart.delete("all")
        samples = self._record.samples
        width, height = chart.winfo_width(), chart.winfo_height()
        if len(samples) < 2 or width < 50 or height < 55:
            return
        chart.create_line(16, 16, 16, height - 23, width - 12, height - 23, fill=self.ui.color("border_strong"))
        duration = max(samples[-1][0], 0.001)
        maximum = max(samples[-1][1], 1)
        for column, color in ((1, "accent"), (2, "text")):
            points = [(16 + sample[0] / duration * (width - 30),
                       height - 23 - sample[column] / maximum * (height - 41)) for sample in samples]
            chart.create_line(*points, fill=self.ui.color(color), width=2)
        chart.create_text(18, height - 11, anchor="w", text="0", fill=self.ui.color("text_muted"))
        chart.create_text(width - 13, height - 11, anchor="e",
                          text=self.ui.t("tools.time_axis", duration=duration), fill=self.ui.color("text_muted"))

    def _write_csv(self) -> None:
        destination = filedialog.asksaveasfilename(parent=self, defaultextension=".csv",
                                                    initialfile="ghostwire-session.csv",
                                                    filetypes=[("CSV", "*.csv")])
        if destination:
            try:
                export_session(self._record, Path(destination))
            except OSError as exc:
                messagebox.showerror("GhostWire", str(exc), parent=self)


class SettingsTransferDialog(BaseDialog):
    def __init__(self, app, selected: dict, *, reset: bool = False) -> None:
        ui = app.ui
        title = ui.t("tools.reset" if reset else "tools.import")
        super().__init__(app, app, title, 470, 370)
        self.add_heading("sliders", title, ui.t("tools.preview"))
        self._choices = {}
        self._values = selected
        current = app.settings.to_dict()
        listing = ctk.CTkScrollableFrame(self, fg_color=ui.color("surface_alt"), height=208)
        listing.grid(row=1, column=0, sticky="ew", padx=18, pady=8)
        for key, value in selected.items():
            choice = tk.BooleanVar(self, not reset)
            self._choices[key] = choice
            title_key = f"config_field.{key}"
            label = ui.t(title_key)
            if label == title_key:
                label = key
            old = str(current[key])
            new = str(value)
            ctk.CTkCheckBox(listing, variable=choice,
                            text=f"{label}\n{old[:34]} → {new[:34]}",
                            font=ui.theme.font(11)).pack(fill="x", padx=6, pady=4)
        _button(self, ui, "tools.apply_selected", self._apply).grid(row=2, column=0, sticky="ew", padx=18, pady=(2, 12))

    def _apply(self) -> None:
        selected = {key: self._values[key] for key, choice in self._choices.items() if choice.get()}
        if selected and self.app.apply_imported_settings(selected):
            self.close()
