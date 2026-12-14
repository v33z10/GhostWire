"""GhostWire application shell: compact dark panel, mini mode and services."""

from __future__ import annotations

import json
import importlib.util
import logging
import math
import os
import queue
import re
import sys
import threading
import time
import webbrowser
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk
from PIL import Image

from audio import AudioService
from config import ConfigManager, Settings, default_activation_sound, default_deactivation_sound
from config.paths import install_manifest, log_dir
from core import updates
from core.controller import Controller
from core.install_files import installed_manifest
from core.models import Mode
from core.network import create_network_module
from core.network.packet_profile import PROFILE_SECONDS, PacketSizeProfile
from core.network.process_module import ProcessUdpNetworkModule
from core.platform import is_admin, relaunch_as_admin
from core.session_history import SessionHistory
from core.windows_shell import window_work_area
from hotkeys.listener import HotkeyEngine
from hotkeys.model import canonical, ordered_tokens, parse_combo
from core.version import AUTHOR, AUTHOR_URL, VERSION as APP_VERSION
from locales import I18n, LOCALES_DIR
from ui.dialogs import AdminDialog, HotkeyDialog, ProcessPickerDialog
from ui.dialogs.tools_dialog import HistoryDialog, MaintenanceDialog, SettingsTransferDialog
from ui.dialogs.traffic_lab import TrafficLabDialog
from ui.icons import IconManager, set_window_icon
from ui.theme import SIZE_SMALL, SIZE_TINY, Theme
from ui.views import DashboardView, SettingsView
from ui.widgets import IconButton, Toast, Ui, add_tooltip, keyboard_button

LOG = logging.getLogger(__name__)

__all__ = ["GhostWireApp"]

WINDOW_WIDTH = 420
DEFAULT_HEIGHT = 430
MIN_HEIGHT = 380
MINI_HEIGHT = 72

_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)((?:\+-|[+-])\d+)((?:\+-|[+-])\d+)$")


def _clock(seconds: float) -> str:
    total = max(0, int(seconds + 0.999))
    return f"{total // 60:02d}:{total % 60:02d}"


class GhostWireApp(ctk.CTk):
    VERSION = APP_VERSION

    def __init__(self) -> None:
        self._config = ConfigManager()
        self.settings = self._config.load()
        self._config_recovery = self._config.last_error
        self._theme = Theme()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        super().__init__(fg_color=self._theme.color("bg"))

        self._i18n = I18n(LOCALES_DIR, language=self.settings.language)
        self.ui = Ui(self._theme, IconManager(), self._i18n)

        self._audio = AudioService()
        self._network = self._make_network()
        self.history = SessionHistory()
        self._last_network_error = ""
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
        self._probe_detected = set()
        self._probing = False
        self._probe_error = False
        self._position_job = None
        self._pending_start = None
        self._profile_deadline: float | None = None
        self._profile_suggestion: PacketSizeProfile | None = None
        self._session_started = 0.0
        self._no_packet_warned = False
        self._ka_warned = False
        self._update_state = "idle"
        self._update_info = None
        self._update_path = None
        self._update_busy = False
        self._update_error = ""
        self._update_percent = 0
        self._can_install_update = False

        self._configure_window()
        self._build_ui()
        self._bind_hotkeys()
        self._apply_topmost(self.settings.always_on_top)

        self.after(20, self._drain_actions)
        self.after(120, self._tick)
        self.after(120, self._fit_height)
        self.after(180, self._keep_window_visible)
        self.after(700, self._auto_request_admin)
        self.after(2500, self._auto_update_check)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Configure>", self._schedule_position_check, add="+")
        if self._config_recovery:
            self.after(320, lambda: self.show_toast(
                self.ui.t("error.config_recovered", error=self._config_recovery), "warning"))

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
        set_window_icon(self)

    def _schedule_position_check(self, event) -> None:
        if event.widget is self:
            if self._position_job is not None:
                self.after_cancel(self._position_job)
            self._position_job = self.after(350, self._keep_window_visible)

    def _keep_window_visible(self) -> None:
        self._position_job = None
        if sys.platform != "win32" or self.state() != "normal":
            return
        x, y = self.winfo_x(), self.winfo_y()
        width, height = self.winfo_width(), self.winfo_height()
        try:
            left, top, right, bottom = window_work_area(x, y, width, height + 35)
        except OSError:
            return
        new_x = max(left, min(x, right - width))
        new_y = max(top, min(y, bottom - height - 35))
        if (new_x, new_y) != (x, y):
            self.geometry(f"+{new_x}+{new_y}")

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
            text=f"v{self.VERSION}",
            font=ui.theme.font(12),
            text_color=ui.color("text_muted"),
            anchor="w",
        )
        self.meta_label.pack(side="left", padx=(5, 0))
        self.author_link = ctk.CTkButton(
            brand_text, text=f"by {AUTHOR}", width=10, height=28, corner_radius=5,
            font=ui.theme.font(11), fg_color="transparent", text_color=ui.color("accent"),
            hover_color=ui.color("surface_high"), command=lambda: webbrowser.open(AUTHOR_URL),
        )
        self.author_link.pack(side="left", padx=(2, 0))
        keyboard_button(self.author_link, ui.color("accent"))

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
        keyboard_button(self._mini_button, ui.color("accent"))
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
            position = "".join(match.groups()[2:]) if match else "+0+0"
            self.geometry(f"{WINDOW_WIDTH}x{height}{position}")
        except Exception:  # pragma: no cover
            LOG.debug("height fit failed", exc_info=True)

    # ------------------------------------------------------------------- mini
    def set_mini(self, mini: bool) -> None:
        if mini == self._mini:
            return
        geometry = self.geometry()
        match = _GEOMETRY_RE.match(geometry)
        position = "".join(match.groups()[2:]) if match else "+0+0"

        self._mini = mini
        if mini:
            self._saved_geometry = geometry
            self._header.grid_remove()
            self._host.grid_remove()
            self._mini_bar.grid()
            self.minsize(WINDOW_WIDTH, MINI_HEIGHT)
            self.geometry(f"{WINDOW_WIDTH}x{MINI_HEIGHT}{position}")
            self._refresh_mini()
        else:
            self._mini_bar.grid_remove()
            self._header.grid()
            self._host.grid()
            self.minsize(WINDOW_WIDTH, MIN_HEIGHT)
            restore = self._saved_geometry or f"{WINDOW_WIDTH}x{DEFAULT_HEIGHT}"
            match = _GEOMETRY_RE.match(restore)
            if match:
                self.geometry(f"{match.group(1)}x{match.group(2)}{position}")
            else:
                self.geometry(f"{WINDOW_WIDTH}x{DEFAULT_HEIGHT}{position}")
            self.after(20, self._fit_height)
            self.dashboard.refresh()

    def _refresh_mini(self) -> None:
        ui = self.ui
        active = self.controller.is_active
        color = ui.color("success") if active else ui.color("text_muted")
        self._mini_dot.configure(image=ui.icon("dot", 11, color))
        simulated = active and self.controller.network.name == "null"
        status = ("status.starting" if self.is_starting else "status.simulated_short" if simulated
                  else "status.active" if active else "status.idle")
        self._mini_status.configure(text=ui.t(status), text_color=color)
        self._mini_mode.configure(text=ui.t(f"mode.{self.controller.mode.value}"))
        remaining = self.controller.remaining_seconds() if active else None
        self._mini_timer.configure(
            text=_clock(remaining)
            if remaining is not None and self.settings.auto_shutdown_enabled
            else ""
        )
        if active or self.is_starting:
            self._mini_button.configure(
                text=ui.t("common.cancel" if self.is_starting else "action.stop"),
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
        if self._profile_deadline is not None:
            self.show_toast(self.ui.t("profiler.busy"), "info")
            return
        if self.controller.is_active or self._pending_start is not None:
            self.stop_session()
            return
        network = self.controller.network
        if isinstance(network, ProcessUdpNetworkModule) and not is_admin():
            self._show_admin_dialog()
            return
        if isinstance(network, ProcessUdpNetworkModule):
            self._scan_before_start(network)
        else:
            self._start_session()

    @property
    def is_starting(self) -> bool:
        return self._pending_start is not None

    def _scan_before_start(self, module: ProcessUdpNetworkModule) -> None:
        request = object()
        self._pending_start = request
        self._refresh_views()

        def finish(snapshot, error) -> None:
            if self._pending_start is not request or self.controller.network is not module:
                return
            self._pending_start = None
            if error is not None:
                self._on_controller_event(("error", {"error": str(error), "code": getattr(error, "code", "endpoints")}))
                return
            self._start_session(lambda mode: module.activate_prepared(mode, snapshot))

        def scan() -> None:
            try:
                snapshot = module.scan()
            except Exception as exc:  # noqa: BLE001
                self.post(lambda error=exc: finish(None, error))
            else:
                self.post(lambda: finish(snapshot, None))

        threading.Thread(target=scan, name="ghostwire-start-check", daemon=True).start()

    def _start_session(self, activate: Callable[[Mode], None] | None = None) -> None:
        if self.controller.start(activate):
            self._session_started = time.monotonic()
            self._no_packet_warned = False
            self._ka_warned = False
        self._refresh_views()

    def stop_session(self, reason: str = "manual") -> None:
        self._pending_start = None
        if self.controller.is_active:
            self.controller.stop(reason)
        self._refresh_views()

    def _show_admin_dialog(self) -> None:
        self._with_modal(lambda: self.wait_window(AdminDialog(self, self)))

    def set_mode(self, mode: str) -> None:
        new_mode = Mode.coerce(mode)
        if self.controller.mode is not new_mode:
            self._profile_suggestion = None
        self.settings.mode = new_mode.value
        self.controller.set_mode(new_mode)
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
        self._profile_suggestion = None
        self.settings.keepalive_size = value
        self.controller.set_keepalive_size(value)
        self._save()
        self._refresh_views()
        self._warn_keepalive()

    @property
    def profile_seconds_left(self) -> int | None:
        if self._profile_deadline is None:
            return None
        return max(1, math.ceil(min(PROFILE_SECONDS, self._profile_deadline - time.monotonic())))

    @property
    def profile_suggestion(self) -> PacketSizeProfile | None:
        return self._profile_suggestion

    def start_packet_profile(self) -> None:
        if self._profile_deadline is not None:
            return
        if self.controller.is_active or self.is_starting:
            self.show_toast(self.ui.t("profiler.stop_first"), "info")
            return
        module = self.controller.network
        if not isinstance(module, ProcessUdpNetworkModule):
            return
        if not self.is_elevated():
            self._show_admin_dialog()
            return

        mode = self.controller.mode
        current_threshold = self.settings.keepalive_size
        self._profile_suggestion = None
        self._profile_deadline = math.inf
        self._refresh_views()

        def update_countdown(deadline: float) -> None:
            self._profile_deadline = deadline
            self._refresh_views()

        def capture_started(deadline: float) -> None:
            self.post(lambda: update_countdown(deadline))

        def capture() -> None:
            try:
                profile = module.profile_packet_size(mode, capture_started, minimum_threshold=current_threshold)
            except Exception as exc:
                self.post(lambda error=exc: self._finish_packet_profile(module, mode, current_threshold, None, error))
            else:
                self.post(lambda: self._finish_packet_profile(module, mode, current_threshold, profile))

        threading.Thread(target=capture, name="ghostwire-packet-profiler", daemon=True).start()

    def _finish_packet_profile(
        self, module: ProcessUdpNetworkModule, mode: Mode, current_threshold: int,
        profile: PacketSizeProfile | None, error: Exception | None = None
    ) -> None:
        self._profile_deadline = None
        if self.controller.network is not module or self.controller.mode is not mode:
            self.show_toast(self.ui.t("profiler.target_changed"), "info")
        elif self.settings.keepalive_size != current_threshold:
            self.show_toast(self.ui.t("profiler.threshold_changed"), "info")
        elif error is not None:
            code = getattr(error, "code", "")
            if code == "process":
                self.show_toast(self.ui.t("profiler.no_process"), "info")
            elif code == "profile_busy":
                self.show_toast(self.ui.t("profiler.stop_first"), "info")
            else:
                LOG.warning("Packet size profiling failed: %s", error)
                self.show_toast(self.ui.t("profiler.failed", error=error), "error")
        elif profile is None or profile.packet_count == 0:
            self.show_toast(self.ui.t("profiler.no_packets"), "info")
        elif profile.threshold is None:
            self.show_toast(self.ui.t("profiler.no_small_packets"), "info")
        elif profile.proposed_threshold is not None:
            self._profile_suggestion = profile
            self.show_toast(self.ui.t("profiler.kept_current", threshold=current_threshold,
                                      proposed=profile.proposed_threshold), "info")
        else:
            self._save_profile_threshold(profile, profile.threshold, profile.bypass_count)
        self._refresh_views()

    def apply_packet_profile_suggestion(self) -> None:
        profile = self._profile_suggestion
        if profile is None or profile.proposed_threshold is None or self.controller.is_active or self.is_starting:
            return
        self._save_profile_threshold(profile, profile.proposed_threshold, profile.proposed_bypass_count)
        self._refresh_views()

    def _save_profile_threshold(self, profile: PacketSizeProfile, threshold: int, bypass_count: int) -> None:
        if not self._save(replace(self.settings, keepalive_size=threshold)):
            return
        self._profile_suggestion = None
        self.controller.set_keepalive_size(threshold)
        self.dashboard.show_keepalive_size()
        message = "profiler.saved_fallback" if profile.fallback else "profiler.saved"
        self.show_toast(self.ui.t(message, threshold=threshold, count=bypass_count,
                                  total=profile.packet_count), "success")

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
        self._pending_start = None
        if not self.controller.replace_network(network):
            return False
        self._profile_suggestion = None
        self._probe_at = 0.0
        self._probe_pids = set()
        self._probe_ports = set()
        self._probe_detected = set()
        self._probing = False
        self._probe_error = False
        return True

    def is_elevated(self) -> bool:
        return is_admin()

    def _probe(self) -> tuple[set[int], set[int]]:
        module = self.controller.network
        now = time.monotonic()
        if not self._probing and now - self._probe_at >= 2.0 and isinstance(module, ProcessUdpNetworkModule):
            self._probe_at = now
            self._probing = True

            def read_snapshot() -> None:
                try:
                    snapshot = module.scan()
                except Exception:  # noqa: BLE001
                    LOG.debug("UDP discovery failed", exc_info=True)
                    self.post(lambda: received(None))
                else:
                    self.post(lambda: received(snapshot))

            def received(snapshot) -> None:
                if self.controller.network is module:
                    self._probing = False
                    self._probe_error = snapshot is None
                    self._probe_pids, self._probe_detected, self._probe_ports = snapshot or (set(), set(), set())
                    self._refresh_views()

            threading.Thread(target=read_snapshot, name="ghostwire-discovery", daemon=True).start()
        return self._probe_pids, self._probe_ports

    def network_state(self) -> dict[str, Any]:
        ui = self.ui
        module = self.controller.network
        if not isinstance(module, ProcessUdpNetworkModule):
            return {"text": ui.t("network.simulation"), "kind": "muted", "elevate": False}
        if not is_admin():
            return {"text": ui.t("network.admin_required"), "kind": "warning", "elevate": True}

        pids, ports = self._probe()
        primary = ", ".join(module.process_names)
        detected = len(self._probe_detected)
        if self._probe_error and not module.is_active:
            return {"text": ui.t("network.probe_error"), "kind": "warning", "elevate": False}
        if not pids and not module.is_active:
            if self._probing:
                return {"text": ui.t("network.probing"), "kind": "muted", "elevate": False}
            return {
                "text": ui.t("network.process_missing", process=primary),
                "kind": "warning",
                "elevate": False,
            }
        if not detected and not module.is_active:
            return {"text": ui.t("network.waiting_match"), "kind": "muted", "elevate": False}
        if not ports and not module.is_active:
            return {"text": ui.t("network.shared_ports"), "kind": "warning", "elevate": False}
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
            text = f"{text} · {ui.t('network.coverage', selected=module.endpoint_count, total=detected or module.endpoint_count)}"
            if module.send_errors:
                text = f"{text} · {ui.t('network.send_errors', count=module.send_errors)}"
            return {"text": text, "kind": "warning" if module.send_errors else "ok", "elevate": False}
        return {
            "text": ui.t("network.coverage_ready", selected=module.eligible_count(ports), total=detected),
            "kind": "ok",
            "elevate": False,
        }

    def _auto_request_admin(self) -> None:
        """Honor the installed launch preference and retain the portable default."""
        if os.environ.get("GHOSTWIRE_NO_ELEVATE"):
            return
        if is_admin():
            return
        manifest = install_manifest()
        if manifest.is_file():
            try:
                install_info = json.loads(manifest.read_text(encoding="utf-8"))
                if isinstance(install_info, dict) and type(install_info.get("always_admin")) is bool:
                    if install_info["always_admin"]:
                        self.request_elevation(quiet=True)
                    return
            except (OSError, ValueError):
                pass
        if isinstance(self.controller.network, ProcessUdpNetworkModule):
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
        self._hotkeys.set_stop_combo(self.settings.stop_hotkey, self._on_stop_hotkey)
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

    def _on_stop_hotkey(self) -> None:
        self.post(lambda: self.stop_session("hotkey"))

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
        value = canonical(parse_combo(combo))
        if value and value == self.settings.stop_hotkey:
            self.show_toast(self.ui.t("hotkey.conflict"), "warning")
            return
        self.settings.hotkey = value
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

    def open_stop_hotkey_dialog(self) -> None:
        def show() -> None:
            tokens = ordered_tokens(parse_combo(self.settings.stop_hotkey) or ())
            self.wait_window(HotkeyDialog(self, self, tokens, on_saved=self.set_stop_hotkey))

        self._with_modal(show)

    def set_stop_hotkey(self, combo: str) -> None:
        value = canonical(parse_combo(combo))
        if value and value == self.settings.hotkey:
            self.show_toast(self.ui.t("hotkey.conflict"), "warning")
            return
        self.settings.stop_hotkey = value
        self._hotkeys.set_stop_combo(value, self._on_stop_hotkey)
        self._save()
        self._refresh_views()

    def reset_stop_hotkey(self) -> None:
        self.set_stop_hotkey("")
        self.show_toast(self.ui.t("hotkey.cleared"))

    def test_hotkey(self) -> None:
        if not self.settings.hotkey or not self._hotkeys.start():
            self.show_toast(self.ui.t("hotkey.test_unavailable"), "warning")
            return

        def show() -> None:
            from ui.dialogs import BaseDialog

            dialog = BaseDialog(self, self, self.ui.t("hotkey.test"), 390, 175)
            heading = self.ui.t("hotkey.test_hint", combo=self.hotkey_label())
            dialog.add_heading("keyboard", self.ui.t("hotkey.test"), heading)
            status = ctk.CTkLabel(dialog, text=self.ui.t("hotkey.test_waiting"))
            status.grid(row=1, column=0, sticky="ew", padx=18, pady=(8, 0))
            button = ctk.CTkButton(dialog, text=self.ui.t("common.cancel"), command=dialog.close)
            keyboard_button(button, self.ui.color("accent"))
            button.grid(row=2, column=0, padx=18, pady=10)

            def recognized() -> None:
                if status.winfo_exists():
                    status.configure(text=self.ui.t("hotkey.test_ok"), text_color=self.ui.color("success"))

            self._hotkeys.set_test_callback(lambda: self.post(recognized))
            try:
                self.wait_window(dialog)
            finally:
                self._hotkeys.set_test_callback(None)

        self._with_modal(show)

    def _show_hotkey_dialog(self) -> None:
        dialog = HotkeyDialog(self, self, self.hotkey_tokens(), on_saved=self.set_hotkey)
        self.wait_window(dialog)

    def _with_modal(self, opener: Callable[[], None]) -> None:
        if self._modal_open:
            return
        self._modal_open = True
        try:
            opener()
        finally:
            self._modal_open = False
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

    def open_log_folder(self) -> None:
        try:
            folder = log_dir()
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
        except (OSError, AttributeError) as exc:
            self.show_toast(self.ui.t("tools.logs_error", error=str(exc)), "error")

    def open_diagnostics(self) -> None:
        self._with_modal(lambda: self.wait_window(MaintenanceDialog(self)))

    def open_traffic_lab(self) -> None:
        if self.controller.is_active or self.is_starting:
            self.show_toast(self.ui.t("tools.stop_first"), "warning")
            return
        self._with_modal(lambda: self.wait_window(TrafficLabDialog(self)))

    def save_lab_profiles(self, profiles: dict[str, dict]) -> bool:
        candidate = replace(self.settings, lab_profiles=profiles)
        if not self._config.save(candidate):
            self.show_toast(self.ui.t("error.config", error=self._config.last_error or ""), "error")
            return False
        self.settings.lab_profiles = profiles
        return True

    def diagnostic_report(self) -> str:
        t = self.ui.t
        module = self.controller.network
        yes = lambda value: t("tools.yes" if value else "tools.no")
        from platform import system, release

        package = importlib.util.find_spec("pydivert") is not None
        driver_state = getattr(module, "driver_state", "unverified")
        fields = (
            ("version", self.VERSION),
            ("windows", f"{system()} {release()}"),
            ("admin", yes(self.is_elevated())),
            ("driver_package", yes(package)),
            ("driver", t(f"tools.driver_{driver_state}")),
            ("hotkeys", yes(self._hotkeys.is_running)),
            ("format", t(f"tools.format_{self._package_type()}")),
            ("last_error", self._last_network_error or t("common.none")),
        )
        return "\n".join(f"{t(f'tools.report_{key}')}  {value}" for key, value in fields)

    def open_history(self) -> None:
        self._with_modal(lambda: self.wait_window(HistoryDialog(self)))

    def export_settings(self) -> None:
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json",
                                            filetypes=[("JSON", "*.json")], initialfile="ghostwire-settings.json")
        if path:
            exported = ConfigManager(Path(path))
            if not exported.save(self.settings):
                messagebox.showerror("GhostWire", exported.last_error or "", parent=self)

    def import_settings(self) -> None:
        path = filedialog.askopenfilename(parent=self, filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            source = Path(path)
            if source.stat().st_size > 256 * 1024:
                raise ValueError(self.ui.t("tools.invalid_settings"))
            raw = json.loads(source.read_text(encoding="utf-8-sig"))
            if not isinstance(raw, dict):
                raise ValueError(self.ui.t("tools.invalid_settings"))
        except (OSError, ValueError, RecursionError) as exc:
            messagebox.showerror("GhostWire", str(exc), parent=self)
            return
        self._preview_settings(raw)

    def reset_selected_settings(self) -> None:
        self._preview_settings(Settings().to_dict(), reset=True)

    def _preview_settings(self, raw: dict, *, reset: bool = False) -> None:
        current = self.settings.to_dict()
        candidate = Settings.from_dict({**current, **raw}).to_dict()
        changes = {key: value for key, value in candidate.items()
                   if key != "theme" and key in raw and current[key] != value}
        if changes:
            self._with_modal(lambda: self.wait_window(SettingsTransferDialog(self, changes, reset=reset)))
        else:
            self.show_toast(self.ui.t("tools.no_changes"))

    def apply_imported_settings(self, changes: dict) -> bool:
        candidate = Settings.from_dict({**self.settings.to_dict(), **changes})
        candidate.hotkey = canonical(parse_combo(candidate.hotkey))
        candidate.stop_hotkey = canonical(parse_combo(candidate.stop_hotkey))
        if candidate.hotkey and candidate.hotkey == candidate.stop_hotkey:
            self.show_toast(self.ui.t("hotkey.conflict"), "warning")
            return False
        if self.controller.is_active and not self.controller.stop("settings"):
            return False
        try:
            self._config.backup()
        except OSError as exc:
            self.show_toast(self.ui.t("error.config", error=str(exc)), "error")
            return False
        if not self._config.save(candidate):
            self.show_toast(self.ui.t("error.config", error=self._config.last_error or ""), "error")
            return False
        self.settings = candidate
        self._rebuild_network(self._make_network())
        self.controller.apply_settings(candidate)
        self._hotkeys.set_combo(candidate.hotkey)
        self._hotkeys.set_stop_combo(candidate.stop_hotkey, self._on_stop_hotkey)
        self._hotkeys.set_strict(candidate.strict_hotkey)
        self._hotkeys.set_enabled(candidate.hotkey_enabled)
        self._apply_topmost(candidate.always_on_top)
        self.ui.i18n.set_language(candidate.language)
        self._retranslate()
        self.show_toast(self.ui.t("settings.saved"), "success")
        return True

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
        simulated = self.controller.network.name == "null"
        if kind == "activated":
            self.history.begin(self.controller.network)
            self._last_network_error = ""
            self.show_toast(
                self.ui.t("toast.simulation_started" if simulated else "toast.activated",
                          mode=self.ui.t(f"mode.{payload.get('mode', 'freeze')}")),
                "success",
            )
        elif kind == "deactivated":
            reason = str(payload.get("reason", "manual"))
            self.history.finish(self.controller.network, self.controller.mode.value, reason)
            if reason not in {"auto", "module", "shutdown"}:
                self.show_toast(self.ui.t("toast.simulation_stopped" if simulated else "toast.deactivated"), "info")
        elif kind == "auto_stopped":
            self.show_toast(self.ui.t("toast.auto_stopped"), "warning")
        elif kind == "error":
            self._last_network_error = str(payload.get("code", "generic"))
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
            self.history.sample(self.controller.network)
            self._check_packet_flow()
            if self._mini:
                self._refresh_mini()
            elif self._view_name == "control":
                self.dashboard.refresh()
        except Exception:  # pragma: no cover
            LOG.exception("tick failed")
        self.after(250, self._tick)

    # ---------------------------------------------------------------- updates
    def _package_type(self) -> str:
        if not getattr(sys, "frozen", False):
            return "source"
        directory = Path(sys.executable).parent
        try:
            if installed_manifest(directory):
                return "installed"
        except (OSError, ValueError):
            LOG.debug("Could not read the installation manifest", exc_info=True)
        return "portable"

    def _auto_update_check(self) -> None:
        if getattr(sys, "frozen", False) and self.settings.auto_update:
            self.check_updates(manual=False)

    def check_updates(self, manual: bool = True) -> None:
        if self._update_busy:
            return
        self._update_busy = True
        self._update_state = "checking"
        self._update_error = ""
        self._refresh_views()
        threading.Thread(target=self._update_worker, args=(manual,), name="ghostwire-update-check", daemon=True).start()

    def _update_worker(self, manual: bool) -> None:
        try:
            info = updates.check_for_update(self.VERSION)
        except Exception as exc:  # noqa: BLE001
            self.post(lambda error=str(exc): self._update_checked(None, error, manual))
            return
        installable = False
        if info and info.has_package and self._package_type() == "installed":
            try:
                installable = updates.is_signed(Path(sys.executable))
            except updates.UpdateError:
                LOG.warning("Automatic update signature preflight failed", exc_info=True)
        self.post(lambda: self._update_checked(info, "", manual, installable))

    def _update_checked(self, info, error: str, manual: bool, installable: bool = False) -> None:
        self._update_busy = False
        self._update_info = info
        self._update_path = None
        self._can_install_update = installable
        if error:
            self._update_state = "error"
            self._update_error = error
        elif info is None:
            self._update_state = "latest"
        elif installable:
            self._update_state = "available"
        else:
            self._update_state = "manual"
        self._refresh_views()
        if info and installable and self.settings.auto_download:
            self._begin_download()
        elif info and manual:
            self.show_toast(self.ui.t("update.available", version=info.version), "info")

    def _begin_download(self) -> None:
        if self._update_busy or not self._can_install_update or self._update_info is None:
            return
        self._update_busy = True
        self._update_state = "downloading"
        self._update_percent = 0
        self._refresh_views()
        threading.Thread(target=self._download_worker, args=(self._update_info,),
                         name="ghostwire-update-download", daemon=True).start()

    def _download_worker(self, info) -> None:
        path = None
        try:
            path = updates.download_update(info, progress=self._update_progress)
            updates.verify_publisher(Path(sys.executable), path)
        except Exception as exc:  # noqa: BLE001
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    LOG.warning("Could not remove the rejected update package", exc_info=True)
            self.post(lambda error=str(exc): self._download_done(None, error))
        else:
            self.post(lambda: self._download_done(path, ""))

    def _update_progress(self, percent: int) -> None:
        self.post(lambda: self._set_update_progress(percent))

    def _set_update_progress(self, percent: int) -> None:
        if self._update_percent != percent:
            self._update_percent = percent
            self._refresh_views()

    def _download_done(self, path, error: str) -> None:
        self._update_busy = False
        if error:
            self._update_state = "download_error"
            self._update_error = error
        else:
            self._update_path = path
            self._update_state = "ready"
            self._update_percent = 100
            self.show_toast(self.ui.t("update.ready", version=self._update_info.version), "success")
        self._refresh_views()

    def set_auto_update(self, enabled: bool) -> None:
        self.settings.auto_update = bool(enabled)
        self._save()
        self._refresh_views()

    def set_auto_download(self, enabled: bool) -> None:
        self.settings.auto_download = bool(enabled)
        self._save()
        if enabled and self._update_state == "available":
            self._begin_download()
        self._refresh_views()

    def update_snapshot(self) -> dict[str, object]:
        info = self._update_info
        version = info.version if info else ""
        state = self._update_state
        key = state
        if state == "manual" and self._package_type() == "installed":
            if info and info.has_package:
                key = "unsigned"
        text = self.ui.t(f"update.{key}", version=self.VERSION if state == "latest" else version,
                         error=self._update_error, percent=self._update_percent)
        return {
            "state": state,
            "text": text,
            "action": {"available": "download", "ready": "restart"}.get(state, ""),
            "busy": self._update_busy,
            "notes": info.notes if info else "",
            "release_url": info.release_url if info else "",
        }

    def open_release(self) -> None:
        url = self._update_info.release_url if self._update_info else f"{updates.RELEASES}/latest"
        webbrowser.open(url)

    def update_action(self) -> None:
        if self._update_state == "available":
            self._begin_download()
        elif self._update_state == "ready":
            self.restart_for_update()

    def restart_for_update(self) -> None:
        if self._update_busy or self._update_path is None or self._update_info is None:
            return
        if self.controller.is_active and not self.controller.stop("update"):
            return
        self._pending_start = None
        self._update_busy = True
        self._update_state = "installing"
        self._refresh_views()
        path, info = self._update_path, self._update_info

        def apply() -> None:
            try:
                updates.launch_installer(path, info)
            except (updates.UpdateError, OSError) as exc:
                self.post(lambda error=str(exc): finished(error))
            else:
                self.post(lambda: finished(""))

        def finished(error: str) -> None:
            self._update_busy = False
            if error:
                self._update_error = error
                self._update_state = "install_error"
                self._refresh_views()
            else:
                self._on_close()

        threading.Thread(target=apply, name="ghostwire-update-install", daemon=True).start()

    # ---------------------------------------------------------------- persist
    def _save(self, settings: Settings | None = None) -> bool:
        if self._config.save(self.settings if settings is None else settings):
            return True
        self.show_toast(self.ui.t("error.config", error=self._config.last_error or ""), "error")
        return False

    def _on_close(self) -> None:
        if self._update_busy and self._update_state == "installing":
            return
        if self.controller.is_active and not self.controller.stop("shutdown"):
            return
        self._pending_start = None
        try:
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
