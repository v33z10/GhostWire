"""Capture a shortcut from real input (used by the record dialog)."""

from __future__ import annotations

import logging
import threading
from typing import Callable

from .model import canonical, ordered_tokens
from .vkmap import key_identity, token_from_button, token_from_key

LOG = logging.getLogger(__name__)

__all__ = ["ComboRecorder"]


class ComboRecorder:
    """Collects everything pressed until the user lets go of all keys.

    ``on_update(tokens)`` fires on every press/release with the best guess so
    far; ``on_complete(tokens)`` fires once all keys are released.
    """

    def __init__(
        self,
        on_update: Callable[[list[str]], None] | None = None,
        on_complete: Callable[[list[str]], None] | None = None,
    ) -> None:
        self._on_update = on_update or (lambda tokens: None)
        self._on_complete = on_complete or (lambda tokens: None)
        self._lock = threading.RLock()
        self._held: set[int | str] = set()
        self._peak: set[str] = set()
        self._keyboard_listener = None
        self._mouse_listener = None
        self._running = False
        self.last_error: str | None = None

    @property
    def peak(self) -> list[str]:
        with self._lock:
            return ordered_tokens(self._peak)

    def start(self) -> bool:
        if self._running:
            return True
        try:
            from pynput import keyboard, mouse  # noqa: PLC0415 - optional dependency

            self._keyboard_listener = keyboard.Listener(
                on_press=self._on_key_press, on_release=self._on_key_release
            )
            self._mouse_listener = mouse.Listener(on_click=self._on_click)
            self._keyboard_listener.start()
            self._mouse_listener.start()
            self._running = True
            self.last_error = None
            return True
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            LOG.warning("recorder unavailable: %s", exc)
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

    # -------------------------------------------------------------- handlers
    def _on_key_press(self, key) -> None:  # noqa: ANN001
        token = token_from_key(key)
        if token:
            self._press(token, key_identity(key))

    def _on_key_release(self, key) -> None:  # noqa: ANN001
        token = token_from_key(key)
        if token:
            self._release(token, key_identity(key))

    def _on_click(self, _x: int, _y: int, button, pressed: bool) -> None:  # noqa: ANN001
        token = token_from_button(button)
        if not token:
            return
        if pressed:
            self._press(token)
        else:
            self._release(token)

    def _press(self, token: str, identity: int | None = None) -> None:
        with self._lock:
            self._held.add(token if identity is None else identity)
            self._peak.add(token)
            snapshot = ordered_tokens(self._peak)
        self._notify_update(snapshot)

    def _release(self, token: str, identity: int | None = None) -> None:
        with self._lock:
            self._held.discard(token if identity is None else identity)
            finished = not self._held and bool(self._peak)
            snapshot = ordered_tokens(self._peak)
            if finished:
                self._peak.clear()
        if finished:
            self._notify_complete(snapshot)
        else:
            self._notify_update(snapshot)

    def _notify_update(self, tokens: list[str]) -> None:
        try:
            self._on_update(tokens)
        except Exception:  # noqa: BLE001
            LOG.exception("recorder update callback failed")

    def _notify_complete(self, tokens: list[str]) -> None:
        try:
            self._on_complete(tokens)
        except Exception:  # noqa: BLE001
            LOG.exception("recorder completion callback failed")


def combo_label(tokens: list[str]) -> str:
    """Convenience for logging / debug output."""
    return canonical(tokens)
