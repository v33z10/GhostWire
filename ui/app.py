"""GhostWire application shell: window, navigation, wiring and persistence."""

from __future__ import annotations

import logging
import queue
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk

from audio import AudioService
from config import ConfigManager, default_activation_sound, default_deactivation_sound
from core.controller import Controller
from core.models import Mode
from core.network import create_network_module
from hotkeys.listener import HotkeyEngine
from hotkeys.model import canonical, ordered_tokens, parse_combo
from locales import I18n, LOCALES_DIR
from ui.dialogs import HotkeyDialog, KeepAliveDialog
from ui.icons import IconManager
from ui.theme import SIZE_BODY, SIZE_SMALL, SIZE_TINY, Theme
from ui.views import DashboardView, SettingsView
from ui.widgets import IconButton, Toast, Ui

LOG = logging.getLogger(__name__)

__all__ = ["GhostWireApp"]


class _NavButton(ctk.CTkButton):
    def __init__(self, master, ui: Ui, icon: str, text_key: str, command) -> None:
        self.ui = ui
        self.icon_name = icon
        self.text_key = text_key
        self._selected = False
        super().__init__(
            master,
            text="",
            image=ui.icon(icon, 18, ui.pair("text_muted")),
            compound="left",
            anchor="w",
            height=42,
            corner_radius=10,
            border_width=0,
            fg_color="transparent",
            hover_color=ui.pair("surface_alt"),
            text_color=ui.pair("text_muted"),
            font=ui.theme.font(SIZE_BODY),
            command=command,
        )
        self.retranslate()

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._restyle()

    def retranslate(self) -> None:
        self.configure(text=self.ui.t(self.text_key))
        self._restyle()

    def _restyle(self) -> None:
        ui = self.ui
        self.configure(
            fg_color=ui.pair("accent_soft") if self._selected else "transparent",
            text_color=ui.pair("accent") if self._selected else ui.pair("text_muted"),
            image=ui.icon(
                self.icon_name,
                18,
                ui.pair("accent") if self._selected else ui.pair("text_muted"),
            ),
        )


class GhostWireApp(ctk.CTk):
    VERSION = "1.0.0"

    def __init__(self) -> None:
        self._config = ConfigManager()
        self.settings = self._config.load()
        self._theme = Theme(self.settings.theme)

        ctk.set_appearance_mode(self.settings.theme)
        ctk.set_default_color_theme("blue")

        super().__init__(fg_color=self._theme.pair("bg"))

        self._i18n = I18n(LOCALES_DIR, language=self.settings.language)
        self.ui = Ui(self._theme, IconManager(), self._i18n)

        self._audio = AudioService()
        self._network = create_network_module(self.settings.network_module)
        self._controller = Controller(
            self.settings,
            self._network,
            self._audio,
            emit=self._on_controller_event,
        )
        self._actions: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._modal_open = False
        self._view_name = "control"

        self._configure_window()
        self._build_ui()
        self._bind_hotkeys()
        self._apply_topmost(self.settings.always_on_top)

        self.after(20, self._drain_actions)
        self.after(120, self._tick)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------- properties
    @property
    def controller(self) -> Controller:
        return self._controller

    @property
    def hotkey_engine(self) -> HotkeyEngine:
        return self._hotkeys

    # ----------------------------------------------------------------- window
    def _configure_window(self) -> None:
        self.title("GhostWire")
        geometry = self.settings.window_geometry or "1160x800"
        self.geometry(geometry)
        self.minsize(1020, 700)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
        if icon_path.is_file():
            try:
                self.iconbitmap(str(icon_path))
            except Exception:  # pragma: no cover - icon is cosmetic
                LOG.debug("window icon could not be applied", exc_info=True)

    def _build_ui(self) -> None:
        self._build_sidebar()

        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)

        self._build_header(main)

        host = ctk.CTkFrame(main, fg_color="transparent")
        host.grid(row=1, column=0, sticky="nsew", padx=26, pady=(0, 22))
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)

        self.dashboard = DashboardView(host, self)
        self.dashboard.grid(row=0, column=0, sticky="nsew")
        self.settings_view = SettingsView(host, self)
        self.settings_view.grid(row=0, column=0, sticky="nsew")
        self.settings_view.grid_remove()
        self._host = host

        self._update_header()
        self._update_sidebar_status()
        self._nav_buttons["control"].set_selected(True)
        self.dashboard.refresh()

    # ---------------------------------------------------------------- sidebar
    def _build_sidebar(self) -> None:
        ui = self.ui
        sidebar = ctk.CTkFrame(self, width=216, fg_color=ui.pair("surface"), corner_radius=0)
        sidebar.grid(row=0, column=0, sticky="ns")
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(3, weight=1)
        self._sidebar = sidebar

        brand = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=22, pady=(24, 30))
        ctk.CTkLabel(
            brand,
            text="",
            image=ui.icon("logo", 26, ui.pair("accent")),
            width=30,
        ).pack(side="left", padx=(0, 10))
        brand_text = ctk.CTkFrame(brand, fg_color="transparent")
        brand_text.pack(side="left")
        ctk.CTkLabel(
            brand_text,
            text=ui.t("app.title"),
            font=ui.theme.font(17, "bold"),
            text_color=ui.pair("text"),
            anchor="w",
        ).pack(anchor="w")
        self._tagline = ctk.CTkLabel(
            brand_text,
            text=ui.t("app.tagline"),
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_faint"),
            anchor="w",
        )
        self._tagline.pack(anchor="w")

        nav = ctk.CTkFrame(sidebar, fg_color="transparent")
        nav.grid(row=1, column=0, sticky="ew", padx=12)
        self._nav_buttons: dict[str, _NavButton] = {}
        for name, icon, key in (
            ("control", "power", "nav.control"),
            ("settings", "sliders", "nav.settings"),
        ):
            button = _NavButton(nav, ui, icon, key, command=lambda name=name: self.show_view(name))
            button.pack(fill="x", pady=2)
            self._nav_buttons[name] = button

        footer = ctk.CTkFrame(sidebar, fg_color="transparent")
        footer.grid(row=4, column=0, sticky="ew", padx=22, pady=(0, 20))
        status = ctk.CTkFrame(footer, fg_color="transparent")
        status.pack(anchor="w")
        self._sidebar_dot = ctk.CTkLabel(
            status,
            text="",
            image=ui.icon("dot", 12, ui.pair("text_faint")),
            width=14,
        )
        self._sidebar_dot.pack(side="left", padx=(0, 8))
        self._sidebar_status = ctk.CTkLabel(
            status,
            text=ui.t("status.idle"),
            font=ui.theme.font(SIZE_TINY, "bold"),
            text_color=ui.pair("text_muted"),
        )
        self._sidebar_status.pack(side="left")

        self._version_label = ctk.CTkLabel(
            footer,
            text=ui.t("app.version_label", version=self.VERSION),
            font=ui.theme.font(SIZE_TINY, mono=True),
            text_color=ui.pair("text_faint"),
            anchor="w",
        )
        self._version_label.pack(anchor="w", pady=(10, 0))

    # ----------------------------------------------------------------- header
    def _build_header(self, parent) -> None:
        ui = self.ui
        header = ctk.CTkFrame(parent, fg_color="transparent", height=84)
        header.grid(row=0, column=0, sticky="ew", padx=26, pady=(18, 10))
        header.grid_columnconfigure(0, weight=1)
        header.grid_propagate(False)

        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.grid(row=0, column=0, sticky="w")
        self._page_title = ctk.CTkLabel(
            titles,
            text="",
            font=ui.theme.font(24, "bold"),
            text_color=ui.pair("text"),
            anchor="w",
        )
        self._page_title.pack(anchor="w")
        self._page_subtitle = ctk.CTkLabel(
            titles,
            text="",
            font=ui.theme.font(SIZE_SMALL),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        self._page_subtitle.pack(anchor="w", pady=(2, 0))

        controls = ctk.CTkFrame(header, fg_color="transparent")
        controls.grid(row=0, column=1, sticky="e")

        self._language_control = ctk.CTkSegmentedButton(
            controls,
            values=["EN", "RU"],
            width=96,
            height=32,
            corner_radius=9,
            font=ui.theme.font(SIZE_TINY, "bold"),
            fg_color=ui.pair("surface"),
            selected_color=ui.pair("accent"),
            selected_hover_color=ui.pair("accent_hover"),
            unselected_color=ui.pair("surface"),
            unselected_hover_color=ui.pair("surface_alt"),
            text_color=ui.pair("text"),
            command=lambda value: self.set_language(value.lower()),
        )
        self._language_control.set(self.settings.language.upper())
        self._language_control.pack(side="left", padx=(0, 8))

        self._theme_button = IconButton(
            controls,
            ui,
            "contrast",
            command=self.toggle_theme,
            size=18,
            button_size=34,
            tooltip=lambda: ui.t(
                "theme.toggle_light" if self.settings.theme == "dark" else "theme.toggle_dark"
            ),
        )
        self._theme_button.pack(side="left", padx=(0, 8))

    # -------------------------------------------------------------- navigation
    def show_view(self, name: str) -> None:
        if name == self._view_name:
            return
        if name == "settings":
            self.dashboard.grid_remove()
            self.settings_view.grid()
            self.settings_view.refresh()
        else:
            self.settings_view.grid_remove()
            self.dashboard.grid()
            self.dashboard.refresh()
        self._view_name = name
        for key, button in self._nav_buttons.items():
            button.set_selected(key == name)
        self._update_header()

    def _update_header(self) -> None:
        if self._view_name == "settings":
            title = self.ui.t("settings.title")
            subtitle = self.ui.t("settings.subtitle")
        else:
            title = self.ui.t("nav.control")
            subtitle = self.ui.t("app.tagline")
        self._page_title.configure(text=title)
        self._page_subtitle.configure(text=subtitle)

    def _update_sidebar_status(self) -> None:
        active = self.controller.is_active
        if getattr(self, "_sidebar_active", None) == active:
            return
        self._sidebar_active = active
        color = self.ui.pair("success") if active else self.ui.pair("text_faint")
        self._sidebar_dot.configure(image=self.ui.icon("dot", 12, color))
        self._sidebar_status.configure(
            text=self.ui.t("status.active" if active else "status.idle"),
            text_color=self.ui.pair("success") if active else self.ui.pair("text_muted"),
        )

    # ----------------------------------------------------------- controller ops
    def toggle_session(self) -> None:
        if self.controller.is_active:
            self.controller.stop("manual")
        else:
            self.controller.start()
        self._refresh_views()

    def set_mode(self, mode: str) -> None:
        self.settings.mode = Mode.coerce(mode).value
        self.controller.set_mode(Mode.coerce(mode))
        self._save()
        self._refresh_views()

    def apply_settings(self) -> None:
        """Re-apply mutable settings to the running controller."""
        self.controller.apply_settings(self.settings)

    def set_keepalive_enabled(self, enabled: bool) -> None:
        self.settings.keepalive_enabled = bool(enabled)
        self.apply_settings()
        self._save()
        self._refresh_views()

    def set_keepalive_bytes(self, patterns: list[str]) -> None:
        self.settings.keepalive_bytes = list(patterns)
        self.controller.set_keepalive_bytes(self.settings.keepalive_bytes)
        self._save()
        self._refresh_views()
        self.show_toast(self.ui.t("keepalive.saved"), "success")

    def set_auto_enabled(self, enabled: bool) -> None:
        self.settings.auto_shutdown_enabled = bool(enabled)
        self.apply_settings()
        self._save()
        self._refresh_views()

    def set_auto_seconds(self, raw: str) -> None:
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            value = 0
        if not 1 <= value <= 3600:
            self.show_toast(self.ui.t("auto.invalid"), "warning")
            self._refresh_views()
            return
        self.settings.auto_shutdown_seconds = value
        self.apply_settings()
        self._save()
        self._refresh_views()

    # --------------------------------------------------------------- hotkeys
    def _bind_hotkeys(self) -> None:
        self._hotkeys = HotkeyEngine(on_trigger=self._on_hotkey)
        self._hotkeys.set_combo(self.settings.hotkey)
        self._hotkeys.set_strict(self.settings.strict_hotkey)
        self._hotkeys.set_enabled(self.settings.hotkey_enabled)
        self.after(350, self._start_hotkeys)

    def _start_hotkeys(self) -> None:
        if not self._hotkeys.start():
            self.show_toast(
                self.ui.t("hotkey.unavailable", error=self._hotkeys.last_error or ""),
                "warning",
            )

    def _on_hotkey(self) -> None:
        # Called from the pynput listener thread — bounce to the UI thread.
        self.post(self._toggle_from_hotkey)

    def _toggle_from_hotkey(self) -> None:
        if self._modal_open:
            return
        self.toggle_session()

    def hotkey_tokens(self) -> list[str]:
        parsed = parse_combo(self.settings.hotkey or "")
        return ordered_tokens(parsed) if parsed else []

    def set_hotkey(self, combo: str) -> None:
        self.settings.hotkey = canonical(parse_combo(combo))
        self._hotkeys.set_combo(self.settings.hotkey)
        self._save()
        tokens = self.hotkey_tokens()
        self.show_toast(
            self.ui.t("hotkey.set", combo=self.ui.i18n.format_combo(tokens)) if tokens else self.ui.t("hotkey.cleared"),
            "success",
        )
        self._refresh_views()

    def reset_hotkey(self) -> None:
        self.settings.hotkey = ""
        self._hotkeys.set_combo(None)
        self._save()
        self.show_toast(self.ui.t("hotkey.cleared"), "info")
        self._refresh_views()

    def set_hotkey_enabled(self, enabled: bool) -> None:
        self.settings.hotkey_enabled = bool(enabled)
        self._hotkeys.set_enabled(bool(enabled))
        self._save()
        self._refresh_views()

    def set_strict_hotkey(self, strict: bool) -> None:
        self.settings.strict_hotkey = bool(strict)
        self._hotkeys.set_strict(bool(strict))
        self._save()
        self._refresh_views()

    def open_hotkey_dialog(self) -> None:
        self._with_modal(self._show_hotkey_dialog)

    def _show_hotkey_dialog(self) -> None:
        tokens = self.hotkey_tokens()
        dialog = HotkeyDialog(self, self, tokens, on_saved=self.set_hotkey)
        self.wait_window(dialog)

    # ------------------------------------------------------------- keep-alive
    def open_keepalive_dialog(self) -> None:
        self._with_modal(self._show_keepalive_dialog)

    def _show_keepalive_dialog(self) -> None:
        dialog = KeepAliveDialog(
            self,
            self,
            list(self.settings.keepalive_bytes),
            on_saved=self.set_keepalive_bytes,
        )
        self.wait_window(dialog)

    def _with_modal(self, opener: Callable[[], None]) -> None:
        """Run a modal dialog with global hotkeys temporarily muted."""
        self._modal_open = True
        was_enabled = self.settings.hotkey_enabled
        self._hotkeys.set_enabled(False)
        try:
            opener()
        finally:
            self._modal_open = False
            self._hotkeys.set_enabled(was_enabled)
            self._refresh_views()

    # ----------------------------------------------------------------- window
    def _apply_topmost(self, enabled: bool) -> None:
        try:
            self.attributes("-topmost", bool(enabled))
        except Exception:  # pragma: no cover
            LOG.debug("topmost attribute failed", exc_info=True)

    def set_topmost(self, enabled: bool) -> None:
        self.settings.always_on_top = bool(enabled)
        self._apply_topmost(enabled)
        self._save()
        self._refresh_views()

    # ------------------------------------------------------------------ audio
    def preview_sound(self, kind: str) -> None:
        _enabled, raw = self.settings.sound_for(kind)
        if raw and Path(raw).is_file():
            self._audio.play(raw)
            return
        if raw:
            self.show_toast(self.ui.t("sounds.not_found", path=raw), "warning")
            return
        self._audio.play_default(kind)

    def set_sound_enabled(self, kind: str, enabled: bool) -> None:
        if kind == "activation":
            self.settings.sound_activation_enabled = bool(enabled)
        else:
            self.settings.sound_deactivation_enabled = bool(enabled)
        self._save()
        self._refresh_views()

    def set_sound_path(self, kind: str, path: str) -> None:
        if kind == "activation":
            self.settings.sound_activation_path = path
        else:
            self.settings.sound_deactivation_path = path
        self._save()
        self._refresh_views()

    def reset_sound(self, kind: str) -> None:
        default = default_activation_sound() if kind == "activation" else default_deactivation_sound()
        self.set_sound_path(kind, default)
        self.show_toast(self.ui.t("sounds.reset"), "info")

    # -------------------------------------------------------------- appearance
    def set_language(self, code: str) -> None:
        if not self._i18n.set_language(code):
            return
        self.settings.language = code
        self._save()
        self._retranslate()

    def set_theme(self, mode: str) -> None:
        mode = "light" if mode == "light" else "dark"
        if mode == self.settings.theme:
            return
        self.settings.theme = mode
        self._theme.set_mode(mode)
        ctk.set_appearance_mode(mode)
        self._save()
        self._refresh_views()

    def toggle_theme(self) -> None:
        self.set_theme("light" if self.settings.theme == "dark" else "dark")

    def _retranslate(self) -> None:
        ui = self.ui
        self._tagline.configure(text=ui.t("app.tagline"))
        self._version_label.configure(text=ui.t("app.version_label", version=self.VERSION))
        self._language_control.set(self.settings.language.upper())
        for button in self._nav_buttons.values():
            button.retranslate()
        self._update_header()
        self._sidebar_active = None
        self._update_sidebar_status()
        self.dashboard.retranslate()
        self.settings_view.retranslate()

    # ------------------------------------------------------------------ events
    def _on_controller_event(self, event: tuple[str, dict[str, Any]]) -> None:
        kind, payload = event
        if kind == "activated":
            mode_key = payload.get("mode", "freeze")
            self.show_toast(
                self.ui.t("toast.activated", mode=self.ui.t(f"mode.{mode_key}")), "success"
            )
        elif kind == "deactivated" and payload.get("reason") != "auto":
            self.show_toast(self.ui.t("toast.deactivated"), "info")
        elif kind == "auto_stopped":
            self.show_toast(self.ui.t("toast.auto_stopped"), "warning")
        elif kind == "error":
            self.show_toast(
                self.ui.t("error.network", error=payload.get("error", "")), "error"
            )
        self._refresh_views()

    def _refresh_views(self) -> None:
        try:
            self.dashboard.refresh()
            if self._view_name == "settings":
                self.settings_view.refresh()
            self._update_sidebar_status()
        except Exception:  # pragma: no cover - a rendering glitch must not kill the app
            LOG.exception("view refresh failed")

    def show_toast(self, text: str, kind: str = "info") -> None:
        if not text:
            return
        try:
            Toast(self, self.ui, text, kind)
        except Exception:  # pragma: no cover - toasts are cosmetic
            LOG.exception("toast failed")

    # ------------------------------------------------------------------- loop
    def post(self, callback: Callable[[], None]) -> None:
        """Thread-safe: schedule ``callback`` on the Tk thread."""
        self._actions.put(callback)

    def _drain_actions(self) -> None:
        while True:
            try:
                callback = self._actions.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception:  # pragma: no cover - keep the pump alive
                LOG.exception("queued action failed")
        self.after(20, self._drain_actions)

    def _tick(self) -> None:
        try:
            self.controller.tick()
            if self._view_name == "control":
                self.dashboard.refresh()
            self._update_sidebar_status()
        except Exception:  # pragma: no cover
            LOG.exception("tick failed")
        self.after(250, self._tick)

    # ---------------------------------------------------------------- persist
    def _save(self) -> None:
        if not self._config.save(self.settings):
            self.show_toast(
                self.ui.t("error.config", error=self._config.last_error or ""), "error"
            )

    def _on_close(self) -> None:
        try:
            if self.controller.is_active:
                self.controller.stop("shutdown")
            self._hotkeys.stop()
            if self.state() == "normal":
                self.settings.window_geometry = self.geometry()
            self._save()
        finally:
            self._audio.stop_all()
            self.destroy()
