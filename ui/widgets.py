"""Reusable interface primitives for the compact panel.

Widgets receive a :class:`Ui` bundle (theme + icons + translator) and use
CustomTkinter ``(light, dark)`` colour tuples, so switching appearance is a
single ``set_appearance_mode`` call instead of a rebuild.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

import customtkinter as ctk

from locales import I18n
from ui.icons import IconManager
from ui.theme import SIZE_BODY, SIZE_HEADING, SIZE_SMALL, Theme

__all__ = [
    "Ui",
    "Tooltip",
    "TextBinder",
    "Card",
    "Tile",
    "IconChip",
    "IconButton",
    "SegmentedControl",
    "SwitchRow",
    "section_title",
    "Toast",
    "add_tooltip",
]


@dataclass
class Ui:
    """Small service locator handed to every view and dialog."""

    theme: Theme
    icons: IconManager
    i18n: I18n

    def t(self, key: str, **kwargs: object) -> str:
        return self.i18n.t(key, **kwargs)

    def pair(self, attribute: str) -> tuple[str, str]:
        return self.theme.pair(attribute)

    def icon(self, name: str, size: int = 18, color: str | tuple[str, str] | None = None):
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
        except Exception:  # pragma: no cover - widget destroyed during a language switch
            pass


class Tooltip:
    """Minimal hover tooltip that follows the active theme."""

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
            fg_color=self._ui.pair("surface_high"),
            corner_radius=8,
            border_width=1,
            border_color=self._ui.pair("border"),
        )
        frame.pack(fill="both", expand=True)
        ctk.CTkLabel(
            frame,
            text=text,
            font=self._ui.theme.font(SIZE_SMALL),
            text_color=self._ui.pair("text"),
            justify="left",
            wraplength=260,
        ).pack(padx=9, pady=6)
        window.update_idletasks()
        x = self._widget.winfo_pointerx() + 12
        y = self._widget.winfo_pointery() + 16
        width = window.winfo_reqwidth()
        height = window.winfo_reqheight()
        x = min(x, window.winfo_screenwidth() - width - 8)
        y = min(y, window.winfo_screenheight() - height - 8)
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
    """Rounded surface with a padded content area."""

    def __init__(self, master, ui: Ui, padding: tuple[int, int] = (14, 12), **kwargs) -> None:
        super().__init__(
            master,
            fg_color=ui.pair("surface"),
            corner_radius=16,
            border_width=1,
            border_color=ui.pair("border"),
            **kwargs,
        )
        self._ui = ui
        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.pack(fill="both", expand=True, padx=padding[0], pady=padding[1])


class IconChip(ctk.CTkFrame):
    """Soft-tinted rounded square holding a single icon."""

    def __init__(
        self,
        master,
        ui: Ui,
        icon: str,
        accent: str = "accent",
        size: int = 28,
        icon_size: int = 15,
    ) -> None:
        super().__init__(
            master,
            width=size,
            height=size,
            corner_radius=9,
            fg_color=ui.pair(f"{accent}_soft"),
            border_width=0,
        )
        self.grid_propagate(False)
        self._ui = ui
        self._icon = icon
        self._accent = accent
        self._icon_size = icon_size
        self.label = ctk.CTkLabel(
            self, text="", image=ui.icon(icon, icon_size, ui.pair(accent)), width=size, height=size
        )
        self.label.place(relx=0.5, rely=0.5, anchor="center")

    def set(self, icon: str | None = None, accent: str | None = None) -> None:
        if icon:
            self._icon = icon
        if accent:
            self._accent = accent
        self.configure(fg_color=self._ui.pair(f"{self._accent}_soft"))
        self.label.configure(image=self._ui.icon(self._icon, self._icon_size, self._ui.pair(self._accent)))


class Tile(ctk.CTkFrame):
    """Compact settings tile: icon chip, title and a control slot."""

    def __init__(
        self,
        master,
        ui: Ui,
        icon: str,
        title_key: str,
        accent: str = "accent",
        height: int = 78,
    ) -> None:
        super().__init__(
            master,
            fg_color=ui.pair("surface"),
            corner_radius=14,
            border_width=1,
            border_color=ui.pair("border"),
            height=height,
        )
        self.grid_propagate(False)
        self._ui = ui
        self._title_key = title_key
        self.grid_columnconfigure(1, weight=1)

        self.chip = IconChip(self, ui, icon, accent)
        self.chip.grid(row=0, column=0, sticky="w", padx=(11, 9), pady=10)

        self.title = ctk.CTkLabel(
            self,
            text=ui.t(title_key),
            font=ui.theme.font(SIZE_BODY, "bold"),
            text_color=ui.pair("text"),
            anchor="w",
        )
        self.title.grid(row=0, column=1, sticky="w")

        self.slot = ctk.CTkFrame(self, fg_color="transparent")
        self.slot.grid(row=0, column=2, sticky="e", padx=(4, 11), pady=8)

    def retranslate(self) -> None:
        self.title.configure(text=self._ui.t(self._title_key))


class IconButton(ctk.CTkButton):
    """Square, icon-only button with hover surface and optional tooltip."""

    def __init__(
        self,
        master,
        ui: Ui,
        icon: str,
        command: Callable[[], None] | None = None,
        size: int = 16,
        button_size: int = 28,
        tooltip: str | Callable[[], str] | None = None,
        tint: tuple[str, str] | None = None,
    ) -> None:
        self._ui = ui
        self._icon_name = icon
        self._icon_size = size
        self._tint = tint
        super().__init__(
            master,
            text="",
            image=ui.icon(icon, size, tint or ui.pair("text_muted")),
            width=button_size,
            height=button_size,
            corner_radius=8,
            fg_color="transparent",
            hover_color=ui.pair("surface_high"),
            border_width=0,
            command=command,
        )
        if tooltip:
            add_tooltip(self, ui, tooltip)

    def set_icon(self, name: str, tint: tuple[str, str] | None = None) -> None:
        self._icon_name = name
        if tint is not None:
            self._tint = tint
        self.configure(
            image=self._ui.icon(name, self._icon_size, self._tint or self._ui.pair("text_muted"))
        )


class SegmentedControl(ctk.CTkFrame):
    """Two-or-more option switch with per-option icon, label and accent."""

    def __init__(
        self,
        master,
        ui: Ui,
        options: Sequence[tuple[str, str, str, str]],
        value: str,
        command: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(
            master,
            fg_color=ui.pair("surface_alt"),
            corner_radius=11,
            border_width=1,
            border_color=ui.pair("border"),
        )
        self._ui = ui
        self._segments = list(options)
        self._value = value
        self._command = command
        self._buttons: dict[str, ctk.CTkButton] = {}

        for column, (key, _text_key, icon, _accent) in enumerate(self._segments):
            self.grid_columnconfigure(column, weight=1)
            button = ctk.CTkButton(
                self,
                text="",
                image=ui.icon(icon, 15, ui.pair("text_muted")),
                compound="left",
                height=30,
                corner_radius=8,
                border_width=0,
                fg_color="transparent",
                hover_color=ui.pair("surface"),
                text_color=ui.pair("text_muted"),
                font=ui.theme.font(SIZE_SMALL, "bold"),
                command=lambda key=key: self._select(key, notify=True),
            )
            button.grid(row=0, column=column, padx=3, pady=3, sticky="ew")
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
        for key, text_key, icon, accent in self._segments:
            button = self._buttons[key]
            selected = key == self._value
            button.configure(
                text=self._ui.t(text_key),
                fg_color=self._ui.pair(f"{accent}_soft") if selected else "transparent",
                text_color=self._ui.pair(accent) if selected else self._ui.pair("text_muted"),
                hover_color=self._ui.pair(f"{accent}_soft") if selected else self._ui.pair("surface"),
                image=self._ui.icon(
                    icon, 15, self._ui.pair(accent) if selected else self._ui.pair("text_muted")
                ),
            )


class SwitchRow(ctk.CTkFrame):
    """Label + hint on the left, switch on the right; the label is clickable."""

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
            self._icon = ctk.CTkLabel(
                self, text="", image=ui.icon(icon, 16, ui.pair("text_muted")), width=20
            )
            self._icon.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 8))
            text_column = 1
            self.grid_columnconfigure(1, weight=1)

        self.label = ctk.CTkLabel(
            self,
            text="",
            font=ui.theme.font(SIZE_BODY),
            text_color=ui.pair("text"),
            anchor="w",
        )
        self.label.grid(row=0, column=text_column, sticky="w")

        self.hint: ctk.CTkLabel | None = None
        if hint_key:
            self.hint = ctk.CTkLabel(
                self,
                text="",
                font=ui.theme.font(SIZE_SMALL),
                text_color=ui.pair("text_muted"),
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


def mini_switch(
    master,
    ui: Ui,
    variable: ctk.BooleanVar,
    command: Callable[[], None] | None = None,
) -> ctk.CTkSwitch:
    """Small switch used inside tiles and rows."""
    return ctk.CTkSwitch(
        master,
        text="",
        width=36,
        height=20,
        switch_width=36,
        switch_height=20,
        corner_radius=10,
        fg_color=ui.pair("border"),
        progress_color=ui.pair("accent"),
        button_color=ui.pair("switch_knob"),
        button_hover_color=ui.pair("switch_knob"),
        command=command,
        onvalue=True,
        offvalue=False,
        variable=variable,
    )


def section_title(
    master,
    ui: Ui,
    icon: str,
    text_key: str,
    subtitle_key: str | None = None,
    accent: str = "accent",
) -> tuple[ctk.CTkFrame, ctk.CTkLabel, ctk.CTkLabel | None]:
    """Icon + heading (+ optional subtitle), returned with its labels."""
    frame = ctk.CTkFrame(master, fg_color="transparent")
    frame.grid_columnconfigure(1, weight=1)
    chip = IconChip(frame, ui, icon, accent, size=24, icon_size=13)
    chip.grid(row=0, column=0, sticky="w", padx=(0, 8))
    title = ctk.CTkLabel(
        frame,
        text=ui.t(text_key),
        font=ui.theme.font(SIZE_HEADING, "bold", display=True),
        text_color=ui.pair("text"),
        anchor="w",
    )
    title.grid(row=0, column=1, sticky="w")
    subtitle = None
    if subtitle_key:
        subtitle = ctk.CTkLabel(
            frame,
            text=ui.t(subtitle_key),
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            anchor="w",
            justify="left",
            wraplength=340,
        )
        subtitle.grid(row=1, column=1, sticky="w", pady=(3, 0))
    return frame, title, subtitle


class Toast(ctk.CTkToplevel):
    """Transient overlay notification anchored to the main window."""

    _active: "Toast | None" = None

    def __init__(self, master, ui: Ui, text: str, kind: str = "info") -> None:
        super().__init__(master)
        previous = Toast._active
        Toast._active = self
        if previous is not None:
            # CustomTkinter schedules an internal deiconify ~200 ms after a
            # toplevel is created; destroying that early raises in Tk. Give the
            # old toast enough time to finish its own initialisation.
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
            "success": ui.pair("success"),
            "error": ui.pair("danger"),
            "warning": ui.pair("warning"),
        }.get(kind, ui.pair("accent"))
        icon_name = {"success": "check", "error": "alert", "warning": "alert"}.get(kind, "info")

        frame = ctk.CTkFrame(
            self,
            fg_color=ui.pair("surface_high"),
            corner_radius=10,
            border_width=1,
            border_color=ui.pair("border"),
        )
        frame.pack(fill="both", expand=True)
        ctk.CTkLabel(frame, text="", image=ui.icon(icon_name, 15, accent)).pack(
            side="left", padx=(12, 7), pady=8
        )
        ctk.CTkLabel(
            frame,
            text=text,
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text"),
            wraplength=330,
            justify="left",
        ).pack(side="left", padx=(0, 14), pady=8)

        self.update_idletasks()
        width = max(self.winfo_reqwidth(), 200)
        height = self.winfo_reqheight()
        self._place(width, height)
        self._fade_in()
        self.after(2600, self._fade_out)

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
        y = root_y + root_h - height - 18
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _fade_in(self) -> None:
        self._animate(0.0, 0.97)

    def _fade_out(self) -> None:
        self._animate(0.97, 0.0, destroy=True)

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
