"""Global shortcut engine (keyboard + mouse) with strict-mode semantics.

Strict mode: the combination only fires when the pressed set is exactly the
combination — every other key must be released first. Loose mode fires as soon
as the combination is a subset of what is held, which allows pressing the
shortcut while ``W`` is still down.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable

from .model import parse_combo
from .vkmap import key_identity, token_from_button, token_from_key

LOG = logging.getLogger(__name__)

__all__ = ["HotkeyEngine"]


class HotkeyEngine:
    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
        self._lock = threading.RLock()
        self._pressed: dict[int | str, str] = {}
        self._combo: frozenset[str] | None = None
        self._strict = True
        self._enabled = True
        self._stop_combo: frozenset[str] | None = None
        self._stop_trigger: Callable[[], None] | None = None
        self._stop_fired = False
        self._test_trigger: Callable[[], None] | None = None
        self._fired = False
        self._keyboard_listener = None
        self._mouse_listener = None
        self._running = False
        self.last_error: str | None = None

    # ------------------------------------------------------------- controls
    def set_combo(self, combo: str | None) -> None:
        parsed = parse_combo(combo or "")
        with self._lock:
            self._combo = parsed
            self._fired = False

    def set_strict(self, strict: bool) -> None:
        with self._lock:
            self._strict = bool(strict)
            self._fired = False
            self._stop_fired = False

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            self._fired = False
            self._stop_fired = False

    def set_stop_combo(self, combo: str, callback: Callable[[], None]) -> None:
        with self._lock:
            self._stop_combo = parse_combo(combo)
            self._stop_trigger = callback
            self._stop_fired = False

    def set_test_callback(self, callback: Callable[[], None] | None) -> None:
        with self._lock:
            self._test_trigger = callback
            self._fired = self._stop_fired = False

    @property
    def combo_tokens(self) -> frozenset[str] | None:
        with self._lock:
            return self._combo

    @property
    def is_running(self) -> bool:
        return self._running and all(
            listener is not None and listener.is_alive()
            for listener in (self._keyboard_listener, self._mouse_listener)
        )

    # ------------------------------------------------------------- lifecycle
    def start(self) -> bool:
        if self.is_running:
            return True
        if self._running:
            self.stop()
        try:
            from pynput import keyboard, mouse  # noqa: PLC0415 - optional dependency

            self._keyboard_listener = keyboard.Listener(
                on_press=self._handle_key_press,
                on_release=self._handle_key_release,
            )
            self._mouse_listener = mouse.Listener(on_click=self._handle_click)
            self._keyboard_listener.start()
            self._mouse_listener.start()
            self._running = True
            self.last_error = None
            return True
        except Exception as exc:  # noqa: BLE001 - missing dependency or OS refusal
            self.last_error = str(exc)
            LOG.warning("hotkey listeners unavailable: %s", exc)
            self.stop()
            return False

    def stop(self) -> None:
        for listener in (self._keyboard_listener, self._mouse_listener):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:  # noqa: BLE001
                    pass
        self._keyboard_listener = None
        self._mouse_listener = None
        self._running = False
        with self._lock:
            self._pressed.clear()
            self._fired = self._stop_fired = False

    # -------------------------------------------------------------- handlers
    def _handle_key_press(self, key) -> None:  # noqa: ANN001
        token = token_from_key(key)
        if token:
            self._press(token, key_identity(key))

    def _handle_key_release(self, key) -> None:  # noqa: ANN001
        token = token_from_key(key)
        if token:
            self._release(token, key_identity(key))

    def _handle_click(self, _x: int, _y: int, button, pressed: bool) -> None:  # noqa: ANN001
        token = token_from_button(button)
        if not token:
            return
        if pressed:
            self._press(token)
        else:
            self._release(token)

    def _press(self, token: str, identity: int | None = None) -> None:
        with self._lock:
            self._pressed[token if identity is None else identity] = token
            pressed = set(self._pressed.values())
            callback = None
            if self._enabled and not self._test_trigger and not self._stop_fired and self._matches(self._stop_combo, pressed):
                self._stop_fired = True
                callback = self._stop_trigger
            elif (self._enabled or self._test_trigger) and not self._fired and self._matches(self._combo, pressed):
                self._fired = True
                callback = self._test_trigger or self._on_trigger
        if callback is not None:
            self._fire(callback)

    def _release(self, token: str, identity: int | None = None) -> None:
        with self._lock:
            self._pressed.pop(token if identity is None else identity, None)
            pressed = set(self._pressed.values())
            if not (self._combo and self._combo & pressed):
                self._fired = False
            if not (self._stop_combo and self._stop_combo & pressed):
                self._stop_fired = False

    def _matches(self, combo: frozenset[str] | None, pressed: set[str]) -> bool:
        return combo is not None and combo.issubset(pressed) and (not self._strict or pressed == combo)

    def _fire(self, callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception:  # noqa: BLE001 - callback errors must not kill the listener
            LOG.exception("hotkey callback failed")
