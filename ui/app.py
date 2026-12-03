"""GhostWire application shell: compact panel, mini mode and service wiring."""

from __future__ import annotations

import logging
import queue
import re
import time
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk

from audio import AudioService
from config import ConfigManager, default_activation_sound, default_deactivation_sound
from core.controller import Controller
from core.models import Mode
from core.network import create_network_module
from core.network.process_module import ProcessUdpNetworkModule
from core.platform import is_admin, relaunch_as_admin
from hotkeys.listener import HotkeyEngine
from hotkeys.model import canonical, ordered_tokens, parse_combo
from locales import I18n, LOCALES_DIR
from ui.dialogs import HotkeyDialog, KeepAliveDialog
from ui.icons import IconManager
from ui.theme import SIZE_DISPLAY, SIZE_SMALL, SIZE_TINY, Theme
from ui.views import DashboardView, SettingsView
from ui.widgets import IconButton, Toast, Ui, add_tooltip

LOG = logging.getLogger(__name__)

__all__ = ["GhostWireApp"]

WINDOW_WIDTH = 460
DEFAULT_HEIGHT = 520
MIN_HEIGHT = 505
MINI_HEIGHT = 78

_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$")


class GhostWireApp(ctk.CTk):
    VERSION = "1.1.0"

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
        self._network = self._make_network()
        self._controller = Controller(
            self.settings,
            self._network,
            self._audio,
            emit=self._on_controller_event,
        )
        self._actions: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._modal_open = False
        self._view_name = "control"
        self._mini = False
        self._saved_geometry = ""
        self._probe_at = 0.0
        self._probe_pids: set[int] = set()
        self._probe_ports: set[int] = set()

        self._configure_window()
        self._build_ui()
        self._bind_hotkeys()
        self._apply_topmost(self.settings.always_on_top)

        self.after(20, self._drain_actions)
        self.after(120, self._tick)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------- services
    def _make_network(self):
        return create_network_module(
            self.settings.network_module,
            self.settings.process_names(),
        )

    @property
    def controller(self) -> Controller:
        return self._controller

    @property
    def hotkey_engine(self) -> HotkeyEngine:
        return self._hotkeys

    # ----------------------------------------------------------------- window
    def _configure_window(self) -> None:
        self.title("GhostWire")
        geometry = self.settings.window_geometry or f"{WINDOW_WIDTH}x{DEFAULT_HEIGHT}"
        match = _GEOMETRY_RE.match(geometry)
        if match and int(match.group(1)) == WINDOW_WIDTH:
            height = max(MIN_HEIGHT, min(1000, int(match.group(2))))
            geometry = f"{WINDOW_WIDTH}x{height}{match.group(3)}{match.group(4)}"
        else:
            geometry = f"{WINDOW_WIDTH}x{DEFAULT_HEIGHT}"
        self.geometry(geometry)
        self.minsize(WINDOW_WIDTH, MIN_HEIGHT)
        self.resizable(False, True)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
        if icon_path.is_file():
            try:
                self.iconbitmap(str(icon_path))
            except Exception:  # pragma: no cover - icon is cosmetic
                LOG.debug("window icon could not be applied", exc_info=True)

    def _build_ui(self) -> None:
        self._build_header()

        host = ctk.CTkFrame(self, fg_color="transparent")
        host.grid(row=1, column=0, sticky="nsew", padx=14, pady=(4, 12))
        host.grid_columnconfigure(0, weight=1)
        host.grid_rowconfigure(0, weight=1)
        self._host = host

        self.dashboard = DashboardView(host, self)
        self.dashboard.grid(row=0, column=0, sticky="nsew")
        self.settings_view = SettingsView(host, self)
        self.settings_view.grid(row=0, column=0, sticky="nsew")
        self.settings_view.grid_remove()

        self._build_mini_bar()
        self._update_nav_button()

    def _build_header(self) -> None:
        ui = self.ui
        header = ctk.CTkFrame(self, fg_color="transparent", height=48)
        header.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 2))
        header.grid_columnconfigure(1, weight=1)
        header.grid_propagate(False)
        self._header = header

        self.brand_chip = IconButton(
            header,
            ui,
            "logo",
            button_size=28,
            tint=ui.pair("accent"),
            command=lambda: self.show_view("control"),
            tooltip=lambda: ui.t("app.title"),
        )
        self.brand_chip.configure(fg_color=ui.pair("accent_soft"), hover_color=ui.pair("accent_soft"))
        self.brand_chip.grid(row=0, column=0, sticky="w")

        self.brand_label = ctk.CTkLabel(
            header,
            text="GhostWire",
            font=ui.theme.font(15, "bold", display=True),
            text_color=ui.pair("text"),
            anchor="w",
        )
        self.brand_label.grid(row=0, column=1, sticky="w", padx=(8, 0))

        actions = ctk.CTkFrame(header, fg_color="transparent")
        actions.grid(row=0, column=2, sticky="e")
        self.mini_button = IconButton(
            actions,
            ui,
            "chevron-down",
            button_size=28,
            command=lambda: self.set_mini(True),
            tooltip=lambda: ui.t("header.mini"),
        )
        self.mini_button.pack(side="left", padx=(0, 1))
        self.theme_button = IconButton(
            actions,
            ui,
            "contrast",
            button_size=28,
            command=self.toggle_theme,
            tooltip=lambda: ui.t(
                "theme.toggle_light" if self.settings.theme == "dark" else "theme.toggle_dark"
            ),
        )
        self.theme_button.pack(side="left", padx=(0, 1))
        self.nav_button = IconButton(
            actions,
            ui,
            "sliders",
            button_size=28,
            command=self._toggle_view,
        )
        self.nav_button.pack(side="left")
        add_tooltip(
            self.nav_button,
            ui,
            lambda: ui.t("header.back" if self._view_name == "settings" else "header.settings"),
        )

    def _build_mini_bar(self) -> None:
        ui = self.ui
        bar = ctk.CTkFrame(self, fg_color="transparent", height=MINI_HEIGHT - 16)
        bar.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=12, pady=8)
        bar.grid_columnconfigure(3, weight=1)
        bar.grid_rowconfigure(0, weight=1)
        bar.grid_propagate(False)
        self._mini_bar = bar

        self._mini_dot = ctk.CTkLabel(
            bar, text="", image=ui.icon("dot", 11, ui.pair("text_faint")), width=13
        )
        self._mini_dot.grid(row=0, column=0, sticky="w")
        self._mini_status = ctk.CTkLabel(
            bar,
            text="",
            font=ui.theme.font(SIZE_DISPLAY - 10, "bold", display=True),
            text_color=ui.pair("text"),
            anchor="w",
        )
        self._mini_status.grid(row=0, column=1, sticky="w", padx=(7, 8))
        self._mini_mode = ctk.CTkLabel(
            bar,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.pair("text_muted"),
            anchor="w",
        )
        self._mini_mode.grid(row=0, column=2, sticky="w")

        self._mini_timer = ctk.CTkLabel(
            bar,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.pair("text_muted"),
            anchor="e",
        )
        self._mini_timer.grid(row=0, column=3, sticky="e", padx=(6, 10))

        self._mini_button = ctk.CTkButton(
            bar,
            text="",
            width=96,
            height=32,
            corner_radius=9,
            font=ui.theme.font(SIZE_SMALL, "bold", display=True),
            command=self.toggle_session,
        )
        self._mini_button.grid(row=0, column=4, sticky="e")
        self._mini_expand = IconButton(
            bar,
            ui,
            "chevron-up",
            button_size=28,
            command=lambda: self.set_mini(False),
            tooltip=lambda: ui.t("header.expand"),
        )
        self._mini_expand.grid(row=0, column=5, sticky="e", padx=(4, 0))
        bar.grid_remove()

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
        self._update_nav_button()
        self.dashboard.refresh()

    def _toggle_view(self) -> None:
        self.show_view("control" if self._view_name == "settings" else "settings")

    def _update_nav_button(self) -> None:
        if self._view_name == "settings":
            self.nav_button.set_icon("chevron-left", self.ui.pair("text"))
        else:
            self.nav_button.set_icon("sliders", self.ui.pair("text_muted"))
        self.nav_button.configure(command=lambda: self.show_view("control" if self._view_name == "settings" else "settings"))

    # ------------------------------------------------------------------- mini
    def set_mini(self, mini: bool) -> None:
        if mini == self._mini:
            return
        geometry = self.geometry()
        match = _GEOMETRY_RE.match(geometry)
        x = int(match.group(3)) if match else 0
        y = int(match.group(4)) if match else 0

        self._mini = mini
        if mini:
            self._saved_geometry = geometry
            self._header.grid_remove()
            self._host.grid_remove()
            self._mini_bar.grid()
            self.minsize(WINDOW_WIDTH, MINI_HEIGHT)
            self.resizable(False, False)
            self.geometry(f"{WINDOW_WIDTH}x{MINI_HEIGHT}+{x}+{y}")
            self.mini_button.configure(image=self.ui.icon("chevron-up", 16, self.ui.pair("text_muted")))
            self._refresh_mini()
        else:
            self._mini_bar.grid_remove()
            self._header.grid()
            self._host.grid()
            self.minsize(WINDOW_WIDTH, MIN_HEIGHT)
            self.resizable(False, True)
            restore = self._saved_geometry or f"{WINDOW_WIDTH}x{DEFAULT_HEIGHT}"
            match = _GEOMETRY_RE.match(restore)
            if match:
                self.geometry(f"{match.group(1)}x{match.group(2)}+{x}+{y}")
            else:
                self.geometry(f"{WINDOW_WIDTH}x{DEFAULT_HEIGHT}+{x}+{y}")
            self.mini_button.configure(image=self.ui.icon("chevron-down", 16, self.ui.pair("text_muted")))
            self.dashboard.refresh()

    def _refresh_mini(self) -> None:
        ui = self.ui
        active = self.controller.is_active
        color = ui.pair("success") if active else ui.pair("text_muted")
        self._mini_dot.configure(image=ui.icon("dot", 11, color))
        self._mini_status.configure(
            text=ui.t("status.active" if active else "status.idle"), text_color=color
        )
        self._mini_mode.configure(text=ui.t(f"mode.{self.controller.mode.value}"))
        remaining = self.controller.remaining_seconds() if active else None
        if remaining is not None and self.settings.auto_shutdown_enabled:
            self._mini_timer.configure(text=_clock(remaining))
        else:
            self._mini_timer.configure(text="")
        if active:
            self._mini_button.configure(
                text=ui.t("action.stop"),
                fg_color=ui.pair("danger"),
                hover_color=ui.pair("danger_hover"),
                text_color=("#FFFFFF", "#1A0B10"),
            )
        else:
            self._mini_button.configure(
                text=ui.t("action.start"),
                fg_color=ui.pair("accent"),
                hover_color=ui.pair("accent_hover"),
                text_color=("#FFFFFF", "#07110D"),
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

    # ------------------------------------------------------------------ network
    def set_network_module(self, key: str) -> None:
        key = "null" if key == "null" else "process"
        if key == self.settings.network_module:
            return
        self.settings.network_module = key
        self._rebuild_network()
        self._save()
        self._refresh_views()

    def set_network_process(self, value: str) -> None:
        value = (value or "").strip()
        if not value:
            self.show_toast(self.ui.t("settings.process_required"), "warning")
            self._refresh_views()
            return
        if value == self.settings.network_process:
            return
        self.settings.network_process = value
        self._rebuild_network()
        self._save()
        self._refresh_views()
        self.show_toast(self.ui.t("settings.saved"), "success")

    def _rebuild_network(self) -> None:
        if self.controller.is_active:
            self.controller.stop("module_change")
        self.controller.replace_network(self._make_network())
        self._probe_at = 0.0
        self._probe_pids = set()
        self._probe_ports = set()

    def is_elevated(self) -> bool:
        return is_admin()

    def _probe(self) -> tuple[set[int], set[int]]:
        module = self.controller.network
        now = time.monotonic()
        if now - self._probe_at < 2.0:
            return self._probe_pids, self._probe_ports
        self._probe_at = now
        if isinstance(module, ProcessUdpNetworkModule):
            try:
                self._probe_pids, self._probe_ports = module.probe()
            except Exception:  # noqa: BLE001 - endpoint table read
                LOG.debug("process probe failed", exc_info=True)
                self._probe_pids, self._probe_ports = set(), set()
        else:
            self._probe_pids, self._probe_ports = set(), set()
        return self._probe_pids, self._probe_ports

    def network_state(self) -> dict[str, Any]:
        ui = self.ui
        module = self.controller.network
        if not isinstance(module, ProcessUdpNetworkModule):
            return {"text": ui.t("network.simulation"), "kind": "muted", "elevate": False}
        if not is_admin():
            return {"text": ui.t("network.admin_required"), "kind": "warning", "elevate": True}

        pids, ports = self._probe()
        primary = module.process_names[0] if module.process_names else self.settings.network_process
        if not pids:
            return {
                "text": ui.t("network.process_missing", process=primary),
                "kind": "warning",
                "elevate": False,
            }
        if not ports:
            return {"text": ui.t("network.waiting_match"), "kind": "muted", "elevate": False}
        return {
            "text": ui.t("network.ready", process=primary, count=len(ports)),
            "kind": "ok",
            "elevate": False,
        }

    def request_elevation(self) -> None:
        if is_admin():
            self.show_toast(self.ui.t("settings.admin_yes"), "info")
            return
        if relaunch_as_admin():
            self._save()
            try:
                if self.controller.is_active:
                    self.controller.stop("elevate")
                self._hotkeys.stop()
            finally:
                self.destroy()
            return
        self.show_toast(self.ui.t("error.elevation"), "error")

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
        self.post(self._toggle_from_hotkey)

    def _toggle_from_hotkey(self) -> None:
        if self._modal_open:
            return
        self.toggle_session()

    def hotkey_tokens(self) -> list[str]:
        parsed = parse_combo(self.settings.hotkey or "")
        return ordered_tokens(parsed) if parsed else []

    def hotkey_label(self) -> str:
        tokens = self.hotkey_tokens()
        return self.ui.i18n.format_combo(tokens) if tokens else self.ui.t("hotkey.none")

    def set_hotkey(self, combo: str) -> None:
        self.settings.hotkey = canonical(parse_combo(combo))
        self._hotkeys.set_combo(self.settings.hotkey)
        self._save()
        tokens = self.hotkey_tokens()
        self.show_toast(
            self.ui.t("hotkey.set", combo=self.ui.i18n.format_combo(tokens))
            if tokens
            else self.ui.t("hotkey.cleared"),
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
        dialog = HotkeyDialog(self, self, self.hotkey_tokens(), on_saved=self.set_hotkey)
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
        self.dashboard.retranslate()
        self.settings_view.retranslate()
        self._refresh_mini()
        self._refresh_views()

    # ------------------------------------------------------------------ events
    def _on_controller_event(self, event: tuple[str, dict[str, Any]]) -> None:
        kind, payload = event
        if kind == "activated":
            self.show_toast(
                self.ui.t("toast.activated", mode=self.ui.t(f"mode.{payload.get('mode', 'freeze')}")),
                "success",
            )
        elif kind == "deactivated" and payload.get("reason") != "auto":
            self.show_toast(self.ui.t("toast.deactivated"), "info")
        elif kind == "auto_stopped":
            self.show_toast(self.ui.t("toast.auto_stopped"), "warning")
        elif kind == "error":
            self.show_toast(self._network_error_text(payload), "error")
        self._refresh_views()

    def _network_error_text(self, payload: dict[str, Any]) -> str:
        code = str(payload.get("code", "generic"))
        key = f"error.code.{code}"
        text = self.ui.i18n.t(key, error=payload.get("error", ""))
        if text == key:
            return self.ui.t("error.network", error=payload.get("error", ""))
        return text

    def _refresh_views(self) -> None:
        try:
            if self._view_name == "control":
                self.dashboard.refresh()
            else:
                self.settings_view.refresh()
            if self._mini:
                self._refresh_mini()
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
            if self._mini:
                self._refresh_mini()
            elif self._view_name == "control":
                self.dashboard.refresh()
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
            if Toast._active is not None:
                Toast._active.destroy()
            if not self._mini and self.state() == "normal":
                geometry = self.geometry()
                if _GEOMETRY_RE.match(geometry):
                    self.settings.window_geometry = geometry
            elif self._saved_geometry and _GEOMETRY_RE.match(self._saved_geometry):
                self.settings.window_geometry = self._saved_geometry
            self._save()
        finally:
            self._audio.stop_all()
            self.destroy()


def _clock(seconds: float) -> str:
    total = max(0, int(seconds + 0.999))
    return f"{total // 60:02d}:{total % 60:02d}"
