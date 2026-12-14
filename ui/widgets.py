"""Interface primitives for the flat dark panel."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

import customtkinter as ctk
from tkinter import Frame

from locales import I18n
from ui.icons import IconManager
from ui.theme import SIZE_BODY, SIZE_HEADING, SIZE_SMALL, SIZE_TINY, Theme

__all__ = [
    "Ui",
    "Tooltip",
    "TextBinder",
    "Card",
    "IconChip",
    "IconButton",
    "SegmentedControl",
    "SwitchRow",
    "section_title",
    "Toast",
    "mini_switch",
    "separator",
    "add_tooltip",
]


@dataclass
class Ui:
    """Small service locator handed to views and dialogs."""

    theme: Theme
    icons: IconManager
    i18n: I18n

    def t(self, key: str, **kwargs: object) -> str:
        return self.i18n.t(key, **kwargs)

    def color(self, attribute: str) -> str:
        return self.theme.color(attribute)

    def icon(self, name: str, size: int = 16, color: str | None = None):
        return self.icons.get(name, size, color)


class TextBinder:
    """Keeps widget texts in sync with the active language."""

    def __init__(self, ui: Ui) -> None:
        self._ui = ui
        self._items: list[tuple[ctk.CTkBaseClass, str, str, dict[str, object]]] = []

    def bind(self, widget, key: str, attribute: str = "text", **fmt: object) -> None:
        self._items.append((widget, attribute, key, fmt))
        self._apply_one(widget, attribute, key, fmt)

    def apply(self) -> None:
        for widget, attribute, key, fmt in self._items:
            self._apply_one(widget, attribute, key, fmt)

    def _apply_one(self, widget, attribute: str, key: str, fmt: dict[str, object]) -> None:
        resolved = {
            name: (value() if callable(value) else value) for name, value in fmt.items()
        }
        try:
            widget.configure(**{attribute: self._ui.t(key, **resolved)})
        except Exception:  # pragma: no cover - destroyed during a language switch
            pass


class Tooltip:
    def __init__(self, widget, ui: Ui, text: str | Callable[[], str], delay: int = 420) -> None:
        self._widget = widget
        self._ui = ui
        self._text = text
        self._delay = delay
        self._after_id: str | None = None
        self._window: ctk.CTkToplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event=None) -> None:
        self._cancel()
        self._after_id = self._widget.after(self._delay, self._show)

    def _cancel(self) -> None:
        if self._after_id is not None:
            try:
                self._widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _show(self) -> None:
        if self._window is not None or not self._widget.winfo_exists():
            return
        text = self._text() if callable(self._text) else self._text
        if not text:
            return
        window = ctk.CTkToplevel(self._widget)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        try:
            window.attributes("-alpha", 0.0)
        except Exception:  # pragma: no cover
            pass
        frame = ctk.CTkFrame(
            window,
            fg_color=self._ui.color("surface_high"),
            corner_radius=6,
            border_width=1,
            border_color=self._ui.color("border_strong"),
        )
        frame.pack(fill="both", expand=True)
        ctk.CTkLabel(
            frame,
            text=text,
            font=self._ui.theme.font(SIZE_SMALL),
            text_color=self._ui.color("text"),
            justify="left",
            wraplength=250,
        ).pack(padx=9, pady=6)
        window.update_idletasks()
        x = min(
            self._widget.winfo_pointerx() + 12,
            window.winfo_screenwidth() - window.winfo_reqwidth() - 8,
        )
        y = min(
            self._widget.winfo_pointery() + 16,
            window.winfo_screenheight() - window.winfo_reqheight() - 8,
        )
        window.geometry(f"+{x}+{y}")
        self._window = window
        self._fade(window, 0.0, 0.96)

    def _fade(self, window: ctk.CTkToplevel, current: float, target: float) -> None:
        step = 0.16 if target > current else -0.16
        value = current + step
        if (step > 0 and value >= target) or (step < 0 and value <= target):
            value = target
        try:
            window.attributes("-alpha", value)
        except Exception:
            return
        if value != target and window.winfo_exists():
            window.after(16, lambda: self._fade(window, value, target))

    def _hide(self, _event=None) -> None:
        self._cancel()
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass
            self._window = None


def add_tooltip(widget, ui: Ui, text) -> Tooltip:
    return Tooltip(widget, ui, text)


class Card(ctk.CTkFrame):
    def __init__(self, master, ui: Ui, padding: tuple[int, int] = (12, 10), **kwargs) -> None:
        super().__init__(
            master,
            fg_color=ui.color("surface"),
            corner_radius=12,
            border_width=1,
            border_color=ui.color("border"),
            **kwargs,
        )
        self._ui = ui
        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.pack(fill="both", expand=True, padx=padding[0], pady=padding[1])


class IconChip(ctk.CTkFrame):
    """Rounded square with a tinted icon, used as row/section marker."""

    def __init__(
        self,
        master,
        ui: Ui,
        icon: str,
        accent: str = "accent",
        size: int = 26,
        icon_size: int = 14,
    ) -> None:
        super().__init__(
            master,
            width=size,
            height=size,
            corner_radius=7,
            fg_color=ui.color(f"{accent}_soft") if accent == "accent" else ui.color("surface_high"),
            border_width=0,
        )
        self.grid_propagate(False)
        self.label = ctk.CTkLabel(
            self,
            text="",
            image=ui.icon(icon, icon_size, ui.color(accent)),
            width=size,
            height=size,
        )
        self.label.place(relx=0.5, rely=0.5, anchor="center")


class IconButton(ctk.CTkButton):
    def __init__(
        self,
        master,
        ui: Ui,
        icon: str,
        command: Callable[[], None] | None = None,
        size: int = 16,
        button_size: int = 28,
        tooltip: str | Callable[[], str] | None = None,
        tint: str | None = None,
    ) -> None:
        self._ui = ui
        self._icon_name = icon
        self._icon_size = size
        self._tint = tint
        super().__init__(
            master,
            text="",
            image=ui.icon(icon, size, tint or ui.color("text_muted")),
            width=button_size,
            height=button_size,
            corner_radius=7,
            fg_color="transparent",
            hover_color=ui.color("surface_high"),
            border_width=0,
            command=command,
        )
        if tooltip:
            add_tooltip(self, ui, tooltip)
        keyboard_button(self, ui.color("accent"))

    def set_icon(self, name: str, tint: str | None = None) -> None:
        self._icon_name = name
        if tint is not None:
            self._tint = tint
        self.configure(image=self._ui.icon(name, self._icon_size, self._tint or self._ui.color("text_muted")))


def keyboard_button(button: ctk.CTkButton, focus_color: str) -> None:
    Frame.configure(button, takefocus=lambda _path: str(int(button.cget("state") != "disabled")))
    original_width = button.cget("border_width")
    original_color = button.cget("border_color")
    Frame.bind(button, "<FocusIn>", lambda _event: button.configure(border_width=2, border_color=focus_color), add="+")
    Frame.bind(button, "<FocusOut>", lambda _event: button.configure(
        border_width=original_width, border_color=original_color), add="+")

    def invoke(_event):
        button.invoke()
        return "break"

    Frame.bind(button, "<Return>", invoke, add="+")
    Frame.bind(button, "<space>", invoke, add="+")


class SegmentedControl(ctk.CTkFrame):
    """Mode switch with two options, orange selection."""

    def __init__(
        self,
        master,
        ui: Ui,
        options: Sequence[tuple[str, str, str]],
        value: str,
        command: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(
            master,
            fg_color=ui.color("surface"),
            corner_radius=10,
            border_width=1,
            border_color=ui.color("border"),
        )
        self._ui = ui
        self._segments = list(options)
        self._value = value
        self._command = command
        self._buttons: dict[str, ctk.CTkButton] = {}

        for column, (key, _text_key, icon) in enumerate(self._segments):
            self.grid_columnconfigure(column, weight=1)
            button = ctk.CTkButton(
                self,
                text="",
                image=ui.icon(icon, 14, ui.color("text_muted")),
                compound="left",
                height=30,
                corner_radius=7,
                border_width=0,
                fg_color="transparent",
                hover_color=ui.color("surface_alt"),
                text_color=ui.color("text_muted"),
                font=ui.theme.font(SIZE_BODY, "bold"),
                command=lambda key=key: self._select(key, notify=True),
            )
            button.grid(row=0, column=column, padx=3, pady=3, sticky="ew")
            keyboard_button(button, ui.color("accent"))
            self._buttons[key] = button
        self.restyle()

    def _select(self, key: str, notify: bool = False) -> None:
        if key == self._value:
            return
        self._value = key
        self.restyle()
        if notify and self._command is not None:
            self._command(key)

    def set_value(self, key: str) -> None:
        if key in self._buttons and key != self._value:
            self._value = key
            self.restyle()

    @property
    def value(self) -> str:
        return self._value

    def retranslate(self) -> None:
        self.restyle()

    def restyle(self) -> None:
        for key, text_key, icon in self._segments:
            button = self._buttons[key]
            selected = key == self._value
            button.configure(
                text=self._ui.t(text_key),
                fg_color=self._ui.color("surface_high") if selected else "transparent",
                text_color=self._ui.color("accent") if selected else self._ui.color("text_muted"),
                hover_color=self._ui.color("surface_high"),
                image=self._ui.icon(
                    icon,
                    16,
                    self._ui.color("accent") if selected else self._ui.color("text_muted"),
                ),
            )


def mini_switch(master, ui: Ui, variable: ctk.BooleanVar, command: Callable[[], None] | None = None):
    switch = ctk.CTkSwitch(
        master,
        text="",
        width=36,
        height=20,
        switch_width=36,
        switch_height=20,
        corner_radius=10,
        fg_color=ui.color("border_strong"),
        progress_color=ui.color("accent"),
        button_color=ui.color("switch_knob"),
        button_hover_color=ui.color("switch_knob"),
        command=command,
        onvalue=True,
        offvalue=False,
        variable=variable,
    )
    Frame.configure(switch, takefocus=True)
    Frame.bind(switch, "<FocusIn>", lambda _event: switch.configure(button_color=ui.color("accent_hover")), add="+")
    Frame.bind(switch, "<FocusOut>", lambda _event: switch.configure(button_color=ui.color("switch_knob")), add="+")

    def toggle(_event):
        switch.toggle()
        return "break"

    Frame.bind(switch, "<space>", toggle, add="+")
    Frame.bind(switch, "<Return>", toggle, add="+")
    return switch


class SwitchRow(ctk.CTkFrame):
    """Label (+ optional hint) on the left, switch on the right."""

    def __init__(
        self,
        master,
        ui: Ui,
        text_key: str,
        value: bool,
        command: Callable[[bool], None] | None = None,
        hint_key: str | None = None,
        icon: str | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self._ui = ui
        self._command = command
        self._var = ctk.BooleanVar(value=bool(value))
        self.grid_columnconfigure(0, weight=1)

        text_column = 0
        if icon:
            ctk.CTkLabel(
                self, text="", image=ui.icon(icon, 17, ui.color("text_muted")), width=22
            ).grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 8))
            text_column = 1
            self.grid_columnconfigure(1, weight=1)

        self.label = ctk.CTkLabel(
            self,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.color("text"),
            anchor="w",
        )
        self.label.grid(row=0, column=text_column, sticky="w")

        self.hint: ctk.CTkLabel | None = None
        if hint_key:
            self.hint = ctk.CTkLabel(
                self,
                text="",
                font=ui.theme.font(SIZE_TINY),
                text_color=ui.color("text_muted"),
                anchor="w",
                justify="left",
                wraplength=300,
            )
            self.hint.grid(row=1, column=text_column, sticky="w", pady=(1, 0))

        self.switch = mini_switch(self, ui, self._var, self._on_toggle)
        self.switch.grid(row=0, column=text_column + 1, rowspan=2, sticky="e", padx=(10, 0))

        self.label.bind("<Button-1>", self._on_label_click, add="+")
        if self.hint is not None:
            self.hint.bind("<Button-1>", self._on_label_click, add="+")

        self._text_key = text_key
        self._hint_key = hint_key
        self.retranslate()

    @property
    def value(self) -> bool:
        return bool(self._var.get())

    @property
    def text_key(self) -> str:
        return self._text_key

    def set(self, value: bool, notify: bool = False) -> None:
        value = bool(value)
        if value == self.value:
            return
        self._var.set(value)
        if notify and self._command is not None:
            self._command(value)

    def retranslate(self) -> None:
        self.label.configure(text=self._ui.t(self._text_key))
        if self.hint is not None and self._hint_key:
            self.hint.configure(text=self._ui.t(self._hint_key))

    def _on_toggle(self) -> None:
        if self._command is not None:
            self._command(self.value)

    def _on_label_click(self, _event=None) -> None:
        self._var.set(not self.value)
        self._on_toggle()


def separator(master, ui: Ui) -> ctk.CTkFrame:
    return ctk.CTkFrame(master, height=1, fg_color=ui.color("border_strong"))


def section_title(
    master,
    ui: Ui,
    icon: str,
    text_key: str,
    subtitle_key: str | None = None,
) -> tuple[ctk.CTkFrame, ctk.CTkLabel, ctk.CTkLabel | None]:
    frame = ctk.CTkFrame(master, fg_color="transparent")
    frame.grid_columnconfigure(1, weight=1)
    IconChip(frame, ui, icon, size=27, icon_size=19).grid(row=0, column=0, sticky="w", padx=(0, 8))
    title = ctk.CTkLabel(
        frame,
        text=ui.t(text_key),
        font=ui.theme.font(SIZE_HEADING, "bold", display=True),
        text_color=ui.color("text"),
        anchor="w",
    )
    title.grid(row=0, column=1, sticky="w")
    subtitle = None
    if subtitle_key:
        subtitle = ctk.CTkLabel(
            frame,
            text=ui.t(subtitle_key),
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.color("text_muted"),
            anchor="w",
            justify="left",
            wraplength=340,
        )
        subtitle.grid(row=1, column=1, sticky="w", pady=(2, 0))
    return frame, title, subtitle


class Toast(ctk.CTkToplevel):
    """Transient notification anchored to the main window."""

    _active: "Toast | None" = None

    def __init__(self, master, ui: Ui, text: str, kind: str = "info") -> None:
        super().__init__(master)
        previous = Toast._active
        Toast._active = self
        if previous is not None:
            try:
                previous.after(320, previous.destroy)
            except Exception:
                pass

        self._ui = ui
        self._master = master
        self._alive = True
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        try:
            self.attributes("-alpha", 0.0)
        except Exception:
            pass

        accent = {
            "success": ui.color("success"),
            "error": ui.color("danger"),
            "warning": ui.color("warning"),
        }.get(kind, ui.color("accent"))
        icon_name = {"success": "check", "error": "alert", "warning": "alert"}.get(kind, "info")

        frame = ctk.CTkFrame(
            self,
            fg_color=ui.color("surface_high"),
            corner_radius=8,
            border_width=1,
            border_color=ui.color("border_strong"),
        )
        frame.pack(fill="both", expand=True)
        ctk.CTkLabel(frame, text="", image=ui.icon(icon_name, 14, accent)).pack(
            side="left", padx=(12, 7), pady=8
        )
        ctk.CTkLabel(
            frame,
            text=text,
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.color("text"),
            wraplength=330,
            justify="left",
        ).pack(side="left", padx=(0, 14), pady=8)

        self.update_idletasks()
        width = max(self.winfo_reqwidth(), 200)
        height = self.winfo_reqheight()
        self._place(width, height)
        self._animate(0.0, 0.97)
        self.after(2600, lambda: self._animate(0.97, 0.0, destroy=True))

    def _place(self, width: int, height: int) -> None:
        try:
            self._master.update_idletasks()
            root_x = self._master.winfo_rootx()
            root_y = self._master.winfo_rooty()
            root_w = self._master.winfo_width()
            root_h = self._master.winfo_height()
        except Exception:
            root_x = root_y = 0
            root_w = self.winfo_screenwidth()
            root_h = self.winfo_screenheight()
        x = root_x + (root_w - width) // 2
        y = root_y + root_h - height - 16
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _animate(self, current: float, target: float, destroy: bool = False) -> None:
        if not self._alive:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        step = 0.14 if target > current else -0.14
        value = current + step
        if (step > 0 and value >= target) or (step < 0 and value <= target):
            value = target
        try:
            self.attributes("-alpha", value)
        except Exception:
            if destroy:
                self.destroy()
            return
        if value != target:
            self.after(16, lambda: self._animate(value, target, destroy))
        elif destroy:
            self.destroy()

    def destroy(self) -> None:
        self._alive = False
        try:
            super().destroy()
        except Exception:
            pass
        if Toast._active is self:
            Toast._active = None
