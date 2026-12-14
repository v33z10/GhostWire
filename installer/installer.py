"""GhostWire Windows installer."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import winreg
import webbrowser
from contextlib import ExitStack
from pathlib import Path

from config.paths import log_dir
from core.installed_launch import (
    managed_install_dir,
    pause_installed_launch,
    prepare_managed_directory,
    register_installed_launch,
    secure_program_file_owners,
    start_installed_launch,
)
from core.install_files import (
    APP_EXE,
    HELPER_EXE,
    HELPER_RUNTIME,
    INSTALL_FILES,
    MANIFEST,
    RUNTIME_DIRS,
    UNINSTALL_EXE,
    UNINSTALL_KEY,
    check_file,
    check_runtime,
    ensure_app_closed,
    helper_runtime_complete,
    install_directory,
    installation_lock,
    installed_manifest,
    installed_runtimes,
    owns_shortcut,
    read_install_manifest,
)
from core.windows_shell import set_shortcut_app_id
from core.platform import is_admin
from core.windows_tools import (
    inherit_destination_permissions,
    launch_as_desktop_user,
    ps_literal,
    remove_legacy_task,
    run_powershell,
    start_frozen_executable,
    wait_for_pid,
)
from core.uninstall import desktop_dir, remove_owned_files, start_menu_dir
from core.version import AUTHOR, AUTHOR_URL, VERSION

APP_NAME = "GhostWire"
PUBLISHER = AUTHOR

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


def default_install_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Programs" / APP_NAME


def find_installation(*directories: Path) -> Path | None:
    candidates = list(directories)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            candidates.append(Path(winreg.QueryValueEx(key, "InstallLocation")[0]))
    except (OSError, ValueError, TypeError):
        pass
    preferred = default_install_dir()
    candidates.extend((preferred, preferred.parent.parent / APP_NAME, Path.home() / APP_NAME))
    for candidate in candidates:
        try:
            directory = install_directory(candidate)
            if installed_manifest(directory):
                return directory
        except (OSError, ValueError):
            continue
    return None


def writable_install_default() -> Path:
    installed = find_installation()
    if installed is not None:
        return installed

    preferred = default_install_dir()
    candidates = [preferred, preferred.parent.parent / APP_NAME, Path.home() / APP_NAME]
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
def write_uninstall_entry(directory: Path, rollback: ExitStack, previous: Path | None = None) -> None:
    target, uninstaller = directory / APP_EXE, directory / UNINSTALL_EXE
    command = subprocess.list2cmdline([str(uninstaller), "--uninstall", "--dir", str(directory)])
    values = {
        "DisplayName": APP_NAME,
        "DisplayVersion": VERSION,
        "Publisher": PUBLISHER,
        "InstallLocation": str(directory),
        "DisplayIcon": f'"{target}",0',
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
            try:
                owner, _ = winreg.QueryValueEx(key, "InstallLocation")
            except FileNotFoundError:
                owner = None
            if owner and Path(owner) not in (directory, previous) and find_installation(Path(owner)) == Path(owner):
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
    with ExitStack() as step:
        if exists:
            os.replace(target, backup)
            step.callback(os.replace, backup, target)
        if staged is not None:
            os.replace(staged, target)
            step.callback(target.unlink, missing_ok=True)
            inherit_destination_permissions(target)
        rollback.callback(step.pop_all().close)


@installation_lock()
def install(
    install_dir: Path,
    *,
    desktop: bool,
    start_menu: bool,
    launch: bool,
    registry: bool = True,
    allow_elevation: bool = True,
    upgrade: bool = False,
    managed: bool = False,
    progress=None,
) -> list[str]:
    report = progress or (lambda _stage: None)
    report("prepare")
    payload = verify_payload()
    app_source, helper_source = payload / APP_EXE, payload / HELPER_EXE

    try:
        source = install_directory(install_dir)
        directory = install_directory(managed_install_dir()) if managed else source
        previous = read_install_manifest(directory)
        legacy = source if source != directory else None
        if legacy is not None and not installed_manifest(legacy):
            raise ValueError("An existing GhostWire installation could not be verified in the requested folder.")
        if upgrade and (not (legacy or previous) or not check_file(source / APP_EXE)):
            raise ValueError("The installed GhostWire folder could not be verified.")
        if managed:
            prepare_managed_directory(directory)
        else:
            directory.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        raise InstallFolderAccessError(str(install_dir)) from exc
    file_exists = [check_file(directory / name) for name in INSTALL_FILES]
    if upgrade:
        desktop = owns_shortcut(desktop_dir() / f"{APP_NAME}.lnk", source)
        start_menu = owns_shortcut(start_menu_dir() / f"{APP_NAME}.lnk", source)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
                location = winreg.QueryValueEx(key, "InstallLocation")[0]
            registry = Path(location).resolve() == source
        except FileNotFoundError:
            registry = False
    if any(file_exists) and previous is None:
        raise ValueError("This folder contains files with GhostWire's installer filenames. Choose an empty folder or the existing GhostWire installation.")
    previous_runtimes = installed_runtimes(directory)
    if any(check_runtime(directory / name) and name not in previous_runtimes for name in RUNTIME_DIRS):
        raise ValueError("This folder contains another application runtime. Choose a separate folder for GhostWire.")

    target = directory / APP_EXE
    shortcuts = ((desktop_dir(), desktop), (start_menu_dir(), start_menu))
    warnings = []
    with ExitStack() as temporary, ExitStack() as launch_pause, ExitStack() as rollback:
        if managed:
            launch_pause.enter_context(pause_installed_launch(target))
        ensure_app_closed(directory)
        if legacy is not None:
            ensure_app_closed(legacy)
        report("copy")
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
            "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "bundled_runtime": True,
        }
        manifest.update({"scheduled_launch": True} if managed else {"always_admin": False})
        (stage / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

        shortcut_changes = {}
        for folder, enabled in shortcuts:
            link = folder / f"{APP_NAME}.lnk"
            try:
                if check_file(link):
                    if not (owns_shortcut(link, directory) or legacy is not None and owns_shortcut(link, legacy)):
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
        report("replace")
        remove_legacy_task(target, allow_elevation=allow_elevation)
        if legacy is not None:
            remove_legacy_task(legacy / APP_EXE, allow_elevation=False)
            old_stage = Path(temporary.enter_context(
                tempfile.TemporaryDirectory(prefix=".ghostwire-setup-", dir=legacy)
            ))
            for name in installed_runtimes(legacy):
                current = legacy / name
                if check_runtime(current):
                    backup = old_stage / name
                    current.rename(backup)
                    rollback.callback(backup.rename, current)
            for name in INSTALL_FILES:
                replace_install_file(legacy / name, None, old_stage, rollback)
        for name in RUNTIME_DIRS:
            current, incoming, backup = directory / name, stage / name, stage / f"{name}.backup"
            if name in previous_runtimes and check_runtime(current):
                current.rename(backup)
                rollback.callback(backup.rename, current)
            incoming.rename(current)
            rollback.callback(current.rename, incoming)
            inherit_destination_permissions(current, tree=True)
        for name in INSTALL_FILES:
            replace_install_file(directory / name, stage / name, stage, rollback)
        if managed:
            secure_program_file_owners(directory, INSTALL_FILES + RUNTIME_DIRS)
        for link, (staged, link_stage) in shortcut_changes.items():
            try:
                replace_install_file(link, staged, link_stage, rollback)
            except (OSError, ValueError) as exc:
                warnings.append(f"{link}: {exc}")
        if registry:
            report("register")
            with ExitStack() as registration_rollback:
                try:
                    write_uninstall_entry(directory, registration_rollback, legacy)
                except PermissionError as exc:
                    registration_rollback.close()
                    warnings.append(f"Windows Settings ({directory / UNINSTALL_EXE}): {exc}")
                else:
                    rollback.callback(registration_rollback.pop_all().close)
        if managed:
            report("launch_task")
            register_installed_launch(target)
        rollback.pop_all()

    if legacy is not None:
        try:
            legacy.rmdir()
        except OSError:
            pass
    if launch:
        try:
            if managed:
                start_installed_launch(target)
            elif is_admin():
                launch_as_desktop_user(target)
            else:
                start_frozen_executable([str(target)], cwd=directory, close_fds=True)
        except (OSError, subprocess.SubprocessError) as exc:
            warnings.append(f"{target}: {exc}")
    return warnings


def verify_payload() -> Path:
    payload = payload_dir()
    if not all(check_file(payload / name) for name in (APP_EXE, HELPER_EXE)):
        raise RuntimeError("Installer payload is incomplete.")
    if not all(check_runtime(payload / name) for name in RUNTIME_DIRS):
        raise RuntimeError("Installer payload is missing its runtime folders.")
    if not helper_runtime_complete(payload / HELPER_RUNTIME):
        raise RuntimeError("Installer payload contains an incomplete uninstaller runtime.")
    return payload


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
    parser.add_argument("--upgrade", action="store_true")
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--wait-pid", type=int)
    options = vars(parser.parse_args(argv))
    options["managed"] = getattr(sys, "frozen", False)
    if options["remove"] and (
        not options["silent"] or options["dir"] is None or options["upgrade"] or options["auto_install"]
        or options["wait_pid"] is not None
    ):
        raise argparse.ArgumentError(None, "Removal requires --silent and an explicit --dir.")
    if options["upgrade"] or options["wait_pid"] is not None:
        if not (options["upgrade"] and options["silent"] and options["dir"]
                and 0 < (options["wait_pid"] or 0) <= 0xFFFFFFFF):
            raise argparse.ArgumentError(None, "An upgrade requires --silent, --dir and a valid --wait-pid.")
    if options["dir"] is None:
        if options["managed"]:
            target = managed_install_dir()
            options["dir"] = find_installation(target) or target
        else:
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
    log_install_issue("Install failed\n" + "".join(traceback.format_exception(error)).rstrip())


def silent_main(options: dict) -> int:
    try:
        if options["remove"]:
            remove_owned_files(install_directory(options["dir"]), allow_elevation=False)
            return 0
        if options["upgrade"]:
            wait_for_pid(options["wait_pid"])
        warnings = install(
            options["dir"],
            desktop=options["desktop"],
            start_menu=options["startmenu"],
            launch=options["launch"],
            registry=options["registry"],
            allow_elevation=False,
            upgrade=options["upgrade"],
            managed=options["managed"],
        )
    except Exception as exc:  # noqa: BLE001
        if options["remove"]:
            log_install_issue(f"Uninstall failed: {exc}")
        else:
            log_install_error(exc)
        return 1
    for warning in warnings:
        log_install_issue(f"Setup warning: {warning}")
    print(f"installed to {options['dir']}")
    return 0


# -------------------------------------------------------------------------- UI
def gui_main(options: dict) -> int:
    import customtkinter as ctk
    from tkinter import Frame, filedialog, messagebox

    language = "ru" if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x19 else "en"
    strings = {
        "en": {
            "subtitle": f"Version {VERSION}  ·  by {AUTHOR}",
            "prepare": "Checking installation folder…",
            "copy": "Copying program files…",
            "replace": "Updating installed files…",
            "register": "Registering with Windows…",
            "launch_task": "Setting up administrator launch…",
            "folder": "Install folder",
            "browse": "Browse",
            "options": "Installation options",
            "desktop": "Create a desktop shortcut",
            "startmenu": "Create a Start Menu shortcut",
            "launch": "Launch GhostWire after installation",
            "taskbar": "Windows does not allow apps to pin themselves. After installation: Start Menu → right-click GhostWire → Pin to taskbar.",
            "install": "Install",
            "reinstall": "Reinstall",
            "remove": "Remove",
            "installing": "Installing...",
            "reinstalling": "Reinstalling...",
            "previous": "Previous installation: {path}",
            "done": "Installed successfully.",
            "done_with_warnings": "GhostWire was installed with warnings",
            "not_installed": "GhostWire is not installed in this folder.",
            "confirm_remove": "Remove GhostWire and its shortcuts? Your settings will be kept.",
            "remove_failed": "Uninstall failed",
            "removing": "Removing GhostWire files and shortcuts…",
            "removed": "GhostWire was removed. Your settings were kept.",
            "failed": "Install failed",
            "folder_access": "Windows won't let Setup write to this folder:\n{path}",
        },
        "ru": {
            "subtitle": f"Версия {VERSION}  ·  by {AUTHOR}",
            "prepare": "Проверяем папку установки…",
            "copy": "Копируем файлы программы…",
            "replace": "Заменяем файлы в папке установки…",
            "register": "Регистрируем приложение в Windows…",
            "launch_task": "Настраиваем запуск с правами администратора…",
            "folder": "Папка установки",
            "browse": "Обзор",
            "options": "Параметры установки",
            "desktop": "Создать ярлык на рабочем столе",
            "startmenu": "Создать ярлык в меню Пуск",
            "launch": "Запустить GhostWire после установки",
            "taskbar": "Windows не разрешает программам закреплять себя. После установки: Пуск → ПКМ по GhostWire → Закрепить на панели задач.",
            "install": "Установить",
            "reinstall": "Переустановить",
            "remove": "Удалить",
            "installing": "Установка...",
            "reinstalling": "Переустановка...",
            "previous": "Предыдущая установка: {path}",
            "done": "Установлено.",
            "done_with_warnings": "GhostWire установлен с предупреждениями",
            "not_installed": "GhostWire не установлен в этой папке.",
            "confirm_remove": "Удалить GhostWire и его ярлыки? Настройки будут сохранены.",
            "remove_failed": "Ошибка удаления",
            "removing": "Удаляем файлы и ярлыки GhostWire…",
            "removed": "GhostWire удалён. Настройки сохранены.",
            "failed": "Ошибка установки",
            "folder_access": "Windows запретила запись в эту папку:\n{path}",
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
    author_link = ctk.CTkLabel(
        text_header,
        text=strings["subtitle"],
        text_color=ACCENT,
        font=secondary_font,
        anchor="w",
        cursor="hand2",
    )
    author_link.pack(anchor="w")
    Frame.configure(author_link, takefocus=True)

    def open_author(_event) -> None:
        try:
            if is_admin():
                launch_as_desktop_user(AUTHOR_URL)
            else:
                webbrowser.open(AUTHOR_URL)
        except (OSError, subprocess.SubprocessError) as error:
            messagebox.showwarning("GitHub", f"{AUTHOR_URL}\n{error}", parent=root)

    author_link.bind("<Button-1>", open_author)
    Frame.bind(author_link, "<Return>", open_author)
    Frame.bind(author_link, "<FocusIn>", lambda _event: author_link.configure(text_color=TEXT))
    Frame.bind(author_link, "<FocusOut>", lambda _event: author_link.configure(text_color=ACCENT))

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
    managed = options["managed"]
    destination = managed_install_dir() if managed else options["dir"]
    path_var = ctk.StringVar(value=str(destination))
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

    browse_button = ctk.CTkButton(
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
    )
    if managed:
        entry.configure(state="readonly")
        if options["dir"] != destination:
            ctk.CTkLabel(folder_body, text=strings["previous"].format(path=options["dir"]), text_color=MUTED,
                         font=secondary_font, wraplength=560, justify="left").pack(anchor="w", pady=(4, 0))
    else:
        browse_button.pack(side="left", padx=(8, 0))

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
    launch_var = ctk.BooleanVar(value=options["launch"])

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
        width=190,
        height=46,
        corner_radius=9,
        fg_color=ACCENT,
        hover_color=ACCENT_HOVER,
        text_color="#1A0F06",
        font=label_font,
        command=lambda: do_install(),
    )
    install_button.pack(side="right")

    def selected_directory() -> Path:
        return options["dir"] if managed else Path(path_var.get().strip())

    def selected_is_installed() -> bool:
        try:
            return installed_manifest(install_directory(selected_directory()))
        except (OSError, ValueError):
            return False

    def update_buttons(*_args) -> None:
        if installing:
            return
        installed = selected_is_installed()
        install_button.configure(text=strings["reinstall" if installed else "install"], state="normal")
        remove_button.configure(state="normal" if installed else "disabled")

    def do_remove() -> None:
        try:
            install_dir = install_directory(selected_directory())
            valid = installed_manifest(install_dir)
        except (OSError, ValueError) as exc:
            messagebox.showerror(strings["remove_failed"], str(exc), parent=root)
            return
        if not valid:
            messagebox.showinfo("GhostWire", strings["not_installed"], parent=root)
            return
        if not messagebox.askyesno("GhostWire", strings["confirm_remove"], parent=root):
            return

        def remove(_progress) -> list[str]:
            remove_owned_files(install_dir, allow_elevation=False)
            return []

        run_operation(remove, removing=True)

    events: queue.SimpleQueue[tuple[str, object]] = queue.SimpleQueue()
    installing = False

    def finish_install(warnings, error, removing: bool) -> None:
        nonlocal installing
        if error is not None:
            installing = False
            if removing:
                log_install_issue(f"Uninstall failed: {error}")
            else:
                log_install_error(error)
            title = strings["remove_failed" if removing else "failed"]
            status.configure(text=title, text_color=DANGER)
            entry.configure(state="readonly" if managed else "normal")
            if not managed:
                browse_button.configure(state="normal")
            update_buttons()
            detail = strings["folder_access"].format(path=error) if isinstance(error, InstallFolderAccessError) else str(error)
            messagebox.showerror(title, detail, parent=root)
            return
        if warnings:
            for warning in warnings:
                log_install_issue(f"Setup warning: {warning}")
            status.configure(text=strings["done_with_warnings"], text_color=MUTED)
            messagebox.showwarning(strings["done_with_warnings"], "\n\n".join(warnings), parent=root)
        else:
            status.configure(text=strings["removed" if removing else "done"], text_color=SUCCESS)
        root.update_idletasks()
        root.after(900, root.destroy)

    def check_install(removing: bool) -> None:
        while not events.empty():
            event, value = events.get_nowait()
            if event == "stage":
                status.configure(text=strings[value], text_color=MUTED)
            else:
                warnings, error = value
                finish_install(warnings, error, removing)
                return
        root.after(50, check_install, removing)

    def run_operation(operation, *, removing: bool = False, reinstalling: bool = False) -> None:
        nonlocal installing
        if installing:
            return
        installing = True
        install_button.configure(state="disabled")
        remove_button.configure(state="disabled")
        entry.configure(state="disabled")
        browse_button.configure(state="disabled")
        stage = "removing" if removing else "reinstalling" if reinstalling else "installing"
        status.configure(text=strings[stage], text_color=MUTED)

        def worker() -> None:
            try:
                warnings = operation(lambda stage: events.put(("stage", stage)))
            except Exception as exc:  # noqa: BLE001
                events.put(("done", ([], exc)))
            else:
                events.put(("done", (warnings, None)))

        try:
            threading.Thread(target=worker, name="ghostwire-setup", daemon=True).start()
        except RuntimeError as exc:
            finish_install([], exc, removing)
            return
        root.after(50, check_install, removing)

    def do_install() -> None:
        directory = selected_directory()
        arguments = {
            "desktop": desktop_var.get(), "start_menu": start_var.get(),
            "launch": launch_var.get(), "registry": options["registry"],
            "managed": managed, "allow_elevation": not managed,
        }
        run_operation(lambda progress: install(directory, **arguments, progress=progress),
                      reinstalling=selected_is_installed())

    update_buttons()
    path_var.trace_add("write", update_buttons)
    root.protocol("WM_DELETE_WINDOW", lambda: None if installing else root.destroy())
    root.update_idletasks()
    required_height = round(root.winfo_reqheight() / root._get_window_scaling())
    root.minsize(660, required_height)
    root.geometry(f"720x{max(475, required_height)}")
    if options["auto_install"]:
        root.after(150, do_install)
    root.mainloop()
    return 0


def check_packaged_runtime() -> int:
    """Check that the frozen installer can load its GUI and find its payload."""
    try:
        import tkinter

        import customtkinter
        from PIL import Image

        verify_payload()
        tkinter.Tcl().eval("info patchlevel")
        customtkinter.get_appearance_mode()
        with Image.open(resource("assets/app.png")) as logo:
            logo.verify()
    except Exception as exc:
        log_install_issue(f"Installer runtime check failed: {exc}")
        return 1
    return 0


def main() -> int:
    if sys.argv[1:] == ["--check-runtime"]:
        return check_packaged_runtime()
    if getattr(sys, "frozen", False) and not is_admin():
        return 740
    try:
        options = parse_args(sys.argv[1:])
    except (argparse.ArgumentError, OSError, ValueError) as exc:
        log_install_error(exc)
        return 2
    if options["silent"]:
        return silent_main(options)
    return gui_main(options)


if __name__ == "__main__":
    raise SystemExit(main())
