# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

PROJECT = Path(SPECPATH).parent

a = Analysis(
    [str(PROJECT / "installer" / "installer.py")],
    pathex=[str(PROJECT), str(PROJECT / "installer")],
    binaries=[],
    datas=[
        (str(PROJECT / "dist" / "GhostWire.exe"), "payload"),
        (str(PROJECT / "dist" / "GhostWireHelper.exe"), "payload"),
        (str(PROJECT / "assets" / "app.ico"), "assets"),
        (str(PROJECT / "assets" / "app.png"), "assets"),
    ]
    + collect_data_files("customtkinter"),
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="GhostWire-Setup",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(PROJECT / "assets" / "app.ico"),
)
