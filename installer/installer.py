"""GhostWire per-user installer.

Dark rounded UI, per-user install, desktop/Start Menu shortcuts, optional
no-UAC administrator mode via a Windows scheduled task, uninstall.exe and
an entry in Apps & Features.

Silent mode for tests/deployment:

    GhostWire-Setup.exe --silent --dir C:\\Temp\\GhostWire --no-desktop --no-startmenu --no-admin --no-registry --no-launch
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
TASK_NAME = "GhostWire"
PUBLISHER = "v33z10"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"
CREATE_NO_WINDOW = 0x08000000

BASE = Path(__file__).resolve().parent
PROJECT = BASE.parent

BG = "#07080A"
SURFACE = "#171C22"
SURFACE_HIGH = "#232A32"
BORDER = "#3A434D"
TEXT = "#F0F2F5"
MUTED = "#A3AAB3"
ACCENT = "#FF8A3D"
ACCENT_HOVER = "#FFA05E"
DANGER = "#F87171"
SUCCESS = "#3ED598"


def payload_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "payload"
    return PROJECT / "dist"


def resource(relative: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / relative
    return PROJECT / relative


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # pragma: no cover
        return False


def enable_dark_titlebar(root) -> None:  # noqa: ANN001
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        for attribute in (20, 19):
            if (
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
                )
                == 0
            ):
                break
    except Exception:  # pragma: no cover
        pass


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


# ------------------------------------------------------------------- shortcuts
def create_shortcut(
    link: Path,
    target: Path,
    workdir: Path,
    *,
    arguments: str = "",
    icon: Path | None = None,
    admin_flag: bool = False,
) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    link.unlink(missing_ok=True)
    icon_path = icon or target
    script = f"""$ErrorActionPreference = 'Stop'
$ws = New-Object -ComObject WScript.Shell
$shortcut = $ws.CreateShortcut('{str(link).replace("'", "''")}')
$shortcut.TargetPath = '{str(target).replace("'", "''")}'
$shortcut.Arguments = '{arguments.replace("'", "''")}'
$shortcut.WorkingDirectory = '{str(workdir).replace("'", "''")}'
$shortcut.IconLocation = '{str(icon_path).replace("'", "''")},0'
$shortcut.Description = 'GhostWire'
$shortcut.Save()
if (${'true' if admin_flag else 'false'}) {{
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


# ------------------------------------------------------------- administrator task
def register_admin_task(app: Path, workdir: Path) -> None:
    """Register a highest-privilege interactive task, then launch without UAC."""
    script = f"""$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute '{str(app).replace("'", "''")}' -WorkingDirectory '{str(workdir).replace("'", "''")}'
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName '{TASK_NAME}' -Action $action -Principal $principal -Settings $settings -Force | Out-Null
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
            raise RuntimeError(
                "Could not create the administrator task: "
                + result.stderr.decode("utf-8", "replace").strip()
            )
    finally:
        Path(script_path).unlink(missing_ok=True)


def delete_admin_task() -> None:
    try:
        subprocess.run(
            ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
    except OSError:
        pass


# -------------------------------------------------------------------- registry
def write_uninstall_entry(install_dir: Path, target: Path, uninstaller: Path) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, VERSION)
        winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
        winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(target))
        command = f'"{uninstaller}" --uninstall --dir "{install_dir}"'
        winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, command)
        winreg.SetValueEx(
            key, "QuietUninstallString", 0, winreg.REG_SZ, command + " --silent"
        )
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)


# ---------------------------------------------------------------------- install
def install(
    install_dir: Path,
    *,
    desktop: bool,
    start_menu: bool,
    admin_mode: bool,
    launch: bool,
    registry: bool = True,
) -> None:
    payload = payload_dir()
    app_source = payload / "GhostWire.exe"
    helper_source = payload / "GhostWireHelper.exe"
    if not app_source.is_file() or not helper_source.is_file():
        raise RuntimeError("Installer payload is incomplete.")
    if admin_mode and not is_admin():
        raise RuntimeError("Administrator permissions are required for this option.")

    install_dir = install_dir.expanduser().resolve()
    install_dir.mkdir(parents=True, exist_ok=True)
    close_running_app()

    target = install_dir / "GhostWire.exe"
    helper = install_dir / "GhostWireHelper.exe"
    uninstaller = install_dir / "uninstall.exe"
    shutil.copy2(app_source, target)
    shutil.copy2(helper_source, helper)
    shutil.copy2(helper_source, uninstaller)

    if admin_mode:
        register_admin_task(target, install_dir)
    else:
        delete_admin_task()

    (install_dir / "install.json").write_text(
        (
            "{\n"
            f'  "version": "{VERSION}",\n'
            f'  "always_admin": {str(admin_mode).lower()},\n'
            f'  "installed_at": "{time.strftime("%Y-%m-%dT%H:%M:%S")}"\n'
            "}\n"
        ),
        encoding="utf-8",
    )

    shortcut_target = helper if admin_mode else target
    shortcut_args = f'--launch --task {TASK_NAME} --target "{target}"' if admin_mode else ""
    if desktop:
        create_shortcut(
            desktop_dir() / f"{APP_NAME}.lnk",
            shortcut_target,
            install_dir,
            arguments=shortcut_args,
            icon=target,
        )
    else:
        (desktop_dir() / f"{APP_NAME}.lnk").unlink(missing_ok=True)
    if start_menu:
        create_shortcut(
            start_menu_dir() / f"{APP_NAME}.lnk",
            shortcut_target,
            install_dir,
            arguments=shortcut_args,
            icon=target,
        )
    else:
        (start_menu_dir() / f"{APP_NAME}.lnk").unlink(missing_ok=True)

    if registry:
        write_uninstall_entry(install_dir, target, uninstaller)

    if launch:
        if admin_mode:
            subprocess.Popen(
                [str(helper), "--launch", "--task", TASK_NAME, "--target", str(target)],
                cwd=str(install_dir),
                close_fds=True,
            )
        else:
            subprocess.Popen([str(target)], cwd=str(install_dir), close_fds=True)


# ------------------------------------------------------------------------- CLI
def parse_args(argv: list[str]) -> dict:
    options = {
        "silent": False,
        "auto_install": False,
        "elevated": False,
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
        elif arg == "--auto-install":
            options["auto_install"] = True
        elif arg == "--elevated-admin":
            options["elevated"] = True
            options["admin"] = True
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
        if options["admin"] and not is_admin():
            raise RuntimeError(
                "Administrator mode requires running the setup as administrator."
            )
        install(
            options["dir"],
            desktop=options["desktop"],
            start_menu=options["startmenu"],
            admin_mode=options["admin"],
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
    import customtkinter as ctk
    from tkinter import filedialog, messagebox

    language = "ru" if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x19 else "en"
    strings = {
        "en": {
            "subtitle": f"Version {VERSION}  ·  by {PUBLISHER}",
            "folder": "Install folder",
            "browse": "Browse",
            "options": "Installation options",
            "desktop": "Create a desktop shortcut",
            "startmenu": "Create a Start Menu shortcut",
            "admin": "Always run as administrator (no UAC at launch)",
            "admin_hint": "Windows asks for one confirmation during setup. After that the shortcut starts elevated without prompts.",
            "launch": "Launch GhostWire after installation",
            "taskbar": "Windows does not allow apps to pin themselves. After installation: Start Menu → right-click GhostWire → Pin to taskbar.",
            "install": "Install",
            "remove": "Remove",
            "installing": "Installing...",
            "done": "Installed successfully.",
            "not_installed": "GhostWire is not installed in this folder.",
            "confirm_remove": "Remove GhostWire, its shortcuts and settings?",
            "admin_title": "Administrator mode",
            "admin_cancelled": "Administrator permission was declined. Uncheck the option or run the setup as administrator.",
            "failed": "Install failed",
        },
        "ru": {
            "subtitle": f"Версия {VERSION}  ·  от {PUBLISHER}",
            "folder": "Папка установки",
            "browse": "Обзор",
            "options": "Параметры установки",
            "desktop": "Создать ярлык на рабочем столе",
            "startmenu": "Создать ярлык в меню Пуск",
            "admin": "Всегда запускать от администратора (без UAC при запуске)",
            "admin_hint": "Windows попросит одно подтверждение при установке. Дальше ярлык запускает программу с правами администратора без запросов.",
            "launch": "Запустить GhostWire после установки",
            "taskbar": "Windows не разрешает программам закреплять себя. После установки: Пуск → ПКМ по GhostWire → Закрепить на панели задач.",
            "install": "Установить",
            "remove": "Удалить",
            "installing": "Установка...",
            "done": "Установлено.",
            "not_installed": "GhostWire не установлен в этой папке.",
            "confirm_remove": "Удалить GhostWire, ярлыки и настройки?",
            "admin_title": "Режим администратора",
            "admin_cancelled": "Запрос прав отменён. Снимите галочку или запустите установщик от администратора.",
            "failed": "Ошибка установки",
        },
    }[language]
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    root = ctk.CTk(fg_color=BG)
    root.title(f"GhostWire {VERSION} Setup")
    root.geometry("560x1")
    root.resizable(False, False)
    icon = resource("assets/app.ico")
    if icon.is_file():
        try:
            root.iconbitmap(str(icon))
        except Exception:  # pragma: no cover
            pass

    outer = ctk.CTkFrame(root, fg_color="transparent")
    outer.pack(fill="both", expand=True, padx=18, pady=16)

    header = ctk.CTkFrame(outer, fg_color="transparent")
    header.pack(fill="x")
    logo_path = resource("assets/app.png")
    if logo_path.is_file():
        try:
            from PIL import Image

            logo_image = ctk.CTkImage(
                light_image=Image.open(logo_path).convert("RGBA"),
                dark_image=Image.open(logo_path).convert("RGBA"),
                size=(44, 44),
            )
            ctk.CTkLabel(header, text="", image=logo_image).pack(side="left", padx=(0, 12))
        except Exception:  # pragma: no cover
            pass
    text_header = ctk.CTkFrame(header, fg_color="transparent")
    text_header.pack(side="left", fill="x", expand=True)
    ctk.CTkLabel(
        text_header,
        text="GhostWire",
        text_color=TEXT,
        font=ctk.CTkFont(family="Segoe UI", size=24, weight="bold"),
        anchor="w",
    ).pack(anchor="w")
    ctk.CTkLabel(
        text_header,
        text=strings["subtitle"],
        text_color=MUTED,
        font=ctk.CTkFont(family="Segoe UI", size=11),
        anchor="w",
    ).pack(anchor="w")

    folder_card = ctk.CTkFrame(
        outer, fg_color=SURFACE, corner_radius=12, border_width=1, border_color=BORDER
    )
    folder_card.pack(fill="x", pady=(14, 8))
    folder_body = ctk.CTkFrame(folder_card, fg_color="transparent")
    folder_body.pack(fill="x", padx=14, pady=10)
    ctk.CTkLabel(
        folder_body,
        text=strings["folder"],
        text_color=MUTED,
        font=ctk.CTkFont(family="Segoe UI", size=11),
        anchor="w",
    ).pack(anchor="w")
    path_row = ctk.CTkFrame(folder_body, fg_color="transparent")
    path_row.pack(fill="x", pady=(4, 0))
    path_var = ctk.StringVar(value=str(options["dir"]))
    entry = ctk.CTkEntry(
        path_row,
        textvariable=path_var,
        height=34,
        corner_radius=8,
        fg_color=SURFACE_HIGH,
        border_color=BORDER,
        text_color=TEXT,
        font=ctk.CTkFont(family="Segoe UI", size=11),
    )
    entry.pack(side="left", fill="x", expand=True)

    def browse() -> None:
        chosen = filedialog.askdirectory(initialdir=path_var.get() or str(Path.home()))
        if chosen:
            path_var.set(chosen)

    ctk.CTkButton(
        path_row,
        text=strings["browse"],
        width=84,
        height=34,
        corner_radius=8,
        fg_color=SURFACE_HIGH,
        hover_color=BORDER,
        text_color=TEXT,
        font=ctk.CTkFont(family="Segoe UI", size=11),
        command=browse,
    ).pack(side="left", padx=(8, 0))

    options_card = ctk.CTkFrame(
        outer, fg_color=SURFACE, corner_radius=12, border_width=1, border_color=BORDER
    )
    options_card.pack(fill="x", pady=8)
    options_body = ctk.CTkFrame(options_card, fg_color="transparent")
    options_body.pack(fill="x", padx=14, pady=10)
    ctk.CTkLabel(
        options_body,
        text=strings["options"],
        text_color=MUTED,
        font=ctk.CTkFont(family="Segoe UI", size=11),
        anchor="w",
    ).pack(anchor="w", pady=(0, 4))

    desktop_var = ctk.BooleanVar(value=options["desktop"])
    start_var = ctk.BooleanVar(value=options["startmenu"])
    admin_var = ctk.BooleanVar(value=options["admin"])
    launch_var = ctk.BooleanVar(value=options["launch"])

    def checkbox(text: str, variable, color: str = TEXT):
        return ctk.CTkCheckBox(
            options_body,
            text=text,
            variable=variable,
            onvalue=True,
            offvalue=False,
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=5,
            border_width=2,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            border_color=BORDER,
            text_color=color,
            font=ctk.CTkFont(family="Segoe UI", size=11),
        )

    checkbox(strings["desktop"], desktop_var).pack(anchor="w", pady=2)
    checkbox(strings["startmenu"], start_var).pack(anchor="w", pady=2)
    checkbox(strings["admin"], admin_var, ACCENT).pack(anchor="w", pady=2)
    admin_hint = ctk.CTkLabel(
        options_body,
        text=strings["admin_hint"],
        text_color=MUTED,
        font=ctk.CTkFont(family="Segoe UI", size=9),
        wraplength=470,
        justify="left",
        anchor="w",
    )
    admin_hint.pack(anchor="w", padx=(26, 0), pady=(0, 2))
    checkbox(strings["launch"], launch_var).pack(anchor="w", pady=2)

    taskbar = ctk.CTkLabel(
        outer,
        text=strings["taskbar"],
        text_color=MUTED,
        font=ctk.CTkFont(family="Segoe UI", size=9),
        wraplength=510,
        justify="left",
        anchor="w",
    )
    taskbar.pack(anchor="w", pady=(4, 2))

    status = ctk.CTkLabel(
        outer,
        text="",
        text_color=MUTED,
        font=ctk.CTkFont(family="Segoe UI", size=10),
        anchor="w",
    )
    status.pack(anchor="w", pady=(4, 0))

    buttons = ctk.CTkFrame(outer, fg_color="transparent")
    buttons.pack(fill="x", pady=(12, 0))

    def relaunch_elevated() -> bool:
        argv = [
            sys.executable,
            "--dir",
            path_var.get(),
            "--elevated-admin",
            "--auto-install",
        ]
        if not desktop_var.get():
            argv.append("--no-desktop")
        if not start_var.get():
            argv.append("--no-startmenu")
        if not launch_var.get():
            argv.append("--no-launch")
        params = subprocess.list2cmdline(argv[1:])
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params, None, 1
        )
        return int(result) > 32

    remove_button = ctk.CTkButton(
        buttons,
        text=strings["remove"],
        width=96,
        height=36,
        corner_radius=9,
        fg_color=SURFACE_HIGH,
        hover_color=BORDER,
        text_color=MUTED,
        font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        command=lambda: do_remove(),
    )
    remove_button.pack(side="left")
    install_button = ctk.CTkButton(
        buttons,
        text=strings["install"],
        width=128,
        height=36,
        corner_radius=9,
        fg_color=ACCENT,
        hover_color=ACCENT_HOVER,
        text_color="#1A0F06",
        font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        command=lambda: do_install(),
    )
    install_button.pack(side="right")

    def do_remove() -> None:
        install_dir = Path(path_var.get()).expanduser()
        uninstaller = install_dir / "uninstall.exe"
        if not uninstaller.is_file():
            messagebox.showinfo("GhostWire", strings["not_installed"], parent=root)
            return
        if not messagebox.askyesno("GhostWire", strings["confirm_remove"], parent=root):
            return
        try:
            subprocess.Popen(
                [str(uninstaller), "--uninstall", "--dir", str(install_dir)],
                close_fds=True,
            )
            root.destroy()
        except OSError as exc:
            messagebox.showerror(strings["failed"], str(exc), parent=root)

    def do_install() -> None:
        if admin_var.get() and not is_admin():
            if options["silent"]:
                messagebox.showerror(
                    strings["admin_title"], strings["admin_cancelled"], parent=root
                )
                return
            if relaunch_elevated():
                root.destroy()
            else:
                messagebox.showwarning(
                    strings["admin_title"], strings["admin_cancelled"], parent=root
                )
            return
        install_button.configure(state="disabled")
        remove_button.configure(state="disabled")
        status.configure(text=strings["installing"], text_color=MUTED)
        root.update_idletasks()
        try:
            install(
                Path(path_var.get()),
                desktop=desktop_var.get(),
                start_menu=start_var.get(),
                admin_mode=admin_var.get(),
                launch=launch_var.get(),
                registry=options["registry"],
            )
        except Exception as exc:  # noqa: BLE001
            status.configure(text=f"{strings['failed']}: {exc}", text_color=DANGER)
            install_button.configure(state="normal")
            remove_button.configure(state="normal")
            messagebox.showerror(strings["failed"], str(exc), parent=root)
            return
        status.configure(text=strings["done"], text_color=SUCCESS)
        root.update_idletasks()
        root.after(900, root.destroy)

    root.update_idletasks()
    root.geometry(f"560x{max(430, root.winfo_reqheight())}")
    enable_dark_titlebar(root)
    root.update_idletasks()
    enable_dark_titlebar(root)
    if options["auto_install"]:
        root.after(150, do_install)
    root.mainloop()
    return 0


def main() -> int:
    options = parse_args(sys.argv[1:])
    if options["silent"]:
        return silent_main(options)
    return gui_main(options)


if __name__ == "__main__":
    raise SystemExit(main())
