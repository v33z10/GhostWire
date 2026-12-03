"""Byte-pattern helpers shared by the keep-alive UI and network backends."""

from __future__ import annotations

import re

__all__ = ["parse_pattern", "format_pattern", "is_valid_pattern"]

_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")


def _split_hex(chunk: str) -> list[str]:
    """Split one chunk (``0x1F``, ``1F`` or ``1F2BA0``) into byte pairs."""
    body = chunk[2:] if chunk.lower().startswith("0x") else chunk
    if not body:
        raise ValueError("empty byte")
    if not _HEX_RE.match(body):
        raise ValueError(f"not a hex byte: {chunk}")
    if len(body) % 2:
        raise ValueError(f"odd number of hex digits: {chunk}")
    return [body[index : index + 2] for index in range(0, len(body), 2)]


def parse_pattern(text: str) -> bytes:
    """Parse ``"0x1F 0x2B A0"`` (or ``"1f2ba0"``) into raw bytes.

    Raises ``ValueError`` with a human readable reason on malformed input.
    """
    cleaned = text.strip().replace(",", " ").replace(";", " ")
    if not cleaned:
        raise ValueError("empty pattern")
    tokens: list[str] = []
    for chunk in cleaned.split():
        tokens.extend(_split_hex(chunk))
    if not tokens:
        raise ValueError("empty pattern")
    return bytes(int(token, 16) for token in tokens)


def format_pattern(raw: bytes) -> str:
    return " ".join(f"0x{byte:02X}" for byte in raw)


def is_valid_pattern(text: str) -> bool:
    try:
        parse_pattern(text)
    except ValueError:
        return False
    return True
