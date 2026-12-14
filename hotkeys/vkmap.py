"""Windows virtual-key codes -> GhostWire tokens.

Virtual keys are layout independent, which matters for game shortcuts: a
German or Russian layout must still trigger ``ctrl+shift+g`` reliably.
"""

from __future__ import annotations

__all__ = ["token_from_vk", "token_from_key", "token_from_button"]

_VK: dict[int, str] = {
    0x08: "backspace",
    0x09: "tab",
    0x0D: "enter",
    0x13: "pause",
    0x14: "capslock",
    0x1B: "esc",
    0x20: "space",
    0x21: "pageup",
    0x22: "pagedown",
    0x23: "end",
    0x24: "home",
    0x25: "left",
    0x26: "up",
    0x27: "right",
    0x28: "down",
    0x2C: "printscreen",
    0x2D: "insert",
    0x2E: "delete",
    0x5B: "win",
    0x5C: "win",
    0x5D: "win",
    0x90: "capslock",
    0x91: "pause",
    0xA0: "shift",
    0xA1: "shift",
    0xA2: "ctrl",
    0xA3: "ctrl",
    0xA4: "alt",
    0xA5: "alt",
}

for _digit in range(10):
    _VK[0x60 + _digit] = f"numpad{_digit}"
for _index, _name in enumerate(("multiply", "add", "separator", "subtract", "decimal", "divide")):
    _VK[0x6A + _index] = f"numpad{_name}"
for _function in range(1, 25):
    _VK[0x6F + _function] = f"f{_function}"


def token_from_vk(vk: int | None) -> str | None:
    if vk is None:
        return None
    if vk in _VK:
        return _VK[vk]
    if 0x30 <= vk <= 0x39:  # top-row digits
        return chr(vk)
    if 0x41 <= vk <= 0x5A:  # letters
        return chr(vk).lower()
    return None


def key_identity(key) -> int | None:
    vk = getattr(key, "vk", None)
    if vk is None:
        vk = getattr(getattr(key, "value", None), "vk", None)
    return vk


def token_from_key(key) -> str | None:  # noqa: ANN001 - pynput type is optional
    """Convert a ``pynput`` keyboard event to a token."""
    try:
        vk = key_identity(key)
        token = token_from_vk(vk)
        if token:
            return token
        char = getattr(key, "char", None)
        if isinstance(char, str) and len(char) == 1:
            lowered = char.lower()
            if lowered.isalnum():
                return lowered
    except Exception:  # noqa: BLE001 - never let a listener thread die
        return None
    return None


def token_from_button(button) -> str | None:  # noqa: ANN001 - pynput type is optional
    name = getattr(button, "name", None)
    # Left/right clicks are reserved for the interface (Save, Cancel and so on).
    if name in {"middle", "x1", "x2"}:
        return f"mouse_{name}"
    return None
