"""Give the Windows taskbar and installed shortcuts the same application ID."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
from uuid import UUID

APP_USER_MODEL_ID = "v33z10.GhostWire"


def window_work_area(x: int, y: int, width: int, height: int) -> tuple[int, int, int, int]:
    """Return the usable desktop rectangle nearest the supplied window."""
    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                    ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

    user = ctypes.windll.user32
    user.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
    user.MonitorFromRect.restype = wintypes.HANDLE
    user.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    rect = wintypes.RECT(x, y, x + width, y + height)
    monitor = user.MonitorFromRect(ctypes.byref(rect), 2)
    info = MonitorInfo(ctypes.sizeof(MonitorInfo))
    if not monitor or not user.GetMonitorInfoW(monitor, ctypes.byref(info)):
        raise ctypes.WinError()
    return info.work.left, info.work.top, info.work.right, info.work.bottom

_Guid = ctypes.c_char * 16
_IID_PROPERTY_STORE = _Guid.from_buffer_copy(UUID("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99").bytes_le)


class _PropertyKey(ctypes.Structure):
    _fields_ = [("format_id", _Guid), ("property_id", ctypes.c_uint32)]


class _PropVariant(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint16),
        ("reserved", ctypes.c_uint16 * 3),
        ("value", ctypes.c_void_p * 2),
    ]


_APP_ID_KEY = _PropertyKey(UUID("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3").bytes_le, 5)


def set_process_app_id() -> None:
    ctypes.oledll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)


def set_shortcut_app_id(path: Path) -> None:
    ole32 = ctypes.oledll.ole32
    ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
    try:
        store = ctypes.c_void_p()
        ctypes.oledll.shell32.SHGetPropertyStoreFromParsingName(
            str(path), None, 2, ctypes.byref(_IID_PROPERTY_STORE), ctypes.byref(store)  # GPS_READWRITE
        )
        methods = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(methods[2])
        try:
            set_value = ctypes.WINFUNCTYPE(
                ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(_PropertyKey), ctypes.POINTER(_PropVariant)
            )(methods[6])
            commit = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(methods[7])
            identifier = ctypes.create_unicode_buffer(APP_USER_MODEL_ID)
            value = _PropVariant(type=31)  # VT_LPWSTR, kept alive by identifier.
            value.value[0] = ctypes.addressof(identifier)
            set_value(store, ctypes.byref(_APP_ID_KEY), ctypes.byref(value))
            commit(store)
        finally:
            release(store)
    finally:
        ctypes.windll.ole32.CoUninitialize()
