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

from .model import is_modifier, parse_combo
from .vkmap import token_from_button, token_from_key

LOG = logging.getLogger(__name__)

__all__ = ["HotkeyEngine"]


class HotkeyEngine:
    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
        self._lock = threading.RLock()
        self._pressed: set[str] = set()
        self._combo: frozenset[str] | None = None
        self._strict = True
        self._enabled = True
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

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            self._fired = False

    @property
    def combo_tokens(self) -> frozenset[str] | None:
        with self._lock:
            return self._combo

    @property
    def is_running(self) -> bool:
        return self._running

    # ------------------------------------------------------------- lifecycle
    def start(self) -> bool:
        if self._running:
            return True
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
            self._fired = False

    # -------------------------------------------------------------- handlers
    def _handle_key_press(self, key) -> None:  # noqa: ANN001
        token = token_from_key(key)
        if token:
            self._press(token)

    def _handle_key_release(self, key) -> None:  # noqa: ANN001
        token = token_from_key(key)
        if token:
            self._release(token)

    def _handle_click(self, _x: int, _y: int, button, pressed: bool) -> None:  # noqa: ANN001
        token = token_from_button(button)
        if not token:
            return
        if pressed:
            self._press(token)
        else:
            self._release(token)

    def _press(self, token: str) -> None:
        with self._lock:
            self._pressed.add(token)
            should_fire = self._evaluate()
            if should_fire:
                self._fired = True
        if should_fire:
            self._fire()

    def _release(self, token: str) -> None:
        with self._lock:
            self._pressed.discard(token)
            if self._fired and (self._combo is None or not (self._combo & self._pressed)):
                self._fired = False

    def _evaluate(self) -> bool:
        """Caller must hold the lock."""
        if not self._enabled or self._fired or self._combo is None:
            return False
        if not self._combo.issubset(self._pressed):
            return False
        if self._strict and self._pressed != self._combo:
            return False
        # A shortcut made of modifiers only would fire on every modifier press.
        if all(is_modifier(token) for token in self._combo):
            return False
        return True

    def _fire(self) -> None:
        try:
            self._on_trigger()
        except Exception:  # noqa: BLE001 - callback errors must not kill the listener
            LOG.exception("hotkey callback failed")
