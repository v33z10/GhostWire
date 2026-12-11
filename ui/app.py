"""GhostWire application shell: compact dark panel, mini mode and services."""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk
from PIL import Image

from audio import AudioService
from config import ConfigManager, default_activation_sound, default_deactivation_sound
from config.paths import install_manifest
from core import updates
from core.controller import Controller
from core.models import Mode
from core.network import create_network_module
from core.network.process_module import ProcessUdpNetworkModule
from core.platform import is_admin, relaunch_as_admin
from hotkeys.listener import HotkeyEngine
from hotkeys.model import canonical, ordered_tokens, parse_combo
from locales import I18n, LOCALES_DIR
from ui.dialogs import AdminDialog, HotkeyDialog, ProcessPickerDialog
from ui.icons import IconManager
from ui.theme import SIZE_SMALL, SIZE_TINY, Theme
from ui.views import DashboardView, SettingsView
from ui.widgets import IconButton, Toast, Ui, add_tooltip

LOG = logging.getLogger(__name__)

__all__ = ["GhostWireApp"]

WINDOW_WIDTH = 420
DEFAULT_HEIGHT = 430
MIN_HEIGHT = 380
MINI_HEIGHT = 72

_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$")


def _clock(seconds: float) -> str:
    total = max(0, int(seconds + 0.999))
    return f"{total // 60:02d}:{total % 60:02d}"


class GhostWireApp(ctk.CTk):
    VERSION = "1.5.4"

    def __init__(self) -> None:
        self._config = ConfigManager()
        self.settings = self._config.load()
        self._theme = Theme()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        super().__init__(fg_color=self._theme.color("bg"))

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
        self._session_started = 0.0
        self._no_packet_warned = False
        self._ka_warned = False
        self._update_state = "idle"
        self._update_info = None
        self._update_path = None
        self._update_busy = False
        self._update_error = ""
        self._update_percent = 0
        self._update_apply_after_download = False
        self._updating = False

        self._configure_window()
        self._build_ui()
        self._bind_hotkeys()
        self._apply_topmost(self.settings.always_on_top)

        self.after(20, self._drain_actions)
        self.after(120, self._tick)
        self.after(120, self._fit_height)
        self.after(700, self._auto_request_admin)
        self.after(2500, self._auto_update_check)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------- services
    def _make_network(self):
        return create_network_module(self.settings.network_module, self.settings.process_names())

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
            height = max(MIN_HEIGHT, min(900, int(match.group(2))))
            geometry = f"{WINDOW_WIDTH}x{height}{match.group(3)}{match.group(4)}"
        else:
            geometry = f"{WINDOW_WIDTH}x{DEFAULT_HEIGHT}"
        self.geometry(geometry)
        self.minsize(WINDOW_WIDTH, MIN_HEIGHT)
        self.resizable(False, False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        icon_path = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
        if icon_path.is_file():
            try:
                self.iconbitmap(str(icon_path))
            except Exception:  # pragma: no cover
                LOG.debug("window icon could not be applied", exc_info=True)

    def _build_ui(self) -> None:
        self._build_header()

        host = ctk.CTkFrame(self, fg_color="transparent")
        host.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 6))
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
        header = ctk.CTkFrame(self, fg_color="transparent", height=46)
        header.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 2))
        header.grid_columnconfigure(1, weight=1)
        header.grid_propagate(False)
        self._header = header

        # Use the real application artwork in the header, not the old ghost glyph.
        brand_image = None
        icon_png = Path(__file__).resolve().parent.parent / "assets" / "app.png"
        if icon_png.is_file():
            try:
                pil_image = Image.open(icon_png).convert("RGBA")
                brand_image = ctk.CTkImage(
                    light_image=pil_image, dark_image=pil_image, size=(36, 36)
                )
            except Exception:  # pragma: no cover - broken asset must not block startup
                LOG.debug("brand icon could not be loaded", exc_info=True)
        if brand_image is not None:
            self.brand_icon = ctk.CTkButton(
                header,
                text="",
                image=brand_image,
                width=42,
                height=42,
                fg_color="transparent",
                hover_color=ui.color("surface_high"),
                corner_radius=8,
                command=lambda: self.show_view("control"),
            )
            add_tooltip(self.brand_icon, ui, lambda: ui.t("app.title"))
        else:
            self.brand_icon = IconButton(
                header,
                ui,
                "logo",
                size=34,
                button_size=42,
                tint=ui.color("accent"),
                command=lambda: self.show_view("control"),
                tooltip=lambda: ui.t("app.title"),
            )
            self.brand_icon.configure(
                fg_color="transparent",
                hover_color=ui.color("surface_high"),
            )
        self.brand_icon.grid(row=0, column=0, sticky="w", padx=(0, 7))

        brand_text = ctk.CTkFrame(header, fg_color="transparent")
        brand_text.grid(row=0, column=1, sticky="w")
        self.brand_label = ctk.CTkLabel(
            brand_text,
            text="GhostWire",
            font=ui.theme.font(16, "bold", display=True),
            text_color=ui.color("text"),
            anchor="w",
        )
        self.brand_label.pack(side="left")
        self.meta_label = ctk.CTkLabel(
            brand_text,
            text=f"v{self.VERSION} · by v33z10",
            font=ui.theme.font(13),
            text_color=ui.color("text_muted"),
            anchor="w",
        )
        self.meta_label.pack(side="left", padx=(10, 0))

        actions = ctk.CTkFrame(header, fg_color="transparent")
        actions.grid(row=0, column=2, sticky="e")
        self.mini_button = IconButton(
            actions,
            ui,
            "chevron-down",
            size=18,
            button_size=30,
            command=lambda: self.set_mini(True),
            tooltip=lambda: ui.t("header.mini"),
        )
        self.mini_button.pack(side="left", padx=(0, 1))
        self.nav_button = IconButton(
            actions,
            ui,
            "sliders",
            size=18,
            button_size=30,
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
        bar = ctk.CTkFrame(self, fg_color="transparent", height=MINI_HEIGHT - 14)
        bar.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=10, pady=7)
        bar.grid_columnconfigure(3, weight=1)
        bar.grid_rowconfigure(0, weight=1)
        bar.grid_propagate(False)
        self._mini_bar = bar

        self._mini_dot = ctk.CTkLabel(
            bar, text="", image=ui.icon("dot", 11, ui.color("text_faint")), width=13
        )
        self._mini_dot.grid(row=0, column=0, sticky="w")
        self._mini_status = ctk.CTkLabel(
            bar,
            text="",
            font=ui.theme.font(16, "bold", display=True),
            text_color=ui.color("text"),
            anchor="w",
        )
        self._mini_status.grid(row=0, column=1, sticky="w", padx=(7, 7))
        self._mini_mode = ctk.CTkLabel(
            bar,
            text="",
            font=ui.theme.font(SIZE_TINY),
            text_color=ui.color("text_muted"),
            anchor="w",
        )
        self._mini_mode.grid(row=0, column=2, sticky="w")
        self._mini_timer = ctk.CTkLabel(
            bar,
            text="",
            font=ui.theme.font(SIZE_SMALL, mono=True),
            text_color=ui.color("accent"),
            anchor="e",
        )
        self._mini_timer.grid(row=0, column=3, sticky="e", padx=(4, 8))

        self._mini_button = ctk.CTkButton(
            bar,
            text="",
            width=88,
            height=30,
            corner_radius=8,
            font=ui.theme.font(SIZE_SMALL, "bold", display=True),
            command=self.toggle_session,
        )
        self._mini_button.grid(row=0, column=4, sticky="e")
        self._mini_expand = IconButton(
            bar,
            ui,
            "chevron-up",
            size=18,
            button_size=30,
            command=lambda: self.set_mini(False),
            tooltip=lambda: ui.t("header.expand"),
        )
        self._mini_expand.grid(row=0, column=5, sticky="e", padx=(3, 0))
        bar.grid_remove()

    # ------------------------------------------------------------- navigation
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
            self.after(20, self._fit_height)
        self._view_name = name
        self._update_nav_button()

    def _toggle_view(self) -> None:
        self.show_view("control" if self._view_name == "settings" else "settings")

    def _update_nav_button(self) -> None:
        if self._view_name == "settings":
            self.nav_button.set_icon("chevron-left", self.ui.color("text"))
        else:
            self.nav_button.set_icon("sliders", self.ui.color("text_muted"))
        self.nav_button.configure(
            command=lambda: self.show_view("control" if self._view_name == "settings" else "settings")
        )

    def _fit_height(self) -> None:
        """Match the window to the dashboard content, without spare space."""
        if self._mini or self._view_name != "control":
            return
        try:
            self.update_idletasks()
            header = self._header.winfo_reqheight() + 10
            content = self.dashboard.winfo_reqheight()
            height = max(MIN_HEIGHT, min(900, header + content + 10))
            geometry = self.geometry()
            match = _GEOMETRY_RE.match(geometry)
            x, y = (int(match.group(3)), int(match.group(4))) if match else (0, 0)
            self.geometry(f"{WINDOW_WIDTH}x{height}+{x}+{y}")
        except Exception:  # pragma: no cover
            LOG.debug("height fit failed", exc_info=True)

    # ------------------------------------------------------------------- mini
    def set_mini(self, mini: bool) -> None:
        if mini == self._mini:
            return
        geometry = self.geometry()
        match = _GEOMETRY_RE.match(geometry)
        x, y = (int(match.group(3)), int(match.group(4))) if match else (0, 0)

        self._mini = mini
        if mini:
            self._saved_geometry = geometry
            self._header.grid_remove()
            self._host.grid_remove()
            self._mini_bar.grid()
            self.minsize(WINDOW_WIDTH, MINI_HEIGHT)
            self.geometry(f"{WINDOW_WIDTH}x{MINI_HEIGHT}+{x}+{y}")
            self._refresh_mini()
        else:
            self._mini_bar.grid_remove()
            self._header.grid()
            self._host.grid()
            self.minsize(WINDOW_WIDTH, MIN_HEIGHT)
            restore = self._saved_geometry or f"{WINDOW_WIDTH}x{DEFAULT_HEIGHT}"
            match = _GEOMETRY_RE.match(restore)
            if match:
                self.geometry(f"{match.group(1)}x{match.group(2)}+{x}+{y}")
            else:
                self.geometry(f"{WINDOW_WIDTH}x{DEFAULT_HEIGHT}+{x}+{y}")
            self.after(20, self._fit_height)
            self.dashboard.refresh()

    def _refresh_mini(self) -> None:
        ui = self.ui
        active = self.controller.is_active
        color = ui.color("success") if active else ui.color("text_muted")
        self._mini_dot.configure(image=ui.icon("dot", 11, color))
        self._mini_status.configure(
            text=ui.t("status.active" if active else "status.idle"), text_color=color
        )
        self._mini_mode.configure(text=ui.t(f"mode.{self.controller.mode.value}"))
        remaining = self.controller.remaining_seconds() if active else None
        self._mini_timer.configure(
            text=_clock(remaining)
            if remaining is not None and self.settings.auto_shutdown_enabled
            else ""
        )
        if active:
            self._mini_button.configure(
                text=ui.t("action.stop"),
                fg_color=ui.color("danger"),
                hover_color=ui.color("danger_hover"),
                text_color="#FFFFFF",
            )
        else:
            self._mini_button.configure(
                text=ui.t("action.start"),
                fg_color=ui.color("accent"),
                hover_color=ui.color("accent_hover"),
                text_color=ui.color("accent_text"),
            )

    # ---------------------------------------------------------- controller ops
    def toggle_session(self) -> None:
        if self.controller.is_active:
            self.controller.stop("manual")
            self._refresh_views()
            return
        network = self.controller.network
        if isinstance(network, ProcessUdpNetworkModule) and not is_admin():
            self._show_admin_dialog()
            return
        if self.controller.start():
            self._session_started = time.monotonic()
            self._no_packet_warned = False
            self._ka_warned = False
        self._refresh_views()

    def _show_admin_dialog(self) -> None:
        self._with_modal(lambda: self.wait_window(AdminDialog(self, self)))

    def set_mode(self, mode: str) -> None:
        self.settings.mode = Mode.coerce(mode).value
        self.controller.set_mode(Mode.coerce(mode))
        self._save()
        self._refresh_views()
        self._warn_keepalive()

    def _warn_keepalive(self) -> None:
        if not self.settings.keepalive_enabled:
            return
        if self.settings.keepalive_size >= 1000:
            self.show_toast(self.ui.t("keepalive.too_large"), "warning")
        elif self.settings.mode == "teleport" and self.settings.keepalive_size > 200:
            self.show_toast(self.ui.t("keepalive.teleport_weak"), "warning")
        elif self.settings.mode == "freeze" and self.settings.keepalive_size > 80:
            self.show_toast(self.ui.t("keepalive.freeze_weak"), "warning")

    def apply_settings(self) -> None:
        self.controller.apply_settings(self.settings)

    def set_keepalive_enabled(self, enabled: bool) -> None:
        self.settings.keepalive_enabled = bool(enabled)
        self.apply_settings()
        self._save()
        self._refresh_views()
        self._warn_keepalive()

    def set_keepalive_size(self, raw: str | int) -> None:
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            value = 0
        if not 1 <= value <= 9999:
            self.show_toast(self.ui.t("keepalive.invalid"), "warning")
            self._refresh_views()
            return
        if value == self.settings.keepalive_size:
            self._refresh_views()
            return
        self.settings.keepalive_size = value
        self.controller.set_keepalive_size(value)
        self._save()
        self._refresh_views()
        self._warn_keepalive()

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
        if value == self.settings.auto_shutdown_seconds:
            self._refresh_views()
            return
        self.settings.auto_shutdown_seconds = value
        self.apply_settings()
        self._save()
        self._refresh_views()

    # ----------------------------------------------------------------- network
    def set_network_module(self, key: str) -> None:
        key = "null" if key == "null" else "process"
        if key == self.settings.network_module:
            return
        if not self._rebuild_network(create_network_module(key, self.settings.process_names())):
            self._refresh_views()
            return
        self.settings.network_module = key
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
        if not self._rebuild_network(create_network_module(self.settings.network_module, value)):
            self._refresh_views()
            return
        self.settings.network_process = value
        self._save()
        self._refresh_views()
        self.show_toast(self.ui.t("settings.saved"), "success")

    def open_process_picker(self) -> None:
        self._with_modal(
            lambda: self.wait_window(
                ProcessPickerDialog(self, self, on_picked=self.set_network_process)
            )
        )

    def _rebuild_network(self, network) -> bool:
        if not self.controller.replace_network(network):
            return False
        self._probe_at = 0.0
        self._probe_pids = set()
        self._probe_ports = set()
        return True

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
            except Exception:  # noqa: BLE001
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
        primary = module.active_process_name()
        if not pids:
            return {
                "text": ui.t("network.process_missing", process=primary),
                "kind": "warning",
                "elevate": False,
            }
        if not ports:
            return {"text": ui.t("network.waiting_match"), "kind": "muted", "elevate": False}
        if self.controller.is_active:
            if self.settings.keepalive_enabled:
                text = ui.t(
                    "network.holding_ka",
                    process=primary,
                    sockets=len(ports),
                    held=module.packets_held,
                    seen=module.packets_seen,
                    ka=module.keepalive_passed,
                )
            else:
                text = ui.t(
                    "network.holding",
                    process=primary,
                    sockets=len(ports),
                    held=module.packets_held,
                    seen=module.packets_seen,
                )
            return {"text": text, "kind": "ok", "elevate": False}
        return {
            "text": ui.t("network.ready", process=primary, count=len(ports)),
            "kind": "ok",
            "elevate": False,
        }

    def _auto_request_admin(self) -> None:
        """Ask for elevation on launch; only once and only for the real backend."""
        if os.environ.get("GHOSTWIRE_NO_ELEVATE"):
            return
        if is_admin() or not isinstance(self.controller.network, ProcessUdpNetworkModule):
            return
        manifest = install_manifest()
        if manifest.is_file():
            try:
                install_info = json.loads(manifest.read_text(encoding="utf-8"))
                if isinstance(install_info, dict) and install_info.get("always_admin") is False:
                    return
            except (OSError, ValueError):
                pass
        self.request_elevation(quiet=True)

    def request_elevation(self, quiet: bool = False) -> None:
        if is_admin():
            if not quiet:
                self.show_toast(self.ui.t("settings.admin_yes"), "info")
            return
        if relaunch_as_admin():
            self._save()
            self.after(150, self._exit_for_elevation)
            return
        self.show_toast(
            self.ui.t("admin.cancelled" if quiet else "error.elevation"),
            "warning" if quiet else "error",
        )

    def _exit_for_elevation(self) -> None:
        try:
            if self.controller.is_active:
                self.controller.stop("elevate")
            self._hotkeys.stop()
        finally:
            self.destroy()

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

    # -------------------------------------------------------------- language
    def set_language(self, code: str) -> None:
        if not self._i18n.set_language(code):
            return
        self.settings.language = code
        self._save()
        self._retranslate()

    def _retranslate(self) -> None:
        self.dashboard.retranslate()
        self.settings_view.retranslate()
        self._refresh_mini()
        self._refresh_views()
        self.after(20, self._fit_height)

    # ------------------------------------------------------------------ events
    def _on_controller_event(self, event: tuple[str, dict[str, Any]]) -> None:
        kind, payload = event
        if kind == "activated":
            self.show_toast(
                self.ui.t("toast.activated", mode=self.ui.t(f"mode.{payload.get('mode', 'freeze')}")),
                "success",
            )
        elif kind == "deactivated" and payload.get("reason") not in {"auto", "module"}:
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
        except Exception:  # pragma: no cover
            LOG.exception("view refresh failed")

    def show_toast(self, text: str, kind: str = "info") -> None:
        if not text:
            return
        try:
            Toast(self, self.ui, text, kind)
        except Exception:  # pragma: no cover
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
            except Exception:  # pragma: no cover
                LOG.exception("queued action failed")
        self.after(20, self._drain_actions)

    def _check_packet_flow(self) -> None:
        module = self.controller.network
        if not self.controller.is_active or not isinstance(module, ProcessUdpNetworkModule):
            return
        if not self._session_started:
            return
        if time.monotonic() - self._session_started < 3.0:
            return
        if module.packets_seen == 0 and not self._no_packet_warned:
            self._no_packet_warned = True
            self.show_toast(self.ui.t("network.no_packets"), "warning")
        if (
            self.settings.keepalive_enabled
            and module.keepalive_passed == 0
            and not self._ka_warned
        ):
            self._ka_warned = True
            self.show_toast(
                self.ui.t("network.keepalive_empty", size=self.settings.keepalive_size),
                "warning",
            )

    def _tick(self) -> None:
        try:
            self.controller.tick()
            self._check_packet_flow()
            if self._mini:
                self._refresh_mini()
            elif self._view_name == "control":
                self.dashboard.refresh()
        except Exception:  # pragma: no cover
            LOG.exception("tick failed")
        self.after(250, self._tick)

    # ---------------------------------------------------------------- updates
    def _auto_update_check(self) -> None:
        if not getattr(sys, "frozen", False):
            self._update_state = "source_only"
            self._refresh_views()
            return
        if updates.helper_path() is None:
            self._update_state = "portable"
            self._refresh_views()
            return
        if self.settings.auto_update:
            self.check_updates(manual=False)

    def check_updates(self, manual: bool = True) -> None:
        if not getattr(sys, "frozen", False):
            self._update_state = "source_only"
            self._refresh_views()
            return
        if updates.helper_path() is None:
            self._update_state = "portable"
            self._refresh_views()
            return
        if self._update_busy:
            return
        self._update_busy = True
        self._update_state = "checking"
        self._update_error = ""
        self._refresh_views()
        threading.Thread(target=self._update_worker, args=(manual,), daemon=True).start()

    def _update_worker(self, manual: bool) -> None:
        try:
            info = updates.check_for_update(self.VERSION)
        except Exception as exc:  # noqa: BLE001
            self.post(lambda error=str(exc): self._update_checked(None, error, manual))
            return
        self.post(lambda: self._update_checked(info, "", manual))

    def _update_checked(self, info, error: str, manual: bool) -> None:
        self._update_busy = False
        if error:
            self._update_state = "error"
            self._update_error = error
            self._refresh_views()
            return
        if info is None:
            LOG.info("update check: already up to date (%s)", self.VERSION)
            self._update_info = None
            self._update_state = "latest"
            self._refresh_views()
            return
        LOG.info("update available: %s", info.version)
        self._update_info = info
        self._update_path = None
        self._update_state = "available"
        self._refresh_views()
        if self.settings.auto_update:
            self._begin_download(auto_apply=False)
        elif manual:
            self.show_toast(self.ui.t("update.available", version=info.version), "info")

    def _begin_download(self, auto_apply: bool = False) -> None:
        if self._update_busy or self._update_info is None:
            return
        self._update_busy = True
        self._update_state = "downloading"
        self._update_percent = 0
        self._update_apply_after_download = auto_apply
        self._refresh_views()
        threading.Thread(
            target=self._download_worker, args=(self._update_info,), daemon=True
        ).start()

    def _download_worker(self, info) -> None:  # noqa: ANN001
        try:
            path = updates.download_update(info, progress=self._update_progress)
            updates.verify_publisher(Path(sys.executable), path)
        except Exception as exc:  # noqa: BLE001
            self.post(lambda error=str(exc): self._download_done(None, error))
            return
        self.post(lambda: self._download_done(path, ""))

    def _update_progress(self, percent: int) -> None:
        self.post(lambda: self._set_update_progress(percent))

    def _set_update_progress(self, percent: int) -> None:
        self._update_percent = max(0, min(100, int(percent)))
        self._refresh_views()

    def _download_done(self, path, error: str) -> None:  # noqa: ANN001
        self._update_busy = False
        if error:
            self._update_state = "error"
            self._update_error = error
            self._refresh_views()
            return
        LOG.info("update downloaded: %s", path)
        self._update_path = path
        self._update_state = "ready"
        self._update_percent = 100
        self._refresh_views()
        if self._update_info is not None:
            self.show_toast(
                self.ui.t("update.ready", version=self._update_info.version), "success"
            )
        if self._update_apply_after_download:
            self._update_apply_after_download = False
            self.after(400, self.restart_for_update)

    def set_auto_update(self, enabled: bool) -> None:
        self.settings.auto_update = bool(enabled)
        self._save()
        self._refresh_views()
        if enabled and self._update_state == "available":
            self._begin_download(auto_apply=False)

    def update_snapshot(self) -> dict[str, object]:
        info = self._update_info
        version = info.version if info else ""
        state = self._update_state
        texts = {
            "idle": self.ui.t("update.idle"),
            "source_only": self.ui.t("update.source_only"),
            "portable": self.ui.t("update.portable"),
            "checking": self.ui.t("update.checking"),
            "latest": self.ui.t("update.latest", version=self.VERSION),
            "available": self.ui.t("update.available", version=version),
            "downloading": self.ui.t(
                "update.downloading", version=version, percent=self._update_percent
            ),
            "ready": self.ui.t("update.ready", version=version),
            "error": self.ui.t("update.error", error=self._update_error),
        }
        action = ""
        if state == "available" and not self.settings.auto_update:
            action = "download"
        elif state == "ready":
            action = "restart"
        return {
            "state": state,
            "text": texts.get(state, texts["idle"]),
            "action": action,
            "busy": self._update_busy,
            "version": version,
        }

    def update_action(self) -> None:
        snapshot = self.update_snapshot()
        if snapshot["action"] == "download":
            self._begin_download(auto_apply=True)
        elif snapshot["action"] == "restart":
            self.restart_for_update()

    def restart_for_update(self) -> None:
        if self._update_state == "available" and self._update_path is None:
            self._begin_download(auto_apply=True)
            return
        if self._update_path is not None:
            self._apply_update(restart=True)

    def _apply_update(self, restart: bool) -> None:
        if not getattr(sys, "frozen", False) or self._update_path is None or self._update_info is None:
            self.show_toast(self.ui.t("update.helper_missing"), "error")
            return
        try:
            updates.launch_helper(self._update_path, self._update_info, restart=restart)
        except updates.UpdateError as exc:
            self.show_toast(self.ui.t("update.error", error=str(exc)), "error")
            return
        LOG.info("handing over to updater (restart=%s)", restart)
        self._updating = True
        self._on_close()

    # ---------------------------------------------------------------- persist
    def _save(self) -> None:
        if not self._config.save(self.settings):
            self.show_toast(
                self.ui.t("error.config", error=self._config.last_error or ""), "error"
            )

    def _on_close(self) -> None:
        try:
            if (
                not self._updating
                and self._update_path is not None
                and self._update_info is not None
                and self._update_state == "ready"
            ):
                try:
                    updates.launch_helper(self._update_path, self._update_info, restart=False)
                except updates.UpdateError as exc:
                    LOG.warning("Update was not applied: %s", exc)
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
