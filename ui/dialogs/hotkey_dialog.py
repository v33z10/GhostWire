"""Shortcut recording dialog."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Callable

import customtkinter as ctk

from hotkeys.model import canonical, is_modifier, ordered_tokens
from hotkeys.recorder import ComboRecorder
from ui.dialogs.base import BaseDialog
from ui.theme import SIZE_SMALL, SIZE_TINY

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.app import GhostWireApp

LOG = logging.getLogger(__name__)

__all__ = ["HotkeyDialog"]


class HotkeyDialog(BaseDialog):
    def __init__(
        self,
        master,
        app: "GhostWireApp",
        initial: list[str] | None,
        on_saved: Callable[[str], None],
    ) -> None:
        super().__init__(master, app, app.ui.t("hotkey.dialog_title"), 440, 320)
        self._on_saved = on_saved
        self._captured: list[str] = list(initial or [])
        self._recorder = ComboRecorder(
            on_update=lambda tokens: app.post(lambda: self._on_tokens(tokens, False)),
            on_complete=lambda tokens: app.post(lambda: self._on_tokens(tokens, True)),
        )

        self.add_heading(
            "keyboard",
            app.ui.t("hotkey.dialog_title"),
            app.ui.t("hotkey.dialog_hint"),
        )

        self._display = ctk.CTkFrame(
            self,
            fg_color=app.ui.color("surface_alt"),
            corner_radius=10,
            border_width=1,
            border_color=app.ui.color("border"),
            height=86,
        )
        self._display.grid(row=1, column=0, sticky="ew", padx=18, pady=(10, 0))
        self._display.grid_propagate(False)

        inner = ctk.CTkFrame(self._display, fg_color="transparent")
        inner.place(relx=0.5, rely=0.5, anchor="center")
        self._combo_label = ctk.CTkLabel(
            inner,
            text="",
            font=app.ui.theme.font(18, "bold", display=True),
            text_color=app.ui.color("accent"),
        )
        self._combo_label.pack()
        self._status_label = ctk.CTkLabel(
            inner,
            text="",
            font=app.ui.theme.font(SIZE_SMALL),
            text_color=app.ui.color("text_muted"),
        )
        self._status_label.pack(pady=(4, 0))

        self._validation = ctk.CTkLabel(
            self,
            text="",
            font=app.ui.theme.font(SIZE_TINY),
            text_color=app.ui.color("danger"),
            anchor="w",
        )
        self._validation.grid(row=2, column=0, sticky="ew", padx=20, pady=(6, 0))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, sticky="ew", padx=18, pady=(8, 16))
        footer.grid_columnconfigure(1, weight=1)

        self._clear_button = ctk.CTkButton(
            footer,
            text=app.ui.t("hotkey.dialog_clear"),
            height=32,
            width=92,
            corner_radius=7,
            fg_color="transparent",
            hover_color=app.ui.color("surface_high"),
            text_color=app.ui.color("text_muted"),
            font=app.ui.theme.font(SIZE_SMALL),
            command=self._clear,
        )
        self._clear_button.grid(row=0, column=0, sticky="w")

        self._cancel_button = ctk.CTkButton(
            footer,
            text=app.ui.t("hotkey.dialog_cancel"),
            height=32,
            width=96,
            corner_radius=7,
            fg_color="transparent",
            hover_color=app.ui.color("surface_high"),
            text_color=app.ui.color("text"),
            font=app.ui.theme.font(SIZE_SMALL),
            command=self.close,
        )
        self._cancel_button.grid(row=0, column=2, sticky="e", padx=(0, 6))

        self._save_button = ctk.CTkButton(
            footer,
            text=app.ui.t("hotkey.dialog_save"),
            height=32,
            width=110,
            corner_radius=7,
            fg_color=app.ui.color("accent"),
            hover_color=app.ui.color("accent_hover"),
            text_color=app.ui.color("accent_text"),
            font=app.ui.theme.font(SIZE_SMALL, "bold"),
            command=self._save,
        )
        self._save_button.grid(row=0, column=3, sticky="e")

        self._render()
        self._start_recorder()
        self.after(120, self._focus)

    def _focus(self) -> None:
        try:
            self.focus_force()
        except Exception:
            pass

    def _start_recorder(self) -> None:
        if not self._recorder.start():
            self._validation.configure(
                text=self.ui.t("hotkey.unavailable", error=self._recorder.last_error or "")
            )
            self._status_label.configure(text=self.ui.t("hotkey.dialog_waiting"))

    def _on_tokens(self, tokens: list[str], complete: bool) -> None:
        if not self.winfo_exists():
            return
        if tokens:
            self._captured = tokens
        self._render(complete=complete)

    def _render(self, complete: bool = False) -> None:
        ui = self.ui
        has_tokens = bool(self._captured)
        self._combo_label.configure(
            text=ui.i18n.format_combo(ordered_tokens(self._captured)) if has_tokens else "—",
            text_color=ui.color("accent") if has_tokens else ui.color("text_faint"),
        )
        self._status_label.configure(
            text=ui.t("hotkey.dialog_captured") if has_tokens and complete else ui.t("hotkey.dialog_waiting")
        )
        only_modifiers = has_tokens and all(is_modifier(token) for token in self._captured)
        self._validation.configure(text=ui.t("hotkey.dialog_need_key") if only_modifiers else "")
        self._save_button.configure(
            state="normal" if has_tokens and not only_modifiers else "disabled"
        )

    def _clear(self) -> None:
        self._captured = []
        self._render()

    def _save(self) -> None:
        if not self._captured or all(is_modifier(token) for token in self._captured):
            return
        self._on_saved(canonical(self._captured))
        self.close()

    def close(self) -> None:
        try:
            self._recorder.stop()
        finally:
            super().close()

    def destroy(self) -> None:
        try:
            self._recorder.stop()
        finally:
            super().destroy()
