"""GhostWire per-user installer.

Silent mode is used by the build tests:

    GhostWire-Setup.exe --silent --dir C:\\Temp\\GhostWire --no-desktop --no-startmenu --no-registry --no-launch
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

from version import VERSION

APP_NAME = "GhostWire"
PUBLISHER = "v33z10"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"
CREATE_NO_WINDOW = 0x08000000

BASE = Path(__file__).resolve().parent
PROJECT = BASE.parent


def enable_dark_titlebar(root) -> None:  # noqa: ANN001
    """Ask DWM for the dark title bar; falls back silently on old Windows."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        for attribute in (20, 19):  # Win11, then Win10
            result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
            if result == 0:
                break
    except Exception:  # pragma: no cover
        pass


def payload_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "payload"
    return PROJECT / "dist"


def resource(relative: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / relative
    return PROJECT / relative


def default_install_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Programs" / APP_NAME


def desktop_dir() -> Path:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
        ) as key:
            return Path(winreg.QueryValueEx(key, "Desktop")[0])
    except OSError:
        return Path.home() / "Desktop"


def start_menu_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def close_running_app() -> None:
    for image in ("GhostWire.exe",):
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", image],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
                check=False,
            )
        except OSError:
            pass


def create_shortcut(link: Path, target: Path, workdir: Path, admin: bool) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    link.unlink(missing_ok=True)
    script = f"""$ErrorActionPreference = 'Stop'
$ws = New-Object -ComObject WScript.Shell
$shortcut = $ws.CreateShortcut('{str(link).replace("'", "''")}')
$shortcut.TargetPath = '{str(target).replace("'", "''")}'
$shortcut.WorkingDirectory = '{str(workdir).replace("'", "''")}'
$shortcut.IconLocation = '{str(target).replace("'", "''")},0'
$shortcut.Description = 'GhostWire'
$shortcut.Save()
if (${'true' if admin else 'false'}) {{
    $bytes = [IO.File]::ReadAllBytes('{str(link).replace("'", "''")}')
    if ($bytes.Length -gt 0x15) {{
        $bytes[0x15] = $bytes[0x15] -bor 0x20
        [IO.File]::WriteAllBytes('{str(link).replace("'", "''")}', $bytes)
    }}
}}
"""
    with tempfile.NamedTemporaryFile(
        "w", suffix=".ps1", delete=False, encoding="utf-8-sig"
    ) as handle:
        handle.write(script)
        script_path = handle.name
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                script_path,
            ],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())
    finally:
        Path(script_path).unlink(missing_ok=True)


def write_uninstall_entry(install_dir: Path, target: Path, helper: Path) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
        winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
        winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(target))
        winreg.SetValueEx(
            key,
            "UninstallString",
            0,
            winreg.REG_SZ,
            f'"{helper}" --uninstall',
        )
        winreg.SetValueEx(
            key,
            "QuietUninstallString",
            0,
            winreg.REG_SZ,
            f'"{helper}" --uninstall --silent',
        )
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)


def install(
    install_dir: Path,
    *,
    desktop: bool,
    start_menu: bool,
    admin: bool,
    launch: bool,
    registry: bool = True,
) -> None:
    payload = payload_dir()
    app_source = payload / "GhostWire.exe"
    helper_source = payload / "GhostWireHelper.exe"
    if not app_source.is_file() or not helper_source.is_file():
        raise RuntimeError("Installer payload is incomplete.")

    install_dir = install_dir.expanduser().resolve()
    install_dir.mkdir(parents=True, exist_ok=True)
    close_running_app()

    target = install_dir / "GhostWire.exe"
    helper = install_dir / "GhostWireHelper.exe"
    shutil.copy2(app_source, target)
    shutil.copy2(helper_source, helper)
    (install_dir / "install.json").write_text(
        (
            "{\n"
            f'  "version": "{VERSION}",\n'
            f'  "always_admin": {str(admin).lower()},\n'
            f'  "installed_at": "{time.strftime("%Y-%m-%dT%H:%M:%S")}"\n'
            "}\n"
        ),
        encoding="utf-8",
    )

    if desktop:
        create_shortcut(desktop_dir() / f"{APP_NAME}.lnk", target, install_dir, admin)
    else:
        (desktop_dir() / f"{APP_NAME}.lnk").unlink(missing_ok=True)
    if start_menu:
        create_shortcut(start_menu_dir() / f"{APP_NAME}.lnk", target, install_dir, admin)
    else:
        (start_menu_dir() / f"{APP_NAME}.lnk").unlink(missing_ok=True)

    if registry:
        write_uninstall_entry(install_dir, target, helper)

    if launch:
        subprocess.Popen([str(target)], cwd=str(install_dir), close_fds=True)


# ------------------------------------------------------------------------- CLI
def parse_args(argv: list[str]) -> dict:
    options = {
        "silent": False,
        "dir": default_install_dir(),
        "desktop": True,
        "startmenu": True,
        "admin": True,
        "launch": True,
        "registry": True,
    }
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--silent":
            options["silent"] = True
        elif arg == "--dir" and index + 1 < len(argv):
            options["dir"] = Path(argv[index + 1])
            index += 1
        elif arg == "--no-desktop":
            options["desktop"] = False
        elif arg == "--no-startmenu":
            options["startmenu"] = False
        elif arg == "--no-admin":
            options["admin"] = False
        elif arg == "--no-launch":
            options["launch"] = False
        elif arg == "--no-registry":
            options["registry"] = False
        index += 1
    return options


def silent_main(options: dict) -> int:
    try:
        install(
            options["dir"],
            desktop=options["desktop"],
            start_menu=options["startmenu"],
            admin=options["admin"],
            launch=options["launch"],
            registry=options["registry"],
        )
    except Exception as exc:  # noqa: BLE001
        print(f"install failed: {exc}", file=sys.stderr)
        return 1
    print(f"installed to {options['dir']}")
    return 0


# -------------------------------------------------------------------------- UI
def gui_main(options: dict) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox

    bg = "#0B0D10"
    surface = "#171C22"
    text = "#F0F2F5"
    muted = "#A3AAB3"
    accent = "#FF8A3D"

    root = tk.Tk()
    root.title(f"GhostWire {VERSION} Setup")
    root.geometry("560x1")
    root.resizable(False, False)
    root.configure(bg=bg)
    icon = resource("assets/app.ico")
    if icon.is_file():
        try:
            root.iconbitmap(str(icon))
        except tk.TclError:
            pass

    def label(parent, value: str, size: int = 10, color: str = text, weight: str = "normal"):
        return tk.Label(
            parent,
            text=value,
            bg=bg,
            fg=color,
            font=("Segoe UI", size, weight),
            anchor="w",
            justify="left",
        )

    tk.Label(
        root, text="GhostWire", bg=bg, fg=text, font=("Segoe UI Black", 22)
    ).pack(anchor="w", padx=24, pady=(18, 0))
    label(root, f"Version {VERSION}  ·  by {PUBLISHER}", 10, muted).pack(
        anchor="w", padx=24, pady=(0, 12)
    )

    form = tk.Frame(root, bg=bg)
    form.pack(fill="x", padx=24)
    label(form, "Install folder", 10, muted).pack(anchor="w")
    path_row = tk.Frame(form, bg=bg)
    path_row.pack(fill="x", pady=(4, 10))
    path_var = tk.StringVar(value=str(options["dir"]))
    entry = tk.Entry(
        path_row,
        textvariable=path_var,
        bg=surface,
        fg=text,
        insertbackground=text,
        relief="flat",
        font=("Segoe UI", 10),
    )
    entry.pack(side="left", fill="x", expand=True, ipady=6)

    def browse() -> None:
        chosen = filedialog.askdirectory(initialdir=path_var.get() or str(Path.home()))
        if chosen:
            path_var.set(chosen)

    tk.Button(
        path_row,
        text="Browse",
        command=browse,
        bg=surface,
        fg=text,
        activebackground="#232A32",
        activeforeground=text,
        relief="flat",
        padx=12,
        pady=5,
    ).pack(side="left", padx=(8, 0))

    desktop_var = tk.BooleanVar(value=options["desktop"])
    start_var = tk.BooleanVar(value=options["startmenu"])
    admin_var = tk.BooleanVar(value=options["admin"])
    launch_var = tk.BooleanVar(value=options["launch"])

    def check(value: str, variable: tk.BooleanVar, color: str = text):
        return tk.Checkbutton(
            root,
            text=value,
            variable=variable,
            bg=bg,
            fg=color,
            activebackground=bg,
            activeforeground=text,
            selectcolor=surface,
            anchor="w",
            font=("Segoe UI", 10),
            highlightthickness=0,
            bd=0,
        )

    check("Create a desktop shortcut", desktop_var).pack(anchor="w", padx=24, pady=1)
    check("Create a Start Menu shortcut", start_var).pack(anchor="w", padx=24, pady=1)
    check(
        "Always run as administrator (shortcut includes UAC)",
        admin_var,
        accent,
    ).pack(anchor="w", padx=24, pady=1)
    check("Launch GhostWire after installation", launch_var).pack(
        anchor="w", padx=24, pady=1
    )
    taskbar_note = label(
        root,
        "Windows does not allow apps to pin themselves to the taskbar. After installation, "
        "open the Start Menu, right-click GhostWire and choose Pin to taskbar.",
        9,
        muted,
    )
    taskbar_note.configure(wraplength=512)
    taskbar_note.pack(anchor="w", padx=24, pady=(8, 4))

    status = label(root, "", 10, muted)
    status.pack(anchor="w", padx=24, pady=(6, 0))

    buttons = tk.Frame(root, bg=bg)
    buttons.pack(fill="x", padx=24, pady=12)
    install_button = tk.Button(
        buttons,
        text="Install",
        bg=accent,
        fg="#1A0F06",
        activebackground="#FFA05E",
        activeforeground="#1A0F06",
        relief="flat",
        font=("Segoe UI", 10, "bold"),
        padx=22,
        pady=8,
        command=lambda: do_install(),
    )
    install_button.pack(side="right")

    def do_install() -> None:
        install_button.configure(state="disabled")
        status.configure(text="Installing...", fg=muted)
        root.update_idletasks()
        try:
            install(
                Path(path_var.get()),
                desktop=desktop_var.get(),
                start_menu=start_var.get(),
                admin=admin_var.get(),
                launch=launch_var.get(),
                registry=options["registry"],
            )
        except Exception as exc:  # noqa: BLE001
            status.configure(text=f"Install failed: {exc}", fg="#F87171")
            install_button.configure(state="normal")
            messagebox.showerror("GhostWire", f"Install failed:\n{exc}")
            return
        status.configure(text="Installed successfully.", fg="#3ED598")
        root.update_idletasks()
        root.after(900, root.destroy)

    root.update_idletasks()
    height = max(380, root.winfo_reqheight())
    root.geometry(f"560x{height}")
    enable_dark_titlebar(root)
    root.update_idletasks()
    enable_dark_titlebar(root)
    root.mainloop()
    return 0


def main() -> int:
    options = parse_args(sys.argv[1:])
    if options["silent"]:
        return silent_main(options)
    return gui_main(options)


if __name__ == "__main__":
    raise SystemExit(main())
