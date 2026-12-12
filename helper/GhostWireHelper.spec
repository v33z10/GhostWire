# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

PROJECT = Path(SPECPATH).parent

a = Analysis(
    [str(PROJECT / "helper" / "helper.py")],
    pathex=[str(PROJECT), str(PROJECT / "helper")],
    binaries=[],
    datas=[],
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
    contents_directory="_ghostwire_helper",
    name="GhostWireHelper",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(PROJECT / "assets" / "app.ico"),
)

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="GhostWireHelper")
