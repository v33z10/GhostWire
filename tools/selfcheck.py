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
import re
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
        raise NetworkError("boom")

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
    """Mimics the tiny part of ``pynput.keyboard.Key`` the engine reads."""

    def __init__(self, vk: int) -> None:
        self.vk = vk
        self.char = None


def test_settings() -> None:
    print("settings")
    settings = Settings()
    check("defaults sane", settings.language == "en" and settings.mode == "freeze")
    check("hotkey default", settings.hotkey == "ctrl+shift+g")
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
        }
    )
    check("invalid language rejected", broken.language == "en")
    check("invalid theme rejected", broken.theme == "dark")
    check("invalid mode rejected", broken.mode == "freeze")
    check("seconds clamped", broken.auto_shutdown_seconds == 3600)
    check("patterns filtered", broken.keepalive_bytes == ["0x1F"])
    check("geometry rejected", broken.window_geometry == "")
    check("bool coerced", broken.always_on_top is False)

    clone = settings.copy()
    clone.keepalive_bytes.append("0xAA")
    check("copy is deep", settings.keepalive_bytes != clone.keepalive_bytes)


def test_config() -> None:
    print("config")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        manager = ConfigManager(path)
        check("missing file -> defaults", manager.load().language == "en")

        original = Settings(language="ru", mode="teleport", keepalive_bytes=["0x04 0x00"])
        check("save succeeds", manager.save(original))
        loaded = manager.load()
        check("language roundtrip", loaded.language == "ru")
        check("mode roundtrip", loaded.mode == "teleport")
        check("patterns roundtrip", loaded.keepalive_bytes == ["0x04 0x00"])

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

    # Keyboard virtual keys must map independently of the layout.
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
    check(
        "combo label localised",
        i18n.format_combo(["ctrl", "shift", "g"]) == "Ctrl + Shift + G",
    )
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
    check("catalog key parity", set(catalogs["en"]) == set(catalogs["ru"]),
          str(set(catalogs["en"]) ^ set(catalogs["ru"]))[:200])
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

    settings2 = Settings(auto_shutdown_enabled=False)
    failing = Controller(settings2, FailingNetwork(), FakeAudio(), emit=events.append)
    check("network failure handled", failing.start() is False)
    check("failure event", events[-1][0] == "error")

    # Mode + keep-alive propagation.
    network2 = NullNetworkModule()
    controller2 = Controller(
        Settings(keepalive_enabled=True), network2, FakeAudio()
    )
    controller2.set_keepalive_bytes(["0x1F 0x2B", "bad"])
    check("patterns forwarded", network2.pattern_count == 1)
    controller2.set_mode(Mode.TELEPORT)
    check("mode forwarded", network2.mode is Mode.TELEPORT)


EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U0000FE0F\U00002B00-\U00002BFF]"
)


def test_no_emoji() -> None:
    print("emoji policy")
    offenders: list[str] = []
    for path in list(ROOT.rglob("*.py")) + list(ROOT.rglob("*.json")) + list(ROOT.rglob("*.md")):
        if ".venv" in path.parts or "build" in path.parts or "docs" in path.parts:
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

    app = GhostWireApp()
    app.report_callback_exception = tkinter.Tk.report_callback_exception

    def pump(count: int = 12) -> None:
        for _ in range(count):
            app.update()
            time.sleep(0.02)

    try:
        pump(30)
        check("window sized", app.winfo_width() > 900 and app.winfo_height() > 650)
        check("dashboard visible", app.dashboard.winfo_ismapped())
        check("status label", app.dashboard.status_label.cget("text") in {"IDLE", "ОЖИДАНИЕ"})
        check("sound assets", app.ui.icons.exists("play") and app.ui.icons.exists("freeze"))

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

        app.show_view("settings")
        pump(15)
        check("settings visible", app.settings_view.winfo_ismapped())
        check("language control synced", app.settings_view.language_control.get() == "EN")

        app.show_view("control")
        pump()

        # Session lifecycle through the real controller and null module.
        app.settings.auto_shutdown_enabled = False
        app.toggle_session()
        pump(10)
        check("session starts from UI", app.controller.is_active)
        check("status shows ACTIVE", app.dashboard.status_label.cget("text") == "ACTIVE")
        app.toggle_session()
        pump(10)
        check("session stops from UI", not app.controller.is_active)

        # Dialogs construct and dispose without leaving listeners behind.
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
    test_no_emoji()
    if args.ui:
        test_ui()

    print(f"\n{PASSED} passed, {FAILED} failed")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
