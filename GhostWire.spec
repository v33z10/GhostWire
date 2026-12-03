# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build definition for GhostWire (single-file executable).

Build:
    python -m PyInstaller --noconfirm --clean GhostWire.spec

Output:
    dist/GhostWire.exe
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

PROJECT = Path(SPECPATH)

datas = [
    (str(PROJECT / "assets"), "assets"),
    (str(PROJECT / "locales"), "locales"),
]
datas += collect_data_files("customtkinter")
datas += collect_data_files("pydivert")

hiddenimports = collect_submodules("pynput") + ["pygame", "pydivert"]

a = Analysis(
    [str(PROJECT / "main.py")],
    pathex=[str(PROJECT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter.test", "unittest", "pydoc_data"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="GhostWire",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(PROJECT / "assets" / "app.ico"),
)
