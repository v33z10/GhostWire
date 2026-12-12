# -*- mode: python ; coding: utf-8 -*-
"""Onedir build for environments that block PyInstaller temp extraction.

Build:
    python -m PyInstaller --noconfirm --clean GhostWireNoTemp.spec

Output:
    dist/GhostWire-1.5.4-NoTemp/GhostWire.exe
"""

from pathlib import Path
from runpy import run_path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

PROJECT = Path(SPECPATH)
VERSION = run_path(str(PROJECT / "installer" / "version.py"))["VERSION"]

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
    [],
    exclude_binaries=True,
    name="GhostWire",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(PROJECT / "assets" / "app.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=f"GhostWire-{VERSION}-NoTemp",
)
