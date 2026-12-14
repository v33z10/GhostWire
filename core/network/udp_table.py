"""Windows UDP endpoint table, grouped by owning process.

Game clients send their match traffic over UDP from a handful of ephemeral
local ports. Reading the system endpoint table (``GetExtendedUdpTable``) gives
us those ports for a process without opening a handle to it and without
touching the game itself - which is exactly what the WinDivert filter needs.
"""

from __future__ import annotations

import ctypes
import socket
import struct
from ctypes import POINTER, byref, c_void_p, sizeof
from ctypes import wintypes
from dataclasses import dataclass
from typing import Iterable

from .base import NetworkError

__all__ = [
    "UdpEndpoint",
    "list_udp_endpoints",
    "ports_for_pids",
    "pids_for_processes",
    "udp_process_summary",
]

AF_INET = 2
AF_INET6 = 23
UDP_TABLE_OWNER_PID = 1
ERROR_INSUFFICIENT_BUFFER = 122


class _MIB_UDPROW_OWNER_PID(ctypes.Structure):
    _fields_ = [
        ("dwLocalAddr", wintypes.DWORD),
        ("dwLocalPort", wintypes.DWORD),
        ("dwOwningPid", wintypes.DWORD),
    ]


class _MIB_UDP6ROW_OWNER_PID(ctypes.Structure):
    _fields_ = [
        ("ucLocalAddr", ctypes.c_ubyte * 16),
        ("dwLocalScopeId", wintypes.DWORD),
        ("dwLocalPort", wintypes.DWORD),
        ("dwOwningPid", wintypes.DWORD),
    ]


@dataclass(frozen=True, slots=True)
class UdpEndpoint:
    address: str
    port: int
    pid: int
    family: int = AF_INET


def _get_extended_udp_table(family: int) -> bytes | None:
    """Return the raw table buffer for ``family`` or ``None`` when unavailable."""
    if hasattr(ctypes, "windll"):
        api = ctypes.windll.iphlpapi.GetExtendedUdpTable
    else:  # pragma: no cover - non-Windows import guard
        return None
    api.argtypes = [
        c_void_p,
        POINTER(wintypes.DWORD),
        wintypes.BOOL,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.DWORD,
    ]
    api.restype = wintypes.DWORD

    size = wintypes.DWORD(0)
    api(None, byref(size), False, family, UDP_TABLE_OWNER_PID, 0)
    if size.value == 0:
        return None
    buffer = ctypes.create_string_buffer(size.value)
    result = api(buffer, byref(size), False, family, UDP_TABLE_OWNER_PID, 0)
    if result != 0:
        # A growing table between the two calls: retry once with the new size.
        if result != ERROR_INSUFFICIENT_BUFFER:
            return None
        buffer = ctypes.create_string_buffer(size.value)
        result = api(buffer, byref(size), False, family, UDP_TABLE_OWNER_PID, 0)
        if result != 0:
            return None
    return buffer.raw


def list_udp_endpoints(include_ipv6: bool = True, *, require_complete: bool = False) -> list[UdpEndpoint]:
    """Enumerate every UDP endpoint on the machine alongside its owning PID."""
    endpoints: list[UdpEndpoint] = []

    raw = _get_extended_udp_table(AF_INET)
    if require_complete and raw is None:
        raise NetworkError("Windows could not read the IPv4 UDP table.", code="endpoints")
    if raw:
        count = ctypes.c_uint32.from_buffer_copy(raw, 0).value
        row_size = sizeof(_MIB_UDPROW_OWNER_PID)
        offset = sizeof(wintypes.DWORD)
        for index in range(count):
            row = _MIB_UDPROW_OWNER_PID.from_buffer_copy(raw, offset + index * row_size)
            port = socket.ntohs(row.dwLocalPort & 0xFFFF)
            if port == 0:
                continue
            address = socket.inet_ntoa(struct.pack("=I", row.dwLocalAddr))
            endpoints.append(UdpEndpoint(address, port, int(row.dwOwningPid), AF_INET))

    if include_ipv6:
        raw6 = _get_extended_udp_table(AF_INET6)
        if require_complete and raw6 is None:
            raise NetworkError("Windows could not read the IPv6 UDP table.", code="endpoints")
        if raw6:
            count = ctypes.c_uint32.from_buffer_copy(raw6, 0).value
            row_size = sizeof(_MIB_UDP6ROW_OWNER_PID)
            offset = sizeof(wintypes.DWORD)
            for index in range(count):
                row = _MIB_UDP6ROW_OWNER_PID.from_buffer_copy(raw6, offset + index * row_size)
                port = socket.ntohs(row.dwLocalPort & 0xFFFF)
                if port == 0:
                    continue
                address_bytes = bytes(row.ucLocalAddr)
                try:
                    address = socket.inet_ntop(socket.AF_INET6, address_bytes)
                except OSError:  # pragma: no cover - malformed row
                    address = "::"
                endpoints.append(UdpEndpoint(address, port, int(row.dwOwningPid), AF_INET6))

    return endpoints


def ports_for_pids(pids: Iterable[int]) -> set[int]:
    """Local UDP ports owned by ``pids``."""
    wanted = {int(pid) for pid in pids}
    if not wanted:
        return set()
    return {endpoint.port for endpoint in list_udp_endpoints() if endpoint.pid in wanted}


def port_ownership(pids: set[int]) -> tuple[set[int], set[int]]:
    """Return all selected ports and the ports owned by the selection alone."""
    if not pids:
        return set(), set()
    selected, other = set(), set()
    for endpoint in list_udp_endpoints(require_complete=True):
        (selected if endpoint.pid in pids else other).add(endpoint.port)
    return selected, selected - other


def pids_for_processes(names: Iterable[str]) -> set[int]:
    """Resolve process image names (case-insensitive) to PIDs."""
    wanted = {name.strip().lower() for name in names if name and name.strip()}
    if not wanted:
        return set()
    try:
        import psutil  # noqa: PLC0415 - optional at import time
    except ImportError as exc:
        raise NetworkError("Process discovery requires psutil.", code="dependency") from exc

    pids: set[int] = set()
    for process in psutil.process_iter(["pid", "name"]):
        try:
            name = (process.info.get("name") or "").lower()
        except Exception:  # noqa: BLE001 - process disappeared
            continue
        if name in wanted:
            pids.add(int(process.info["pid"]))
    return pids


def udp_process_summary() -> list[dict]:
    """Processes that currently own UDP sockets, sorted by socket count.

    Returns ``[{"name": "RobloxPlayerBeta.exe", "pids": {...}, "sockets": 3}]``.
    Used by the process picker so the target never has to be guessed.
    """
    try:
        import psutil  # noqa: PLC0415
    except ImportError as exc:
        raise NetworkError("Process discovery requires psutil.", code="dependency") from exc

    by_pid: dict[int, set[int]] = {}
    for endpoint in list_udp_endpoints():
        by_pid.setdefault(endpoint.pid, set()).add(endpoint.port)

    summary: dict[str, dict] = {}
    for pid, ports in by_pid.items():
        try:
            name = psutil.Process(pid).name()
        except Exception:  # noqa: BLE001 - process exited meanwhile
            continue
        if not name:
            continue
        entry = summary.setdefault(name, {"name": name, "pids": set(), "sockets": set()})
        entry["pids"].add(pid)
        entry["sockets"].update(ports)

    result = [
        {"name": item["name"], "pids": item["pids"], "sockets": len(item["sockets"])}
        for item in summary.values()
    ]
    result.sort(key=lambda item: (-item["sockets"], item["name"].lower()))
    return result
