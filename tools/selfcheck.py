"""GhostWire self-check: core contracts plus an optional UI smoke test.

Usage::

    python tools/selfcheck.py          # core checks only
    python tools/selfcheck.py --ui     # core + window/dialog smoke test

Exit code is 0 when every check passes.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import socket
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

logging.disable(logging.CRITICAL)

from config.manager import ConfigManager  # noqa: E402
from config.settings import Settings  # noqa: E402
from core.controller import Controller  # noqa: E402
from core.models import Mode  # noqa: E402
from core.network.base import NetworkError, NetworkModule  # noqa: E402
from core.network.null_module import NullNetworkModule  # noqa: E402
from core.network.patterns import format_pattern, parse_pattern  # noqa: E402
from core.network.process_module import ProcessUdpNetworkModule, build_udp_filter  # noqa: E402
from core.network.udp_table import (  # noqa: E402
    list_udp_endpoints,
    pids_for_processes,
    ports_for_pids,
)
from core.platform import is_admin  # noqa: E402
from hotkeys.listener import HotkeyEngine  # noqa: E402
from hotkeys.model import canonical, ordered_tokens, parse_combo  # noqa: E402
from locales import I18n  # noqa: E402
from locales.i18n import LOCALES_DIR  # noqa: E402

PASSED = 0
FAILED = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print(f"  PASS  {name}")
    else:
        FAILED += 1
        print(f"  FAIL  {name} {detail}")


class FakeAudio:
    def __init__(self) -> None:
        self.played: list[str] = []

    def play(self, path) -> None:  # noqa: ANN001
        self.played.append(str(path))

    def play_default(self, kind: str = "activation") -> None:
        self.played.append(f"default:{kind}")

    def stop_all(self) -> None:
        pass


class FailingNetwork(NetworkModule):
    name = "failing"

    def activate(self, mode: Mode) -> None:
        raise NetworkError("boom", code="driver")

    def deactivate(self) -> None:
        pass

    def set_mode(self, mode: Mode) -> None:
        pass

    def set_keepalive_bytes(self, patterns) -> None:  # noqa: ANN001
        pass

    @property
    def is_active(self) -> bool:
        return False


class FakeKey:
    def __init__(self, vk: int) -> None:
        self.vk = vk
        self.char = None


class FakePacket:
    def __init__(self, inbound: bool, src_port: int, dst_port: int, payload: bytes = b"") -> None:
        self.is_inbound = inbound
        self.is_outbound = not inbound
        self.src_port = src_port
        self.dst_port = dst_port
        self.payload = payload


def test_settings() -> None:
    print("settings")
    settings = Settings()
    check("defaults sane", settings.language == "en" and settings.mode == "freeze")
    check("hotkey default", settings.hotkey == "ctrl+shift+g")
    check("process backend default", settings.network_module == "process")
    check("target process default", "RobloxPlayerBeta" in settings.network_process)
    check("sounds resolved", settings.sound_activation_path != "")

    broken = Settings.from_dict(
        {
            "language": "xx",
            "theme": "neon",
            "mode": 42,
            "auto_shutdown_seconds": 99999,
            "keepalive_bytes": ["0x1F", 5, "", "  "],
            "window_geometry": "nonsense",
            "always_on_top": "no",
            "network_module": "hack",
            "network_process": "   ",
        }
    )
    check("invalid language rejected", broken.language == "en")
    check("invalid theme rejected", broken.theme == "dark")
    check("invalid mode rejected", broken.mode == "freeze")
    check("seconds clamped", broken.auto_shutdown_seconds == 3600)
    check("patterns filtered", broken.keepalive_bytes == ["0x1F"])
    check("geometry rejected", broken.window_geometry == "")
    check("bool coerced", broken.always_on_top is False)
    check("invalid backend rejected", broken.network_module == "process")
    check("empty process falls back", broken.network_process == "RobloxPlayerBeta.exe")
    check(
        "process list parsing",
        Settings(network_process="a.exe, b.exe;c.exe").process_names() == ("a.exe", "b.exe", "c.exe"),
    )

    clone = settings.copy()
    clone.keepalive_bytes.append("0xAA")
    check("copy is deep", settings.keepalive_bytes != clone.keepalive_bytes)


def test_config() -> None:
    print("config")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        manager = ConfigManager(path)
        check("missing file -> defaults", manager.load().language == "en")

        original = Settings(
            language="ru",
            mode="teleport",
            keepalive_bytes=["0x04 0x00"],
            network_process="Game.exe",
        )
        check("save succeeds", manager.save(original))
        loaded = manager.load()
        check("language roundtrip", loaded.language == "ru")
        check("mode roundtrip", loaded.mode == "teleport")
        check("patterns roundtrip", loaded.keepalive_bytes == ["0x04 0x00"])
        check("process roundtrip", loaded.network_process == "Game.exe")

        path.write_text("{not json", encoding="utf-8")
        fallback = manager.load()
        check("corrupt file -> defaults", fallback.language == "en")
        check("corrupt file quarantined", (Path(tmp) / "config.json.broken").is_file())
        check("error recorded", manager.last_error is not None)


def test_patterns() -> None:
    print("patterns")
    check("hex with prefix", parse_pattern("0x1F 0x2B A0") == bytes([0x1F, 0x2B, 0xA0]))
    check("compact hex", parse_pattern("1f2ba0") == bytes([0x1F, 0x2B, 0xA0]))
    check("comma separated", parse_pattern("1F,2B") == bytes([0x1F, 0x2B]))
    check("format roundtrip", format_pattern(parse_pattern("1f 2b")) == "0x1F 0x2B")
    for bad in ("", "0xGG", "123", "0x1"):
        try:
            parse_pattern(bad)
            ok = False
        except ValueError:
            ok = True
        check(f"rejects {bad!r}", ok)


def test_hotkeys() -> None:
    print("hotkeys")
    check("parse", parse_combo("Ctrl+Shift+G") == frozenset({"ctrl", "shift", "g"}))
    check("aliases", parse_combo("control + spacebar") == frozenset({"ctrl", "space"}))
    check("mouse", parse_combo("lmb+ctrl") == frozenset({"mouse_left", "ctrl"}))
    check("canonical order", canonical(parse_combo("g+shift+ctrl")) == "ctrl+shift+g")
    check("ordered tokens", ordered_tokens(parse_combo("mouse_x1+g+ctrl")) == ["ctrl", "g", "mouse_x1"])
    check("reject unknown", parse_combo("ctrl+banana") is None)
    check("empty is none", parse_combo("   ") is None)

    fired = []
    engine = HotkeyEngine(on_trigger=lambda: fired.append(1))
    engine.set_combo("ctrl+shift+g")
    engine.set_strict(True)
    engine.set_enabled(True)

    engine._press("ctrl")
    engine._press("shift")
    engine._press("g")
    check("strict fires", len(fired) == 1)
    engine._release("g")
    engine._press("g")
    check("no re-fire while held", len(fired) == 1)
    engine._release("g")
    engine._release("shift")
    engine._release("ctrl")
    engine._press("ctrl")
    engine._press("shift")
    engine._press("g")
    check("re-arms after release", len(fired) == 2)

    fired.clear()
    engine._release("g")
    engine._release("shift")
    engine._release("ctrl")
    engine._press("w")
    engine._press("ctrl")
    engine._press("shift")
    engine._press("g")
    check("strict blocks with W held", not fired)
    engine._release("w")
    engine._press("w")
    check("strict still blocked", not fired)

    fired.clear()
    engine.set_strict(False)
    for token in ("g", "shift", "ctrl", "w"):
        engine._release(token)
    engine._press("w")
    engine._press("ctrl")
    engine._press("shift")
    engine._press("g")
    check("loose fires with W held", len(fired) == 1)

    engine.set_enabled(False)
    fired.clear()
    for token in ("g", "shift", "ctrl", "w"):
        engine._release(token)
    engine._press("ctrl")
    engine._press("shift")
    engine._press("g")
    check("disabled ignores combos", not fired)
    engine.stop()

    from hotkeys.vkmap import token_from_key

    check("vk letter", token_from_key(FakeKey(0x47)) == "g")
    check("vk f-key", token_from_key(FakeKey(0x76)) == "f7")
    check("vk modifier", token_from_key(FakeKey(0xA2)) == "ctrl")


def test_i18n() -> None:
    print("i18n")
    i18n = I18n(LOCALES_DIR, language="en")
    check("two catalogs", set(i18n.available_languages()) == {"en", "ru"})
    check("english lookup", i18n.t("status.idle") == "IDLE")
    check("switch language", i18n.set_language("ru"))
    check("russian lookup", i18n.t("status.idle") == "ОЖИДАНИЕ")
    check("formatting", i18n.t("auto.remaining", time="00:05") == "Авто-стоп через 00:05")
    check("missing key returns key", i18n.t("nope.nothing") == "nope.nothing")
    check("combo label localised", i18n.format_combo(["ctrl", "shift", "g"]) == "Ctrl + Shift + G")
    check("mouse label localised", i18n.format_combo(["mouse_left"]) == "ЛКМ")

    def flatten(node: dict, prefix: str = "") -> dict[str, str]:
        flat: dict[str, str] = {}
        for key, value in node.items():
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                flat.update(flatten(value, path))
            else:
                flat[path] = value
        return flat

    catalogs = {
        code: flatten(json.loads((LOCALES_DIR / f"{code}.json").read_text(encoding="utf-8")))
        for code in ("en", "ru")
    }
    check(
        "catalog key parity",
        set(catalogs["en"]) == set(catalogs["ru"]),
        str(set(catalogs["en"]) ^ set(catalogs["ru"]))[:200],
    )
    placeholder_mismatch = []
    for key, value in catalogs["en"].items():
        placeholders_en = set(re.findall(r"\{(\w+)\}", value))
        placeholders_ru = set(re.findall(r"\{(\w+)\}", catalogs["ru"].get(key, "")))
        if placeholders_en != placeholders_ru:
            placeholder_mismatch.append(key)
    check("placeholder parity", not placeholder_mismatch, str(placeholder_mismatch)[:200])


def test_controller() -> None:
    print("controller")
    settings = Settings(auto_shutdown_enabled=True, auto_shutdown_seconds=1)
    audio = FakeAudio()
    events: list[tuple[str, dict]] = []
    network = NullNetworkModule()
    controller = Controller(settings, network, audio, emit=events.append)

    check("starts", controller.start() and controller.is_active)
    check("network active", network.is_active)
    check("activation sound", len(audio.played) == 1)
    check("activated event", any(kind == "activated" for kind, _ in events))
    check("deadline armed", controller.remaining_seconds() is not None)

    time.sleep(1.05)
    controller.tick()
    check("auto shutdown", not controller.is_active)
    check("auto event", any(kind == "auto_stopped" for kind, _ in events))
    check("deactivation sound", len(audio.played) == 2)

    failing = Controller(
        Settings(auto_shutdown_enabled=False), FailingNetwork(), FakeAudio(), emit=events.append
    )
    check("network failure handled", failing.start() is False)
    check("failure event", events[-1][0] == "error")
    check("failure code propagated", events[-1][1].get("code") == "driver")

    network2 = NullNetworkModule()
    controller2 = Controller(Settings(keepalive_enabled=True), network2, FakeAudio())
    controller2.set_keepalive_bytes(["0x1F 0x2B", "bad"])
    check("patterns forwarded", network2.pattern_count == 1)
    controller2.set_mode(Mode.TELEPORT)
    check("mode forwarded", network2.mode is Mode.TELEPORT)

    replacement = NullNetworkModule()
    controller2.replace_network(replacement)
    check("network replacement", controller2.network is replacement)


def test_udp_table() -> None:
    print("udp table")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        endpoints = list_udp_endpoints()
        check("table is populated", len(endpoints) > 0)
        check(
            "own socket visible",
            any(item.pid == os.getpid() and item.port == port for item in endpoints),
            f"port={port}",
        )
        check("ports_for_pids", port in ports_for_pids({os.getpid()}))
        check("pids_for_processes", os.getpid() in pids_for_processes(["python.exe", "python3.exe"]))
    finally:
        sock.close()

    check("unknown process has no ports", ports_for_pids({99999999}) == set())
    check("empty pid set", ports_for_pids(set()) == set())


def test_process_module() -> None:
    print("process module")
    spec = build_udp_filter([53640, 1234, 1234])
    check("filter is port scoped", spec.startswith("udp and ("))
    check("filter contains ports", "53640" in spec and "1234" in spec)
    check("filter never matches all udp", spec.strip() != "udp")
    try:
        build_udp_filter([])
        raised = False
    except ValueError:
        raised = True
    check("empty filter refused", raised)

    module = ProcessUdpNetworkModule(["definitely-not-running.exe"])
    module._active = True
    module._ports = {5000}

    module.set_mode(Mode.FREEZE)
    check("freeze holds inbound", module._should_hold(FakePacket(True, 40000, 5000)))
    check("freeze passes outbound", not module._should_hold(FakePacket(False, 5000, 53640)))
    check("foreign port untouched", not module._should_hold(FakePacket(True, 40000, 9999)))

    module.set_mode(Mode.TELEPORT)
    check("teleport holds outbound", module._should_hold(FakePacket(False, 5000, 53640)))
    check("teleport passes inbound", not module._should_hold(FakePacket(True, 40000, 5000)))

    module.set_keepalive_bytes(["0x1F 0x2B", "oops"])
    check("keepalive match", module._is_keepalive(b"\x00\x1f\x2b\x00"))
    check("keepalive miss", not module._is_keepalive(b"\x00\x00\x00\x00"))

    module.set_keepalive_bytes([])
    check("patterns replaceable", not module._is_keepalive(b"\x1f\x2b"))

    module._active = False
    check("inactive module holds nothing", not module._should_hold(FakePacket(True, 40000, 5000)))
    module.deactivate()

    try:
        ProcessUdpNetworkModule(["definitely-missing.exe"]).activate(Mode.FREEZE)
        code = "none"
    except NetworkError as exc:
        code = exc.code
    check("activation refusal is typed", code in {"admin", "process"}, code)


def test_process_loop() -> None:
    """Exercise the real packet worker against a stubbed WinDivert handle."""
    print("process loop")
    import queue as queue_module
    import types

    fake_module = types.ModuleType("pydivert")
    sent: list[FakePacket] = []
    received: queue_module.Queue = queue_module.Queue()
    opened: list[str] = []

    class FakeHandle:
        def __init__(self, filter_spec: str) -> None:
            self.filter = filter_spec
            self.closed = False
            opened.append(filter_spec)

        def recv(self):
            while not self.closed:
                try:
                    return received.get(timeout=0.05)
                except queue_module.Empty:
                    continue
            raise RuntimeError("handle closed")

        def send(self, packet) -> None:  # noqa: ANN001
            sent.append(packet)

        def close(self) -> None:
            self.closed = True

    fake_module.WinDivert = FakeHandle
    sys.modules["pydivert"] = fake_module

    import core.network.process_module as process_module

    original = (
        process_module.is_admin,
        process_module.pids_for_processes,
        process_module.ports_for_pids,
    )
    process_module.is_admin = lambda: True
    process_module.pids_for_processes = lambda names: {4242}
    process_module.ports_for_pids = lambda pids: {5000}

    module = process_module.ProcessUdpNetworkModule(["fake-game.exe"])
    try:
        module.set_keepalive_bytes(["0xAA"])
        module.activate(Mode.FREEZE)
        check("filter scoped to process port", opened and "5000" in opened[-1] and opened[-1] != "udp")

        received.put(FakePacket(True, 40000, 5000, b"\x01\x02"))
        received.put(FakePacket(False, 5000, 53640, b"\x03\x04"))
        received.put(FakePacket(True, 40000, 5000, b"\xaa\xbb"))
        time.sleep(0.7)
        check("inbound dropped", module.packets_held == 1, str(module.packets_held))
        check("outbound re-injected", len(sent) == 2, str(len(sent)))
        check(
            "keep-alive packet forwarded",
            any(packet.payload == b"\xaa\xbb" for packet in sent),
        )

        received.put(FakePacket(False, 5000, 53640, b"\x05"))
        time.sleep(0.4)
        check("outbound still passes", len(sent) == 3, str(len(sent)))
    finally:
        module.deactivate()
        process_module.is_admin, process_module.pids_for_processes, process_module.ports_for_pids = original
        sys.modules.pop("pydivert", None)


EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U0000FE0F\U00002B00-\U00002BFF]"
)


def test_no_emoji() -> None:
    print("emoji policy")
    offenders: list[str] = []
    for path in list(ROOT.rglob("*.py")) + list(ROOT.rglob("*.json")) + list(ROOT.rglob("*.md")):
        if ".venv" in path.parts or "build" in path.parts or "dist" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if EMOJI_RE.search(text):
            offenders.append(str(path.relative_to(ROOT)))
    check("no emoji in sources", not offenders, str(offenders)[:300])


def test_ui() -> None:
    print("ui")
    import tkinter
    import customtkinter as ctk

    from ui.app import GhostWireApp

    errors: list[str] = []
    tkinter.Tk.report_callback_exception = lambda t, v, tb: errors.append(
        "".join(traceback.format_exception(t, v, tb))
    )

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["GHOSTWIRE_CONFIG"] = str(Path(tmp) / "config.json")
        app = GhostWireApp()
        app.report_callback_exception = tkinter.Tk.report_callback_exception

        def pump(count: int = 12) -> None:
            for _ in range(count):
                app.update()
                time.sleep(0.02)

        try:
            pump(30)
            check("compact width", app.winfo_width() == 460, str(app.winfo_width()))
            check("compact height", app.winfo_height() <= 560, str(app.winfo_height()))
            check("dashboard visible", app.dashboard.winfo_ismapped())
            check("status label", app.dashboard.status_label.cget("text") in {"IDLE", "ОЖИДАНИЕ"})
            check("sound assets", app.ui.icons.exists("play") and app.ui.icons.exists("shield"))
            check("network strip filled", bool(app.dashboard.network_text.cget("text")))
            check(
                "elevate shown without admin",
                app.dashboard.elevate_button.winfo_ismapped() == (not is_admin()),
            )

            app.set_language("ru")
            pump()
            check("instant retranslation", app.dashboard.action_button.cget("text") == "Запустить")
            app.set_language("en")
            pump()
            check("switch back", app.dashboard.action_button.cget("text") == "Start")

            app.set_theme("light")
            pump()
            check("light theme", ctk.get_appearance_mode() == "Light")
            app.set_theme("dark")
            pump()
            check("dark theme", ctk.get_appearance_mode() == "Dark")

            app.set_mini(True)
            pump(10)
            check("mini height", app.winfo_height() <= 80, str(app.winfo_height()))
            check("mini visible", app._mini_status.winfo_ismapped())
            app.set_mini(False)
            pump(10)
            check("restored height", app.winfo_height() >= 500, str(app.winfo_height()))

            app.show_view("settings")
            pump(20)
            check("settings visible", app.settings_view.winfo_ismapped())
            check("language control synced", app.settings_view.language_control.get() == "EN")
            check("process field filled", "RobloxPlayerBeta" in app.settings_view.process_entry.get())

            app.show_view("control")
            pump()

            app.settings.auto_shutdown_enabled = False
            app.set_network_module("null")
            pump(5)
            app.toggle_session()
            pump(10)
            check("session starts from UI", app.controller.is_active)
            check("status shows ACTIVE", app.dashboard.status_label.cget("text") == "ACTIVE")
            app.toggle_session()
            pump(10)
            check("session stops from UI", not app.controller.is_active)

            from ui.dialogs import HotkeyDialog, KeepAliveDialog

            dialog = KeepAliveDialog(app, app, ["0x1F 0x2B"], on_saved=lambda patterns: None)
            pump(10)
            check("keep-alive dialog", dialog.winfo_exists())
            dialog.close()
            pump(4)

            dialog = HotkeyDialog(app, app, ["ctrl", "shift", "g"], on_saved=lambda combo: None)
            pump(10)
            check("hotkey dialog", dialog.winfo_exists())
            dialog.close()
            pump(4)

            check("no callback errors", not errors, str(errors[:1])[:400])
        finally:
            try:
                app._on_close()
            except Exception:
                pass
        os.environ.pop("GHOSTWIRE_CONFIG", None)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", action="store_true", help="also run the window smoke test")
    args = parser.parse_args()

    test_settings()
    test_config()
    test_patterns()
    test_hotkeys()
    test_i18n()
    test_controller()
    test_udp_table()
    test_process_module()
    test_process_loop()
    test_no_emoji()
    if args.ui:
        test_ui()

    print(f"\n{PASSED} passed, {FAILED} failed")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
