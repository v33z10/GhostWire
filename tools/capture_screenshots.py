"""Capture documentation screenshots from a live GhostWire window.

Usage: python tools/capture_screenshots.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import ImageGrab  # noqa: E402

from ui.app import GhostWireApp  # noqa: E402


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ghostwire-screenshots-") as directory, patch.dict(
        os.environ, APPDATA=directory, GHOSTWIRE_CONFIG=str(Path(directory) / "config.json"),
        GHOSTWIRE_NO_ELEVATE="1",
    ):
        capture()


def capture() -> None:
    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)
    app = GhostWireApp()
    app.attributes("-topmost", True)

    def pump(ticks: int = 25) -> None:
        for _ in range(ticks):
            app.update()
            time.sleep(0.03)

    def shot(name: str, widget=None) -> None:
        target = widget or app
        app.update_idletasks()
        x, y = target.winfo_rootx(), target.winfo_rooty()
        w, h = target.winfo_width(), target.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(docs / name)
        print(f"{name}: {w}x{h}")

    pump(40)
    shot("screenshot-control-dark.png")
    app.set_language("ru")
    pump(30)
    shot("screenshot-control-ru.png")
    app.set_language("en")
    pump(20)

    app.show_view("settings")
    pump(30)
    shot("screenshot-settings.png")
    app.show_view("control")
    pump(15)

    app.set_mini(True)
    pump(25)
    shot("screenshot-mini.png")
    app.set_mini(False)
    pump(15)

    from ui.dialogs import HotkeyDialog, ProcessPickerDialog

    dialog = HotkeyDialog(app, app, ["ctrl", "shift", "g"], on_saved=lambda combo: None)
    dialog.attributes("-topmost", True)
    pump(25)
    shot("screenshot-dialog-hotkey.png", dialog)
    dialog.close()
    pump(10)

    demo = [
        {"name": "LocalUdpTest.exe", "pids": {4288}, "sockets": 3},
        {"name": "GhostWire.exe", "pids": {6120}, "sockets": 2},
        {"name": "NetworkMonitor.exe", "pids": {6816, 6820}, "sockets": 2},
    ]
    with patch("ui.dialogs.process_dialog.udp_process_summary", return_value=demo):
        dialog = ProcessPickerDialog(app, app, on_picked=lambda name: None)
        dialog.attributes("-topmost", True)
        pump(25)
        shot("screenshot-dialog-process.png", dialog)
        dialog.close()
    pump(10)

    app._on_close()
    print("done")


if __name__ == "__main__":
    main()
