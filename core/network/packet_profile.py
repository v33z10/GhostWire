"""Estimate a Keep-Alive payload threshold from the timing of observed UDP."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from itertools import pairwise
from statistics import median
from typing import Any

from core.models import Mode

PROFILE_SECONDS = 20
_MAX_PAYLOAD = 512
_MAX_SERIES = 4096
_MAX_ARRIVALS = 32
_MIN_ARRIVALS = 4
_MIN_PERIOD_SECONDS = 0.25
_PERIOD_TOLERANCE = 0.25

_Series = tuple[str, int, str, int, bool, int]


@dataclass(frozen=True, slots=True)
class PacketSizeProfile:
    packet_count: int
    threshold: int | None = None
    bypass_count: int = 0
    fallback: bool = False
    proposed_threshold: int | None = None
    proposed_bypass_count: int = 0


class PacketSizeSampler:
    def __init__(self, mode: Mode) -> None:
        self._mode = mode
        self._sizes: defaultdict[bool, Counter[int]] = defaultdict(Counter)
        self._arrivals: dict[_Series, deque[float]] = {}

    def observe(self, packet: Any, received_at: float) -> None:
        inbound = packet.is_inbound
        if self._mode is Mode.FREEZE and not inbound:
            return
        size = len(packet.payload or b"")
        self._sizes[inbound][size] += 1
        if not 0 < size <= _MAX_PAYLOAD:
            return

        key = (packet.src_addr, packet.src_port, packet.dst_addr, packet.dst_port, inbound, size)
        arrivals = self._arrivals.get(key)
        if arrivals is None:
            if len(self._arrivals) >= _MAX_SERIES:
                return
            arrivals = self._arrivals[key] = deque(maxlen=_MAX_ARRIVALS)
        arrivals.append(received_at)

    def result(self, minimum_threshold: int = 1) -> PacketSizeProfile:
        packet_count = sum(sizes.total() for sizes in self._sizes.values())
        candidates: dict[bool, int] = {}
        for (*_, inbound, size), arrivals in self._arrivals.items():
            if _is_periodic(arrivals):
                candidates[inbound] = max(candidates.get(inbound, 0), size)

        fallback = candidates.keys() != self._sizes.keys()
        for inbound, sizes in self._sizes.items():
            if inbound in candidates:
                continue
            typical = max(
                (size for size in sizes if 0 < size <= _MAX_PAYLOAD),
                key=lambda size: (sizes[size], -size),
                default=None,
            )
            if typical is not None:
                candidates[inbound] = typical
        if not candidates:
            return PacketSizeProfile(packet_count)

        estimated_threshold = max(candidates.values())
        threshold = max(estimated_threshold, minimum_threshold)
        lower_estimate = estimated_threshold < threshold
        return PacketSizeProfile(
            packet_count, threshold, self._count_bypassed(threshold), fallback,
            proposed_threshold=estimated_threshold if lower_estimate else None,
            proposed_bypass_count=self._count_bypassed(estimated_threshold) if lower_estimate else 0,
        )

    def _count_bypassed(self, threshold: int) -> int:
        return sum(
            count
            for sizes in self._sizes.values()
            for size, count in sizes.items()
            if 0 < size <= threshold
        )


def _is_periodic(arrivals: deque[float]) -> bool:
    if len(arrivals) < _MIN_ARRIVALS:
        return False
    intervals = [right - left for left, right in pairwise(arrivals)]
    period = median(intervals)
    if period < _MIN_PERIOD_SECONDS:
        return False
    regular = sum(abs(interval - period) <= period * _PERIOD_TOLERANCE for interval in intervals)
    return regular * 4 >= len(intervals) * 3
