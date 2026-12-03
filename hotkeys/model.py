"""Shortcut tokens: parsing, canonical ordering and display."""

from __future__ import annotations

from typing import Iterable

__all__ = [
    "MODIFIERS",
    "MOUSE_TOKENS",
    "parse_combo",
    "canonical",
    "ordered_tokens",
    "is_modifier",
    "is_mouse",
    "token_from_text",
]

MODIFIERS = ("ctrl", "alt", "shift", "win")
MOUSE_TOKENS = ("mouse_left", "mouse_right", "mouse_middle", "mouse_x1", "mouse_x2")

_NAMED_TOKENS = {
    "space",
    "enter",
    "esc",
    "tab",
    "backspace",
    "delete",
    "insert",
    "home",
    "end",
    "pageup",
    "pagedown",
    "up",
    "down",
    "left",
    "right",
    "printscreen",
    "pause",
    "capslock",
}

_ALIASES = {
    "control": "ctrl",
    "ctl": "ctrl",
    "strg": "ctrl",
    "windows": "win",
    "super": "win",
    "meta": "win",
    "cmd": "win",
    "escape": "esc",
    "return": "enter",
    "del": "delete",
    "ins": "insert",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "prior": "pageup",
    "next": "pagedown",
    "spacebar": "space",
    "print": "printscreen",
    "prtsc": "printscreen",
    "lmb": "mouse_left",
    "leftclick": "mouse_left",
    "rmb": "mouse_right",
    "rightclick": "mouse_right",
    "mmb": "mouse_middle",
    "middleclick": "mouse_middle",
    "mouseleft": "mouse_left",
    "mouseright": "mouse_right",
    "mousemiddle": "mouse_middle",
    "mouse4": "mouse_x1",
    "mouse5": "mouse_x2",
    "xbutton1": "mouse_x1",
    "xbutton2": "mouse_x2",
}

def is_modifier(token: str) -> bool:
    return token in MODIFIERS


def is_mouse(token: str) -> bool:
    return token.startswith("mouse_")


def token_from_text(raw: str) -> str | None:
    """Normalise one textual token, or ``None`` when it is not a key."""
    token = raw.strip().lower()
    if not token:
        return None
    token = _ALIASES.get(token, token)
    if token in MODIFIERS or token in MOUSE_TOKENS or token in _NAMED_TOKENS:
        return token
    if len(token) == 1 and (token.isalpha() or token.isdigit()):
        return token
    if token.startswith("f") and token[1:].isdigit():
        number = int(token[1:])
        if 1 <= number <= 24:
            return f"f{number}"
    if token.startswith("numpad") and token[6:].isdigit():
        return token
    return None


def parse_combo(text: str) -> frozenset[str] | None:
    """Parse ``"Ctrl+Shift+G"`` into tokens. Returns ``None`` for empty input."""
    if not text or not text.strip():
        return None
    tokens: set[str] = set()
    for chunk in text.replace(" ", "").split("+"):
        if not chunk:
            continue
        token = token_from_text(chunk)
        if token is None:
            return None
        tokens.add(token)
    return frozenset(tokens) if tokens else None


def ordered_tokens(tokens: Iterable[str]) -> list[str]:
    """Modifiers first, then regular keys, then mouse buttons."""
    return sorted(
        set(tokens),
        key=lambda token: (
            0 if token in MODIFIERS else (2 if is_mouse(token) else 1),
            MODIFIERS.index(token) if token in MODIFIERS else 0,
            MOUSE_TOKENS.index(token) if token in MOUSE_TOKENS else 0,
            token,
        ),
    )


def canonical(tokens: Iterable[str] | None) -> str:
    """Stable ``ctrl+shift+g`` representation used in ``config.json``."""
    if not tokens:
        return ""
    return "+".join(ordered_tokens(tokens))
