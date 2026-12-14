"""GhostWire self-check: core contracts plus an optional UI smoke test.

Usage::

    python tools/selfcheck.py          # core checks only
    python tools/selfcheck.py --ui     # core + window/dialog smoke test
    python tools/selfcheck.py --driver # also check the installed WinDivert driver

Exit code is 0 when every check passes.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue as queue_module
import re
import socket
import sys
import tempfile
import threading
import time
import traceback
import types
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
from core.network.packet_profile import PROFILE_SECONDS, PacketSizeProfile  # noqa: E402
from core.network.process_module import ProcessUdpNetworkModule, build_udp_filter  # noqa: E402
from core.network.udp_table import (  # noqa: E402
    list_udp_endpoints,
    pids_for_processes,
    ports_for_pids,
    udp_process_summary,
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

    def set_keepalive_size(self, size) -> None:  # noqa: ANN001
        pass

    @property
    def is_active(self) -> bool:
        return False


class UnknownNetwork(NetworkModule):
    """Backend that reports itself inactive right after activation."""

    name = "unknown"

    def __init__(self) -> None:
        self._active = False

    def activate(self, mode: Mode) -> None:
        self._active = False

    def deactivate(self) -> None:
        pass

    def set_mode(self, mode: Mode) -> None:
        pass

    def set_keepalive_size(self, size) -> None:  # noqa: ANN001
        pass

    @property
    def is_active(self) -> bool:
        return self._active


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
    check("keep-alive default size", settings.keepalive_size == 180)
    check("auto-update default on", settings.auto_update is True)
    check("sounds resolved", settings.sound_activation_path != "")

    broken = Settings.from_dict(
        {
            "language": "xx",
            "theme": "neon",
            "mode": 42,
            "auto_shutdown_seconds": 99999,
            "keepalive_size": 10000,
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
    check("keep-alive clamped", broken.keepalive_size == 9999)
    check("geometry rejected", broken.window_geometry == "")
    check("bool coerced", broken.always_on_top is False)
    check("invalid backend rejected", broken.network_module == "process")
    check(
        "empty process falls back",
        "RobloxPlayerBeta.exe" in broken.network_process,
        broken.network_process,
    )
    check(
        "process list parsing",
        Settings(network_process="a.exe, b.exe;c.exe").process_names() == ("a.exe", "b.exe", "c.exe"),
    )

    clone = settings.copy()
    clone.keepalive_size = 25
    check("copy is independent", settings.keepalive_size == 180)


def test_paths() -> None:
    print("paths")
    from config import paths

    with tempfile.TemporaryDirectory() as tmp:
        previous = os.environ.get("APPDATA")
        override = os.environ.pop("GHOSTWIRE_CONFIG", None)
        os.environ["APPDATA"] = tmp
        try:
            expected = Path(tmp) / "GhostWire" / "config.json"
            check("config lives in AppData", paths.config_path() == expected, str(paths.config_path()))
            check("logs live in AppData", paths.log_dir() == Path(tmp) / "GhostWire" / "logs")
            manager = ConfigManager()
            check("saves into AppData", manager.save(Settings(language="ru")))
            check("AppData file exists", expected.is_file())
            check("AppData value readable", manager.load().language == "ru")
        finally:
            if previous is not None:
                os.environ["APPDATA"] = previous
            else:
                os.environ.pop("APPDATA", None)
            if override is not None:
                os.environ["GHOSTWIRE_CONFIG"] = override


def test_updates() -> None:
    print("updates")
    from core import updates

    check("version parse", updates.parse_version("v1.4.0") == (1, 4, 0))
    check("newer version", updates.is_newer("v1.4.0", "1.3.3"))
    check("same version not newer", not updates.is_newer("1.4.0", "v1.4.0"))
    check("older version not newer", not updates.is_newer("1.3.9", "1.4.0"))
    assets = [
        {"name": "GhostWire-Setup-1.4.0.exe", "browser_download_url": "setup"},
        {"name": "GhostWireHelper.exe", "browser_download_url": "helper"},
        {"name": "GhostWire-1.4.0.exe", "browser_download_url": "app"},
    ]
    chosen = updates.select_asset(assets, "1.4.0")
    check("setup asset selected", chosen and chosen["browser_download_url"] == "setup")
    check("portable asset ignored", updates.select_asset(assets[2:], "1.4.0") is None)


def test_config() -> None:
    print("config")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        manager = ConfigManager(path)
        check("missing file -> defaults", manager.load().language == "en")

        original = Settings(
            language="ru",
            mode="teleport",
            keepalive_size=64,
            network_process="Game.exe",
        )
        check("save succeeds", manager.save(original))
        loaded = manager.load()
        check("language roundtrip", loaded.language == "ru")
        check("mode roundtrip", loaded.mode == "teleport")
        check("keep-alive roundtrip", loaded.keepalive_size == 64)
        check("process roundtrip", loaded.network_process == "Game.exe")

        path.write_text("{not json", encoding="utf-8")
        fallback = manager.load()
        check("corrupt file -> defaults", fallback.language == "en")
        check("corrupt file quarantined", (Path(tmp) / "config.json.broken").is_file())
        check("error recorded", manager.last_error is not None)


def test_hotkeys() -> None:
    print("hotkeys")
    check("parse", parse_combo("Ctrl+Shift+G") == frozenset({"ctrl", "shift", "g"}))
    check("aliases", parse_combo("control + spacebar") == frozenset({"ctrl", "space"}))
    check("middle mouse", parse_combo("mmb+ctrl") == frozenset({"mouse_middle", "ctrl"}))
    check("left click rejected", parse_combo("mouse_left") is None)
    check("right click rejected", parse_combo("rmb") is None)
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

    fired.clear()
    engine.set_strict(False)
    for token in ("g", "shift", "ctrl", "w"):
        engine._release(token)
    engine._press("w")
    engine._press("ctrl")
    engine._press("shift")
    engine._press("g")
    check("loose fires with W held", len(fired) == 1)

    # Modifier-only shortcuts are valid now (Ctrl alone, Ctrl+Shift, ...).
    engine.set_enabled(True)
    engine.set_strict(True)
    engine.set_combo("ctrl")
    fired.clear()
    for token in ("g", "shift", "ctrl", "w"):
        engine._release(token)
    engine._press("shift")
    engine._press("ctrl")
    check("strict modifier-only blocks extras", len(fired) == 0)
    engine._release("shift")
    engine._release("ctrl")
    engine._press("ctrl")
    check("modifier-only fires", len(fired) == 1)
    engine._release("ctrl")

    engine.set_combo("ctrl+shift")
    fired.clear()
    engine._press("ctrl")
    engine._press("shift")
    check("two modifiers fire", len(fired) == 1)
    engine._release("shift")
    engine._release("ctrl")

    engine.set_enabled(False)
    fired.clear()
    for token in ("g", "shift", "ctrl", "w"):
        engine._release(token)
    engine._press("ctrl")
    engine._press("shift")
    engine._press("g")
    check("disabled ignores combos", not fired)
    engine.stop()

    from hotkeys.vkmap import token_from_button, token_from_key

    class FakeButton:
        def __init__(self, name: str) -> None:
            self.name = name

    check("middle button allowed", token_from_button(FakeButton("middle")) == "mouse_middle")
    check("left button ignored", token_from_button(FakeButton("left")) is None)
    check("right button ignored", token_from_button(FakeButton("right")) is None)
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
    check("formatting", i18n.t("keepalive.invalid").startswith("Введите"))
    check("missing key returns key", i18n.t("nope.nothing") == "nope.nothing")
    check("combo label localised", i18n.format_combo(["ctrl", "shift", "g"]) == "Ctrl + Shift + G")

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
    mismatch = []
    for key, value in catalogs["en"].items():
        if set(re.findall(r"\{(\w+)\}", value)) != set(
            re.findall(r"\{(\w+)\}", catalogs["ru"].get(key, ""))
        ):
            mismatch.append(key)
    check("placeholder parity", not mismatch, str(mismatch)[:200])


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
    controller2.set_keepalive_size(120)
    check("keep-alive size forwarded", network2.keepalive_size == 120)
    controller2.set_mode(Mode.TELEPORT)
    check("mode forwarded", network2.mode is Mode.TELEPORT)

    replacement = NullNetworkModule()
    controller2.replace_network(replacement)
    check("network replacement", controller2.network is replacement)

    # A backend that goes inactive on its own must stop the session and report it.
    broken_events: list[tuple[str, dict]] = []
    broken = Controller(Settings(), UnknownNetwork(), FakeAudio(), emit=broken_events.append)
    broken.start()
    broken.tick()
    check("dead backend stops session", not broken.is_active)
    check(
        "dead backend reported",
        any(kind == "error" and payload.get("code") == "module" for kind, payload in broken_events),
    )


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
        summary = udp_process_summary()
        check("process summary available", isinstance(summary, list))
        check(
            "summary has counts",
            all({"name", "sockets", "pids"} <= set(item) for item in summary[:5]),
        )
    finally:
        sock.close()

    check("unknown process has no ports", ports_for_pids({99999999}) == set())


def test_process_module() -> None:
    print("process module")
    spec = build_udp_filter([53640, 1234, 1234])
    check("filter is port scoped", spec.startswith("udp and ("))
    check("filter contains ports", "53640" in spec and "1234" in spec)
    check("filter never matches all udp", spec.strip() != "udp")
    big = build_udp_filter(range(1000, 1200))
    check("large port set stays bounded", len(big) < 4000, str(len(big)))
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
    check("teleport holds inbound", module._should_hold(FakePacket(True, 40000, 5000)))

    module.set_keepalive_size(180)
    check("keepalive accepts size", module._is_keepalive(b"x" * 180))
    check("keepalive accepts smaller", module._is_keepalive(b"x" * 179))
    check("keepalive rejects larger", not module._is_keepalive(b"x" * 181))
    check("keepalive accepts 1 byte", module._is_keepalive(b"x") is True)
    module.set_keepalive_size(9999)
    check("keepalive accepts 9999", module._is_keepalive(b"x" * 9999))
    check("keepalive rejects 10000", not module._is_keepalive(b"x" * 10000))
    module.set_keepalive_size(1)
    check("keepalive size 1", module._is_keepalive(b"x"))
    module.set_keepalive_size(None)
    check("keepalive disabled", not module._is_keepalive(b"x" * 180))

    module._active = False
    check("inactive module holds nothing", not module._should_hold(FakePacket(True, 40000, 5000)))

    # Heartbeat behaviour: small periodic payloads are forwarded, game state is held.
    class SinkHandle:
        def __init__(self) -> None:
            self.sent = []

        def send(self, packet) -> None:  # noqa: ANN001
            self.sent.append(packet)

        def close(self) -> None:
            return None

    heartbeat = FakePacket(True, 40000, 5000, b"h" * 24)
    state = FakePacket(True, 40000, 5000, b"s" * 1200)
    outbound = FakePacket(False, 5000, 53640, b"o" * 24)
    module._active = True
    module.set_mode(Mode.FREEZE)
    module.set_keepalive_size(100)
    module._packets_held = 0
    module._packets_seen = 0
    module._keepalive_passed = 0
    sink = SinkHandle()
    for packet in (heartbeat, state, outbound):
        module._process(sink, packet)
    check("heartbeat forwarded", sink.sent.count(heartbeat) == 1)
    check("game state held in freeze", sink.sent.count(state) == 0)
    check("outbound passes in freeze", sink.sent.count(outbound) == 1)
    check("keepalive counter only counts bypass", module.keepalive_passed == 1)
    check("held counter", module.packets_held == 1)
    check("payload histogram", module.packet_sizes()[0][0] in (24, 1200), str(module.packet_sizes()))

    module.set_mode(Mode.TELEPORT)
    sink = SinkHandle()
    for packet in (heartbeat, state):
        module._process(sink, packet)
    check("heartbeat passes in teleport", sink.sent.count(heartbeat) == 1)
    check("state held in teleport", sink.sent.count(state) == 0)

    module.set_keepalive_size(9999)
    sink = SinkHandle()
    module._process(sink, state)
    check("9999 passes state too", sink.sent.count(state) == 1)
    module.set_keepalive_size(None)
    module.deactivate()

    try:
        ProcessUdpNetworkModule(["definitely-missing.exe"]).activate(Mode.FREEZE)
        code = "none"
    except NetworkError as exc:
        code = exc.code
    check("activation refusal is typed", code in {"admin", "process"}, code)


def test_process_loop() -> None:
    """Exercise the packet worker against a stubbed WinDivert handle."""
    print("process loop")
    fake_module = types.ModuleType("pydivert")
    sent: list[FakePacket] = []
    received: queue_module.Queue = queue_module.Queue()
    opened: list[str] = []

    class FakeHandle:
        def __init__(self, filter_spec: str) -> None:
            self.filter = filter_spec
            self.closed = False
            self.is_open = False

        def open(self):
            self.is_open = True
            opened.append(self.filter)
            return self

        def recv(self):
            while not self.closed:
                try:
                    return received.get(timeout=0.01)
                except queue_module.Empty:
                    continue
            raise RuntimeError("handle closed")

        def send(self, packet) -> None:  # noqa: ANN001
            sent.append(packet)

        def close(self) -> None:
            self.closed = True
            self.is_open = False

    fake_module.WinDivert = FakeHandle
    sys.modules["pydivert"] = fake_module

    import core.network.process_module as process_module

    original = (
        process_module.is_admin,
        process_module.pids_for_processes,
        process_module.port_ownership,
    )
    process_module.is_admin = lambda: True
    process_module.pids_for_processes = lambda names: {4242}
    process_module.port_ownership = lambda pids: ({5000}, {5000})

    module = process_module.ProcessUdpNetworkModule(["fake-game.exe"])
    try:
        module.set_keepalive_size(1)
        module.activate(Mode.FREEZE)
        check("handle opened explicitly", opened and "5000" in opened[-1])
        check("filter scoped to process port", opened and opened[-1] != "udp")

        received.put(FakePacket(True, 40000, 5000, b"\x01\x02\x03"))
        received.put(FakePacket(False, 5000, 53640, b"\x03\x04\x05\x06"))
        received.put(FakePacket(True, 40000, 5000, b"\xaa"))
        time.sleep(0.7)
        check("inbound dropped", module.packets_held == 1, str(module.packets_held))
        check("outbound re-injected", len(sent) == 2, str(len(sent)))
        check("keep-alive size forwarded", any(packet.payload == b"\xaa" for packet in sent))
        check("packets counted", module.packets_seen == 3, str(module.packets_seen))

        received.put(FakePacket(False, 5000, 53640, b"\x05\x06\x07\x08\x09"))
        time.sleep(0.4)
        check("outbound still passes", len(sent) == 3, str(len(sent)))

        started = time.monotonic()
        module.deactivate()
        stop_ms = (time.monotonic() - started) * 1000
        check("stop is fast", stop_ms < 700, f"{stop_ms:.0f} ms")
        check("worker stopped", module._worker is None and not module.is_active)

        for _ in range(3):
            started = time.monotonic()
            module.activate(Mode.FREEZE)
            module.deactivate()
            cycle_ms = (time.monotonic() - started) * 1000
            check("start/stop cycle", cycle_ms < 900, f"{cycle_ms:.0f} ms")
    finally:
        module.deactivate()
        process_module.is_admin, process_module.pids_for_processes, process_module.port_ownership = original
        sys.modules.pop("pydivert", None)


def test_real_driver() -> None:
    """Open a real WinDivert handle for an unused port.

    Without elevation this must fail with a typed error (no silent success);
    when elevated it opens and closes without touching any traffic.
    """
    print("win diverts driver")
    import core.network.process_module as process_module

    original = (
        process_module.is_admin,
        process_module.pids_for_processes,
        process_module.port_ownership,
    )
    process_module.is_admin = lambda: True
    process_module.pids_for_processes = lambda names: {os.getpid()}
    process_module.port_ownership = lambda pids: ({65123}, {65123})
    module = process_module.ProcessUdpNetworkModule(["python.exe"])
    try:
        try:
            module.activate(Mode.FREEZE)
            check("driver opens when elevated", module.is_active)
        except NetworkError as exc:
            check("driver failure is typed", exc.code == "driver", exc.code)
        finally:
            module.deactivate()
    finally:
        process_module.is_admin, process_module.pids_for_processes, process_module.port_ownership = original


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

    from ui.app import GhostWireApp
    from ui.dialogs import AdminDialog, HotkeyDialog, ProcessPickerDialog
    from ui.dialogs.tools_dialog import HistoryDialog, MaintenanceDialog
    from ui.dialogs.traffic_lab import TrafficLabDialog
    from unittest.mock import patch

    errors: list[str] = []
    tkinter.Tk.report_callback_exception = lambda t, v, tb: errors.append(
        "".join(traceback.format_exception(t, v, tb))
    )

    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ):
        os.environ["APPDATA"] = tmp
        os.environ["GHOSTWIRE_CONFIG"] = str(Path(tmp) / "config.json")
        os.environ["GHOSTWIRE_NO_ELEVATE"] = "1"
        app = GhostWireApp()
        app.report_callback_exception = tkinter.Tk.report_callback_exception

        def pump(count: int = 12) -> None:
            for _ in range(count):
                app.update()
                time.sleep(0.02)

        try:
            pump(30)
            check("compact width", app.winfo_width() == 420, str(app.winfo_width()))
            check("compact height", app.winfo_height() <= 500, str(app.winfo_height()))
            check("strip is readable", int(app.dashboard.network_text.cget("height")) >= 22)
            app.set_keepalive_size("9999")
            pump(3)
            check("9999 accepted by UI", app.settings.keepalive_size == 9999, str(app.settings.keepalive_size))
            app.set_keepalive_size("10000")
            pump(3)
            check("10000 rejected by UI", app.settings.keepalive_size == 9999, str(app.settings.keepalive_size))
            app.set_keepalive_size("180")
            pump(3)
            check("author attribution", app.author_link.cget("text") == "by v33z10(vatrushki)")
            check("dashboard visible", app.dashboard.winfo_ismapped())
            check("status label", app.dashboard.status_label.cget("text") in {"IDLE", "ОЖИДАНИЕ"})
            check("keep-alive field", app.dashboard.keepalive_size_entry.get() == "180")
            check("network strip filled", bool(app.dashboard.network_text.cget("text")))
            check(
                "elevate shown without admin",
                app.dashboard.elevate_button.winfo_ismapped() == (not is_admin()),
            )

            app.set_language("ru")
            pump()
            check("instant retranslation", app.dashboard.action_button.cget("text") == "Запустить")
            profiler = app.dashboard.profile_button
            check("translated profiler button", profiler.cget("text") == f"Замер ({PROFILE_SECONDS}с)")
            app.set_language("en")
            pump()
            check("switch back", app.dashboard.action_button.cget("text") == "Start")

            app.set_keepalive_size("16")
            release_profile = threading.Event()

            def sample_profile(mode, on_started, *, minimum_threshold):
                assert mode is app.controller.mode
                assert minimum_threshold == 16
                on_started(time.monotonic() + PROFILE_SECONDS)
                if not release_profile.wait(3):
                    raise TimeoutError("The UI did not finish checking the countdown.")
                return PacketSizeProfile(96, 32, 12)

            network = app.controller.network
            with patch.object(app, "is_elevated", return_value=True), patch.object(
                network, "profile_packet_size", side_effect=sample_profile
            ):
                profiler.invoke()
                pump(4)
                check("profiler counts down while disabled",
                      profiler.cget("state") == "disabled" and profiler.cget("text") == f"{PROFILE_SECONDS}s...")
                app.toggle_session()
                check("filter start blocks during profiling", not app.is_starting and not app.controller.is_active)
                release_profile.set()
                pump(5)
                check("profiler raises the threshold to cover regular signals",
                      app.dashboard.keepalive_size_entry.get() == "32" and app._config.load().keepalive_size == 32)
                check("profiler is enabled again", profiler.cget("state") == "normal")
            for name, result, message in (
                ("empty", PacketSizeProfile(0), app.ui.t("profiler.no_packets")),
                ("no small payloads", PacketSizeProfile(96), app.ui.t("profiler.no_small_packets")),
            ):
                with patch.object(app, "is_elevated", return_value=True), patch.object(
                    network, "profile_packet_size", return_value=result
                ), patch.object(app, "show_toast") as notify:
                    profiler.invoke()
                    pump(5)
                    check(f"{name} profile leaves the saved threshold and shows a notice",
                          app.dashboard.keepalive_size_entry.get() == "32"
                          and app._config.load().keepalive_size == 32
                          and notify.call_args.args == (message, "info"))
            for name, result, message in (
                ("high bypass", PacketSizeProfile(6238, 48, 6032), "profiler.saved"),
                ("fallback", PacketSizeProfile(96, 64, 5, fallback=True), "profiler.saved_fallback"),
            ):
                with patch.object(app, "is_elevated", return_value=True), patch.object(
                    network, "profile_packet_size", return_value=result
                ), patch.object(app, "show_toast") as notify:
                    profiler.invoke()
                    pump(5)
                    check(f"{name} profile applies the threshold and reports the projected bypass",
                          app.dashboard.keepalive_size_entry.get() == str(result.threshold)
                          and app._config.load().keepalive_size == result.threshold
                          and notify.call_args.args == (
                              app.ui.t(message, threshold=result.threshold,
                                       count=result.bypass_count, total=result.packet_count), "success"
                          ))
            suggestion = PacketSizeProfile(96, 64, 12, proposed_threshold=16, proposed_bypass_count=4)
            with patch.object(app, "is_elevated", return_value=True), patch.object(
                network, "profile_packet_size", return_value=suggestion
            ), patch.object(app, "show_toast") as notify:
                profiler.invoke()
                pump(5)
                check("a lower estimate displays its own projected bypass",
                      app.dashboard.profile_suggestion_row.winfo_ismapped()
                      and app.dashboard.profile_suggestion_label.cget("text")
                      == app.ui.t("profiler.suggestion", threshold=16, count=4, total=96))
                check("a lower estimate preserves the current threshold until applied",
                      app.dashboard.keepalive_size_entry.get() == "64" and app._config.load().keepalive_size == 64)
                app.dashboard.profile_apply_button.invoke()
                pump(5)
                check("applying the lower estimate saves the exact measured threshold",
                      app.dashboard.keepalive_size_entry.get() == "16" and app._config.load().keepalive_size == 16
                      and not app.dashboard.profile_suggestion_row.winfo_ismapped()
                      and notify.call_args.args == (
                          app.ui.t("profiler.saved", threshold=16, count=4, total=96), "success"
                      ))
            app.set_keepalive_size("180")

            app.set_mini(True)
            pump(10)
            check("mini height", app.winfo_height() <= 80, str(app.winfo_height()))
            check("mini visible", app._mini_status.winfo_ismapped())
            app.set_mini(False)
            pump(10)
            check("restored height", app.winfo_height() >= 380, str(app.winfo_height()))

            app.show_view("settings")
            pump(20)
            check("settings visible", app.settings_view.winfo_ismapped())
            check("language control synced", app.settings_view.language_control.get() == "EN")
            check("process field filled", "RobloxPlayerBeta" in app.settings_view.process_entry.get())
            with patch("ui.app.os.startfile") as open_folder:
                app.open_log_folder()
                check("open logs uses the user log directory",
                      open_folder.called and Path(open_folder.call_args.args[0]) == Path(tmp) / "GhostWire" / "logs")
            with patch("ui.app.webbrowser.open") as open_author:
                app.author_link.invoke()
                check("author link opens the GitHub profile", open_author.call_args.args == ("https://github.com/v33z10",))
            app.show_view("control")
            pump()

            import ui.app as app_module

            manifest_path = Path(tmp) / "install.json"
            manifest_path.write_text('{"always_admin": false}', encoding="utf-8")
            original_manifest = app_module.install_manifest
            app_module.install_manifest = lambda: manifest_path
            no_elevate: list[bool] = []
            original_elevate = app.request_elevation
            app.request_elevation = lambda quiet=False: no_elevate.append(quiet)
            try:
                app._auto_request_admin()
                check("manifest can disable auto elevation", no_elevate == [])
            finally:
                app.request_elevation = original_elevate
                app_module.install_manifest = original_manifest

            os.environ.pop("GHOSTWIRE_NO_ELEVATE", None)
            called: list[bool] = []
            original_request = app.request_elevation
            app.request_elevation = lambda quiet=False: called.append(quiet)
            try:
                with patch.object(app_module, "is_admin", return_value=False):
                    app._auto_request_admin()
                check("auto elevation requested", called == [True])
            finally:
                app.request_elevation = original_request
                os.environ["GHOSTWIRE_NO_ELEVATE"] = "1"

            app.set_network_module("null")
            pump(5)
            manifest_path.write_text('{"always_admin": true}', encoding="utf-8")
            with patch.object(app_module, "install_manifest", return_value=manifest_path), patch.object(
                app_module, "is_admin", return_value=False
            ), patch.dict(os.environ):
                os.environ.pop("GHOSTWIRE_NO_ELEVATE", None)
                requests = []
                with patch.object(app, "request_elevation", side_effect=lambda quiet: requests.append(quiet)):
                    app._auto_request_admin()
                check("installed preference requests administrator approval", requests == [True])
            app.toggle_session()
            pump(10)
            check("session starts from UI", app.controller.is_active)
            check("status identifies simulation", app.dashboard.status_label.cget("text") == "SIMULATION")
            app.set_mode("teleport")
            check("active hint follows mode", "Teleport" in app.dashboard.status_hint.cget("text"))
            app.toggle_session()
            pump(10)
            check("session stops from UI", not app.controller.is_active)
            check("completed session recorded", app.history.records[-1].reason == "manual")

            diagnostic = MaintenanceDialog(app)
            pump(6)
            check("diagnostics omits private paths", "GhostWire" not in diagnostic._report and "\\" not in diagnostic._report)
            diagnostic.close()
            pump(5)
            history = HistoryDialog(app)
            pump(7)
            check("history graph contains actual samples", len(history._chart.find_all()) >= 5)
            history.close()
            pump(5)

            dialog = HotkeyDialog(app, app, ["ctrl"], on_saved=lambda combo: None)
            pump(10)
            check("hotkey dialog", dialog.winfo_exists())
            check("modifier-only savable", dialog._save_button.cget("state") == "normal")
            dialog.close()
            pump(4)

            dialog = ProcessPickerDialog(app, app, on_picked=lambda name: None)
            pump(8)
            check("process picker", dialog.winfo_exists())
            dialog.close()
            pump(4)

            dialog = AdminDialog(app, app)
            pump(6)
            check("admin dialog", dialog.winfo_exists())
            if sys.platform == "win32":
                import ctypes

                user32 = ctypes.windll.user32
                user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                user32.GetWindow.restype = ctypes.c_void_p
                user32.ShowWindowAsync.argtypes = [ctypes.c_void_p, ctypes.c_int]
                user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
                root_hwnd = int(app.frame(), 0)
                dialog_hwnd = int(dialog.frame(), 0)
                check("admin dialog belongs to the taskbar window", user32.GetWindow(dialog_hwnd, 4) == root_hwnd)
                check("admin dialog uses the main app icon", dialog.iconbitmap() == app.iconbitmap())
                check("admin dialog holds the grab while visible", app.grab_current() is dialog)
                user32.ShowWindowAsync(root_hwnd, 6)  # SW_MINIMIZE
                pump()
                check("minimize hides the owned dialog", app.state() == "iconic" and not user32.IsWindowVisible(dialog_hwnd))
                check("hidden admin dialog releases its grab", app.grab_current() is None)
                user32.ShowWindowAsync(root_hwnd, 9)  # SW_RESTORE
                pump()
                dialog_hwnd = int(dialog.frame(), 0)  # Tk can recreate the dialog's native wrapper.
                check("restore returns to the visible admin dialog", app.state() == "normal" and user32.IsWindowVisible(dialog_hwnd))
                check("restored admin dialog is still owned", user32.GetWindow(dialog_hwnd, 4) == root_hwnd)
                check("restored admin dialog has the grab again", app.grab_current() is dialog)
            dialog.close()
            pump(4)

            import customtkinter as ctk

            for scale in (1.25, 1.5, 2.0):
                ctk.set_widget_scaling(scale)
                ctk.set_window_scaling(scale)
                pump(12)
                right_edge = app.author_link.winfo_rootx() + app.author_link.winfo_width()
                check(f"author link fits at {scale:.0%}", right_edge <= app.mini_button.winfo_rootx())
            ctk.set_widget_scaling(1)
            ctk.set_window_scaling(1)
            pump(6)
            if sys.platform == "win32":
                app.geometry("+30000+30000")
                pump(25)
                check("window returns from outside the monitor", app.winfo_x() < 30000 and app.winfo_y() < 30000)

            lab = TrafficLabDialog(app)
            pump(10)
            lab._use_preset(app.ui.t("lab.preset_variable"))
            lab._key_mode.set(app.ui.t("lab.hold"))
            lab._press(None)
            pump(17)
            check("UDP lab chart updates in its own window", lab._chart.winfo_ismapped() and bool(lab._samples))
            check("UDP lab shows the per-packet payload in each direction",
                  [lab._chart.master.grid_slaves(row=row, column=1)[0].cget("text") for row in (1, 2)]
                  == [app.ui.t("lab.byte_count", size=size) for size in (64, 96)])
            session = lab._session
            check("UDP lab has a queue with the jitter preset", session is not None and session.stats.queued > 0)
            if sys.platform == "win32":
                hud = lab._hud
                check("UDP lab HUD is visible", hud is not None and hud.winfo_viewable())
                if hud is not None:
                    user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
                    user32.GetWindowLongW.restype = ctypes.c_long
                    styles = user32.GetWindowLongW(int(hud.frame(), 0), -20)
                    check("UDP lab HUD is layered, click-through and nonactivating",
                          styles & 0x08080020 == 0x08080020, hex(styles))
            lab._release(None)
            check("UDP lab Hold releases the queue and closes the HUD",
                  lab._session is None and lab._hud is None and session is not None and session.stats.released > 0)
            lab._name.insert(0, "Local test")
            lab._save_profile()
            check("UDP lab saves a named profile", app._config.load().lab_profiles.get("Local test", {}).get("jitter") == 200)
            seconds = lab._fields["seconds"]
            seconds.delete(0, "end")
            seconds.insert(0, "1")
            lab._key_mode.set(app.ui.t("lab.toggle"))
            lab._press(None)
            lab._press(None)
            lab._release(None)
            check("UDP lab Toggle ignores repeats and survives key release", lab._session is not None)
            pump(55)
            check("UDP lab stops automatically", lab._session is None and lab._status.cget("text") == app.ui.t("lab.timeout"))
            lab.close()
            pump(12)
            check("no callback errors", not errors, str(errors[:1])[-1400:])
        finally:
            try:
                app._on_close()
            except Exception:
                pass
        os.environ.pop("GHOSTWIRE_CONFIG", None)
        os.environ.pop("GHOSTWIRE_NO_ELEVATE", None)


def test_installer_ui() -> None:
    from unittest.mock import patch

    import customtkinter as ctk

    from core import uninstall
    from installer import installer

    def children(widget):
        for child in widget.winfo_children():
            yield child
            yield from children(child)

    mainloop = ctk.CTk.mainloop

    def close(root) -> None:
        for callback in root.tk.splitlist(root.tk.call("after", "info")):
            root.after_cancel(callback)
        root.destroy()

    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp).resolve() / "old-install"
        directory.mkdir()
        manifest = directory / "install.json"
        manifest.write_text('{"version":"1.5.4","always_admin":false,"installed_at":"2026-12-01T10:00:00"}')
        (directory / "GhostWire.exe").write_bytes(b"fixture")
        settings = directory / "config.json"
        settings.write_text("{}")

        def inspect_window(root) -> None:
            deadline = time.monotonic() + 4

            def verify_removed() -> None:
                if manifest.exists() and time.monotonic() < deadline:
                    root.after(100, verify_removed)
                    return
                check("installer Remove preserves the old settings", not manifest.exists() and settings.is_file())
                close(root)

            def verify() -> None:
                check("installer window is visible", root.state() == "normal" and root.winfo_viewable())
                widgets = list(children(root))
                check("installer removes the old administrator option", not any(
                    isinstance(widget, ctk.CTkCheckBox) and widget.cget("text") in {
                        "Запрашивать права администратора при запуске",
                        "Request administrator rights when GhostWire opens",
                    } for widget in widgets
                ))
                check("installer offers to reinstall an existing copy", any(
                    isinstance(widget, ctk.CTkButton) and widget.cget("text") in {"Reinstall", "Переустановить"}
                    for widget in widgets
                ))
                remove = next((widget for widget in widgets if isinstance(widget, ctk.CTkButton)
                               and widget.cget("text") in {"Remove", "Удалить"}), None)
                check("installer has a Remove button", remove is not None)
                if remove is not None:
                    remove.invoke()
                root.after(100, verify_removed)

            root.after(300, verify)
            mainloop(root)

        with patch.object(ctk.CTk, "mainloop", inspect_window), patch(
            "tkinter.messagebox.askyesno", return_value=True
        ), patch("tkinter.messagebox.showerror") as error, patch.object(
            uninstall, "remove_legacy_task"
        ), patch.object(uninstall, "remove_registration"):
            installer.gui_main(installer.parse_args(["--dir", str(directory)]))
        check("installer Remove reported no error", not error.called)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", action="store_true", help="also run the window smoke test")
    parser.add_argument("--driver", action="store_true", help="also open a native WinDivert handle")
    args = parser.parse_args()

    test_settings()
    test_paths()
    test_updates()
    test_config()
    test_hotkeys()
    test_i18n()
    test_controller()
    test_udp_table()
    test_process_module()
    test_process_loop()
    if args.driver:
        test_real_driver()
    test_no_emoji()
    if args.ui:
        if sys.platform == "win32":
            test_installer_ui()
        test_ui()

    print(f"\n{PASSED} passed, {FAILED} failed")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
