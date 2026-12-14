# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from runpy import run_path

from PyInstaller.utils.hooks import collect_data_files

PROJECT = Path(SPECPATH).parent
VERSION = run_path(str(PROJECT / "core" / "version.py"))["VERSION"]
APP = PROJECT / "dist" / f"GhostWire-{VERSION}-NoTemp"
HELPER = PROJECT / "dist" / "GhostWireHelper"

a = Analysis(
    [str(PROJECT / "installer" / "installer.py")],
    pathex=[str(PROJECT)],
    binaries=[],
    datas=[
        (str(APP / "GhostWire.exe"), "payload"),
        (str(APP / "_internal"), "payload/_internal"),
        (str(HELPER / "GhostWireHelper.exe"), "payload"),
        (str(HELPER / "_ghostwire_helper"), "payload/_ghostwire_helper"),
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
    [],
    exclude_binaries=True,
    name="GhostWire-Setup",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    # The outer Setup launcher requests UAC. This component requires an
    # elevated token for installation and removal, checked in main().
    disable_windowed_traceback=False,
    icon=str(PROJECT / "assets" / "app.ico"),
)

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="GhostWire-Setup")
