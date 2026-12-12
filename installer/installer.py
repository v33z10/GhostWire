"""GhostWire per-user Windows installer."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from contextlib import ExitStack
from pathlib import Path

from config.paths import log_dir
from core.install_files import (
    APP_EXE,
    HELPER_EXE,
    INSTALL_FILES,
    MANIFEST,
    RUNTIME_DIRS,
    UNINSTALL_EXE,
    UNINSTALL_KEY,
    check_file,
    check_runtime,
    install_directory,
    installation_lock,
    installed_manifest,
    installed_runtimes,
    launch_uninstall_cleanup,
    owns_shortcut,
)
from core.windows_shell import set_shortcut_app_id
from core.windows_tools import ps_literal, remove_legacy_task, run_powershell

if __package__:
    from .version import VERSION
else:
    from version import VERSION

APP_NAME = "GhostWire"
PUBLISHER = "v33z10"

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
    return PROJECT / "dist" / "GhostWire-Setup" / "_internal" / "payload"


def resource(relative: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / relative
    return PROJECT / relative


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # pragma: no cover
        return False


def default_install_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Programs" / APP_NAME


def writable_install_default() -> Path:
    preferred = default_install_dir()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            installed = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
        if installed_manifest(installed):
            return installed
    except (OSError, ValueError, TypeError):
        pass

    candidates = [preferred, preferred.parent.parent / APP_NAME, Path.home() / APP_NAME]
    origin = os.environ.get("GHOSTWIRE_SETUP_ORIGIN")
    if origin:
        candidates.append(Path(origin) / f"{APP_NAME} Installed")
    for candidate in candidates:
        try:
            candidate = install_directory(candidate)
            if candidate.exists():
                if not candidate.is_dir() or (candidate != preferred and not installed_manifest(candidate)):
                    continue
                directory = candidate
            else:
                directory = next(parent for parent in candidate.parents if parent.exists())
            with tempfile.TemporaryDirectory(prefix=".ghostwire-write-", dir=directory):
                return candidate
        except (OSError, ValueError, StopIteration):
            continue
    return preferred


class InstallFolderAccessError(PermissionError):
    """Setup could not write to the requested installation folder."""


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


def create_shortcut(link: Path, target: Path) -> None:
    run_powershell(f"""
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut({ps_literal(link)})
$shortcut.TargetPath = {ps_literal(target)}
$shortcut.WorkingDirectory = {ps_literal(target.parent)}
$shortcut.IconLocation = {ps_literal(f"{target},0")}
$shortcut.Description = 'GhostWire'
$shortcut.Save()
""")
    try:
        set_shortcut_app_id(link)
    except OSError as exc:
        log_install_issue(f"Setup warning: could not set the taskbar identity on {link}: {exc}")


# -------------------------------------------------------------------- registry
def write_uninstall_entry(directory: Path, rollback: ExitStack) -> None:
    target, uninstaller = directory / APP_EXE, directory / UNINSTALL_EXE
    command = subprocess.list2cmdline([str(uninstaller), "--uninstall", "--dir", str(directory)])
    values = {
        "DisplayName": APP_NAME,
        "DisplayVersion": VERSION,
        "Publisher": PUBLISHER,
        "InstallLocation": str(directory),
        "DisplayIcon": str(target),
        "UninstallString": command,
        "QuietUninstallString": command + " --silent",
        "NoModify": 1,
        "NoRepair": 1,
    }
    registry = winreg.HKEY_CURRENT_USER
    access = winreg.KEY_READ | winreg.KEY_WRITE
    try:
        key = winreg.OpenKey(registry, UNINSTALL_KEY, access=access)
    except FileNotFoundError:
        key = winreg.CreateKeyEx(registry, UNINSTALL_KEY, access=access)
        rollback.callback(winreg.DeleteKey, registry, UNINSTALL_KEY)
    else:
        with key:
            owner, _ = winreg.QueryValueEx(key, "InstallLocation")
            if Path(owner) != directory:
                raise ValueError(f"GhostWire is registered in another folder: {owner}")
        key = winreg.OpenKey(registry, UNINSTALL_KEY, access=access)
    with key:
        for name, value in values.items():
            try:
                previous = winreg.QueryValueEx(key, name)
            except FileNotFoundError:
                previous = None
            value_type = winreg.REG_SZ if isinstance(value, str) else winreg.REG_DWORD
            winreg.SetValueEx(key, name, 0, value_type, value)
            rollback.callback(restore_registry_value, name, previous)


def restore_registry_value(name: str, previous: tuple | None) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, access=winreg.KEY_SET_VALUE) as key:
        if previous is None:
            winreg.DeleteValue(key, name)
        else:
            value, value_type = previous
            winreg.SetValueEx(key, name, 0, value_type, value)


def replace_install_file(
    target: Path, staged: Path | None, staging: Path, rollback: ExitStack
) -> None:
    exists = check_file(target)
    backup = staging / f"{target.name}.backup"
    if exists:
        shutil.copy2(target, backup)
    if staged is None:
        if exists:
            target.unlink()
    else:
        os.replace(staged, target)
    if exists:
        rollback.callback(os.replace, backup, target)
    elif staged is not None:
        rollback.callback(target.unlink, missing_ok=True)


@installation_lock()
def install(
    install_dir: Path,
    *,
    desktop: bool,
    start_menu: bool,
    launch: bool,
    registry: bool = True,
    allow_elevation: bool = True,
) -> list[str]:
    payload = payload_dir()
    app_source, helper_source = payload / APP_EXE, payload / HELPER_EXE
    if not app_source.is_file() or not helper_source.is_file():
        raise RuntimeError("Installer payload is incomplete.")

    try:
        directory = install_directory(install_dir)
        directory.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        raise InstallFolderAccessError(str(install_dir)) from exc
    file_exists = [check_file(directory / name) for name in INSTALL_FILES]
    if any(file_exists) and not installed_manifest(directory):
        raise ValueError("This folder contains files with GhostWire's installer filenames. Choose an empty folder or the existing GhostWire installation.")
    if not all(check_runtime(payload / name) for name in RUNTIME_DIRS):
        raise RuntimeError("Installer payload is missing its runtime folders.")
    previous_runtimes = installed_runtimes(directory)
    if any(check_runtime(directory / name) and name not in previous_runtimes for name in RUNTIME_DIRS):
        raise ValueError("This folder contains another application runtime. Choose a separate folder for GhostWire.")

    target = directory / APP_EXE
    shortcuts = ((desktop_dir(), desktop), (start_menu_dir(), start_menu))
    warnings = []
    with ExitStack() as temporary, ExitStack() as rollback:
        try:
            stage = Path(temporary.enter_context(tempfile.TemporaryDirectory(prefix=".ghostwire-setup-", dir=directory)))
        except PermissionError as exc:
            raise InstallFolderAccessError(str(directory)) from exc
        for source, name in ((app_source, APP_EXE), (helper_source, HELPER_EXE), (helper_source, UNINSTALL_EXE)):
            shutil.copy2(source, stage / name)
        for name in RUNTIME_DIRS:
            shutil.copytree(payload / name, stage / name)
        manifest = {
            "product": APP_NAME,
            "version": VERSION,
            "always_admin": False,
            "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "bundled_runtime": True,
        }
        (stage / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

        shortcut_changes = {}
        for folder, enabled in shortcuts:
            link = folder / f"{APP_NAME}.lnk"
            try:
                if check_file(link):
                    if not owns_shortcut(link, directory):
                        if enabled:
                            raise ValueError("a different shortcut already uses this name")
                        continue
                elif not enabled:
                    continue
                if link in shortcut_changes:
                    raise ValueError("both shortcuts use this location")
                folder.mkdir(parents=True, exist_ok=True)
                link_stage = Path(temporary.enter_context(
                    tempfile.TemporaryDirectory(prefix=".ghostwire-setup-", dir=folder)
                ))
                staged = link_stage / link.name if enabled else None
                if staged is not None:
                    create_shortcut(staged, target)
                shortcut_changes[link] = (staged, link_stage)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                warnings.append(f"{link}: {exc}")

        # Remove the old elevated entry before replacing any executables it can launch.
        remove_legacy_task(target, allow_elevation=allow_elevation)
        for name in RUNTIME_DIRS:
            current, incoming, backup = directory / name, stage / name, stage / f"{name}.backup"
            if name in previous_runtimes and check_runtime(current):
                current.rename(backup)
                rollback.callback(backup.rename, current)
            incoming.rename(current)
            rollback.callback(current.rename, incoming)
        for name in INSTALL_FILES:
            replace_install_file(directory / name, stage / name, stage, rollback)
        for link, (staged, link_stage) in shortcut_changes.items():
            try:
                replace_install_file(link, staged, link_stage, rollback)
            except (OSError, ValueError) as exc:
                warnings.append(f"{link}: {exc}")
        if registry:
            with ExitStack() as registration_rollback:
                try:
                    write_uninstall_entry(directory, registration_rollback)
                except PermissionError as exc:
                    registration_rollback.close()
                    warnings.append(f"Windows Settings ({directory / UNINSTALL_EXE}): {exc}")
                else:
                    registration_rollback.pop_all()
        rollback.pop_all()

    if launch and not is_admin():
        try:
            subprocess.Popen([str(target)], cwd=directory, close_fds=True)
        except OSError as exc:
            warnings.append(f"{target}: {exc}")
    return warnings


# ------------------------------------------------------------------------- CLI
def parse_args(argv: list[str]) -> dict:
    parser = argparse.ArgumentParser(prog="GhostWire-Setup", allow_abbrev=False, exit_on_error=False)
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--auto-install", action="store_true")
    parser.add_argument("--dir", type=Path)
    parser.add_argument("--no-desktop", dest="desktop", action="store_false")
    parser.add_argument("--no-startmenu", dest="startmenu", action="store_false")
    parser.add_argument("--no-launch", dest="launch", action="store_false")
    parser.add_argument("--no-registry", dest="registry", action="store_false")
    options = vars(parser.parse_args(argv))
    if options["dir"] is None:
        options["dir"] = writable_install_default()
    return options


def log_install_issue(detail: str) -> None:
    try:
        folder = log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "setup.log").open("a", encoding="utf-8") as stream:
            stream.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {detail}\n")
    except OSError:
        pass
    if sys.stderr is not None:
        print(detail, file=sys.stderr)


def log_install_error(error: Exception) -> None:
    detail = f"Install failed: {error}"
    if isinstance(error, InstallFolderAccessError) and error.__cause__ is not None:
        detail += f" ({error.__cause__})"
    log_install_issue(detail)


def silent_main(options: dict) -> int:
    try:
        warnings = install(
            options["dir"],
            desktop=options["desktop"],
            start_menu=options["startmenu"],
            launch=options["launch"],
            registry=options["registry"],
            allow_elevation=False,
        )
    except Exception as exc:  # noqa: BLE001
        log_install_error(exc)
        return 1
    for warning in warnings:
        log_install_issue(f"Setup warning: {warning}")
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
            "launch": "Launch GhostWire after installation",
            "taskbar": "Windows does not allow apps to pin themselves. After installation: Start Menu → right-click GhostWire → Pin to taskbar.",
            "install": "Install",
            "remove": "Remove",
            "installing": "Installing...",
            "done": "Installed successfully.",
            "done_with_warnings": "GhostWire was installed with warnings",
            "not_installed": "GhostWire is not installed in this folder.",
            "confirm_remove": "Remove GhostWire and its shortcuts? Your settings will be kept.",
            "remove_failed": "Uninstall failed",
            "failed": "Install failed",
            "folder_access": "Windows won't let Setup write to this folder:\n{path}\n\nChoose another folder with Browse.",
        },
        "ru": {
            "subtitle": f"Версия {VERSION}  ·  от {PUBLISHER}",
            "folder": "Папка установки",
            "browse": "Обзор",
            "options": "Параметры установки",
            "desktop": "Создать ярлык на рабочем столе",
            "startmenu": "Создать ярлык в меню Пуск",
            "launch": "Запустить GhostWire после установки",
            "taskbar": "Windows не разрешает программам закреплять себя. После установки: Пуск → ПКМ по GhostWire → Закрепить на панели задач.",
            "install": "Установить",
            "remove": "Удалить",
            "installing": "Установка...",
            "done": "Установлено.",
            "done_with_warnings": "GhostWire установлен с предупреждениями",
            "not_installed": "GhostWire не установлен в этой папке.",
            "confirm_remove": "Удалить GhostWire и его ярлыки? Настройки будут сохранены.",
            "remove_failed": "Ошибка удаления",
            "failed": "Ошибка установки",
            "folder_access": "Windows запретила запись в эту папку:\n{path}\n\nНажмите «Обзор» и выберите другую папку.",
        },
    }[language]
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    root = ctk.CTk(fg_color=BG)
    root.title(f"GhostWire {VERSION} Setup")
    root.resizable(True, True)
    title_font = ctk.CTkFont(family="Segoe UI", size=32, weight="bold")
    body_font = ctk.CTkFont(family="Segoe UI", size=16)
    label_font = ctk.CTkFont(family="Segoe UI", size=16, weight="bold")
    secondary_font = ctk.CTkFont(family="Segoe UI", size=14)
    icon = resource("assets/app.ico")
    if icon.is_file():
        try:
            root.iconbitmap(str(icon))
        except Exception:  # pragma: no cover
            pass

    outer = ctk.CTkFrame(root, fg_color="transparent")
    outer.pack(fill="both", expand=True, padx=24, pady=20)

    header = ctk.CTkFrame(outer, fg_color="transparent")
    header.pack(fill="x")
    logo_path = resource("assets/app.png")
    if logo_path.is_file():
        try:
            from PIL import Image

            logo_image = ctk.CTkImage(
                light_image=Image.open(logo_path).convert("RGBA"),
                dark_image=Image.open(logo_path).convert("RGBA"),
                size=(56, 56),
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
        font=title_font,
        anchor="w",
    ).pack(anchor="w")
    ctk.CTkLabel(
        text_header,
        text=strings["subtitle"],
        text_color=MUTED,
        font=secondary_font,
        anchor="w",
    ).pack(anchor="w")

    folder_card = ctk.CTkFrame(
        outer, fg_color=SURFACE, corner_radius=12, border_width=1, border_color=BORDER
    )
    folder_card.pack(fill="x", pady=(18, 8))
    folder_body = ctk.CTkFrame(folder_card, fg_color="transparent")
    folder_body.pack(fill="x", padx=18, pady=12)
    ctk.CTkLabel(
        folder_body,
        text=strings["folder"],
        text_color=TEXT,
        font=label_font,
        anchor="w",
    ).pack(anchor="w")
    path_row = ctk.CTkFrame(folder_body, fg_color="transparent")
    path_row.pack(fill="x", pady=(4, 0))
    path_var = ctk.StringVar(value=str(options["dir"]))
    entry = ctk.CTkEntry(
        path_row,
        textvariable=path_var,
        height=44,
        corner_radius=8,
        fg_color=SURFACE_HIGH,
        border_color=BORDER,
        text_color=TEXT,
        font=body_font,
    )
    entry.pack(side="left", fill="x", expand=True)

    def browse() -> None:
        chosen = filedialog.askdirectory(initialdir=path_var.get() or str(Path.home()))
        if chosen:
            path_var.set(chosen)

    ctk.CTkButton(
        path_row,
        text=strings["browse"],
        width=116,
        height=44,
        corner_radius=8,
        fg_color=SURFACE_HIGH,
        hover_color=BORDER,
        text_color=TEXT,
        font=body_font,
        command=browse,
    ).pack(side="left", padx=(8, 0))

    options_card = ctk.CTkFrame(
        outer, fg_color=SURFACE, corner_radius=12, border_width=1, border_color=BORDER
    )
    options_card.pack(fill="x", pady=8)
    options_body = ctk.CTkFrame(options_card, fg_color="transparent")
    options_body.pack(fill="x", padx=18, pady=12)
    ctk.CTkLabel(
        options_body,
        text=strings["options"],
        text_color=TEXT,
        font=label_font,
        anchor="w",
    ).pack(anchor="w", pady=(0, 4))

    desktop_var = ctk.BooleanVar(value=options["desktop"])
    start_var = ctk.BooleanVar(value=options["startmenu"])
    launch_var = ctk.BooleanVar(value=options["launch"] and not is_admin())

    def checkbox(text: str, variable):
        return ctk.CTkCheckBox(
            options_body,
            text=text,
            variable=variable,
            onvalue=True,
            offvalue=False,
            height=30,
            checkbox_width=22,
            checkbox_height=22,
            corner_radius=5,
            border_width=2,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            border_color=BORDER,
            text_color=TEXT,
            font=body_font,
        )

    checkbox(strings["desktop"], desktop_var).pack(anchor="w", pady=2)
    checkbox(strings["startmenu"], start_var).pack(anchor="w", pady=2)
    checkbox(strings["launch"], launch_var).pack(anchor="w", pady=2)

    taskbar = ctk.CTkLabel(
        outer,
        text=strings["taskbar"],
        text_color=MUTED,
        font=secondary_font,
        wraplength=590,
        justify="left",
        anchor="w",
    )
    taskbar.pack(anchor="w", pady=(4, 2))

    status = ctk.CTkLabel(
        outer,
        text="",
        text_color=MUTED,
        font=secondary_font,
        anchor="w",
    )
    status.pack(anchor="w", pady=(4, 0))

    buttons = ctk.CTkFrame(outer, fg_color="transparent")
    buttons.pack(fill="x", pady=(12, 0))

    remove_button = ctk.CTkButton(
        buttons,
        text=strings["remove"],
        width=124,
        height=46,
        corner_radius=9,
        fg_color=SURFACE_HIGH,
        hover_color=BORDER,
        text_color=TEXT,
        font=label_font,
        command=lambda: do_remove(),
    )
    remove_button.pack(side="left")
    install_button = ctk.CTkButton(
        buttons,
        text=strings["install"],
        width=158,
        height=46,
        corner_radius=9,
        fg_color=ACCENT,
        hover_color=ACCENT_HOVER,
        text_color="#1A0F06",
        font=label_font,
        command=lambda: do_install(),
    )
    install_button.pack(side="right")

    def do_remove() -> None:
        try:
            if is_admin():
                raise OSError("Open the setup with standard privileges to remove GhostWire.")
            install_dir = install_directory(Path(path_var.get()))
            valid = installed_manifest(install_dir)
        except (OSError, ValueError) as exc:
            messagebox.showerror(strings["remove_failed"], str(exc), parent=root)
            return
        if not valid:
            messagebox.showinfo("GhostWire", strings["not_installed"], parent=root)
            return
        if not messagebox.askyesno("GhostWire", strings["confirm_remove"], parent=root):
            return
        try:
            launch_uninstall_cleanup(payload_dir() / HELPER_EXE, install_dir, silent=False)
            root.destroy()
        except (OSError, ValueError) as exc:
            messagebox.showerror(strings["remove_failed"], str(exc), parent=root)

    def do_install() -> None:
        install_button.configure(state="disabled")
        remove_button.configure(state="disabled")
        status.configure(text=strings["installing"], text_color=MUTED)
        root.update_idletasks()
        try:
            warnings = install(
                Path(path_var.get()),
                desktop=desktop_var.get(),
                start_menu=start_var.get(),
                launch=launch_var.get(),
                registry=options["registry"],
            )
        except Exception as exc:  # noqa: BLE001
            log_install_error(exc)
            status.configure(text=strings["failed"], text_color=DANGER)
            install_button.configure(state="normal")
            remove_button.configure(state="normal")
            detail = strings["folder_access"].format(path=exc) if isinstance(exc, InstallFolderAccessError) else str(exc)
            messagebox.showerror(strings["failed"], detail, parent=root)
            return
        if warnings:
            for warning in warnings:
                log_install_issue(f"Setup warning: {warning}")
            status.configure(text=strings["done_with_warnings"], text_color=MUTED)
            messagebox.showwarning(strings["done_with_warnings"], "\n\n".join(warnings), parent=root)
        else:
            status.configure(text=strings["done"], text_color=SUCCESS)
        root.update_idletasks()
        root.after(900, root.destroy)

    root.update_idletasks()
    required_height = round(root.winfo_reqheight() / root._get_window_scaling())
    root.minsize(660, required_height)
    root.geometry(f"720x{max(515, required_height)}")
    if options["auto_install"]:
        root.after(150, do_install)
    root.mainloop()
    return 0


def main() -> int:
    try:
        options = parse_args(sys.argv[1:])
    except argparse.ArgumentError as exc:
        log_install_error(exc)
        return 2
    if options["silent"]:
        return silent_main(options)
    return gui_main(options)


if __name__ == "__main__":
    raise SystemExit(main())
