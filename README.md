# GhostWire

[![Latest release](https://img.shields.io/github/v/release/v33z10/GhostWire)](https://github.com/v33z10/GhostWire/releases/latest)

A compact Windows lag switch. GhostWire finds the game's UDP sockets and holds only that traffic through WinDivert; the rest of the machine is untouched.

**Download:** [latest release](https://github.com/v33z10/GhostWire/releases/latest). Use `GhostWire-Setup-*.exe` for a normal install, or the portable `GhostWire-*.exe`. Windows 10/11; administrator rights are required for traffic control.

![Control panel](docs/screenshot-control-dark.png)

## Features

- **Process-scoped hold** — only the selected process's UDP sockets are filtered.
- **Freeze** — drops inbound traffic: opponents freeze on your screen, your input still reaches the server.
- **Teleport** — drops both directions: nobody moves on your screen, nobody sees you move; on release you snap to the server position.
- **Keep-Alive** — forwards UDP payloads up to N bytes (1-9999) so the heartbeat survives. For Freeze use 1-64; large values pass movement updates and weaken the hold. `9999` is effectively pass-through.
- **Auto-stop**, global hotkeys, always-on-top, mini mode, activation/deactivation sounds.
- **Automatic updates** from GitHub releases with SHA-256 verification; installs on exit or on demand.
- **Fast, reliable stop** — the packet reader uses a short receive timeout, so the handle closes and traffic returns immediately.
- **Per-user installer** with dark rounded UI, desktop/Start Menu shortcuts, an optional no-UAC administrator task, and `uninstall.exe` for Windows Settings. The no-UAC mode uses a Windows scheduled task and asks for one confirmation during setup; if the task cannot be created, the setup stops instead of pretending.
- **English and Russian**, switchable live.
- Settings and logs in `%APPDATA%\GhostWire\`; one instance only; asks for UAC on launch.

## Quick start

1. Run `GhostWire-Setup-*.exe`, choose shortcuts and whether the app should always start as administrator. The no-UAC option needs one Windows confirmation during setup.
2. Launch GhostWire from the shortcut and confirm UAC.
3. Start the game and join a match.
4. If the bottom strip says the process is not running, open **Settings → Traffic → Detect** and pick the game.
5. Press **Start** or the hotkey; hold for 3-10 seconds.

The strip shows `held/seen`, so you can see the filter working. `KA` counts packets Keep-Alive rescued from the hold.

From source instead:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

## Modes

| Mode | Dropped | Your screen | Others see |
| --- | --- | --- | --- |
| Freeze | Inbound | Opponents freeze | You move normally |
| Teleport | Both | Nobody moves | You freeze; you snap on release |

## Keep-Alive

The value is the **UDP payload length**, without IP/UDP headers. Packets up to N bytes bypass the hold; large game-state packets stay held. Use the smallest value that keeps the game connected. After a session the log lists the most common payload sizes, so you can pick N from real data instead of guessing.

## Hotkeys

- Default `Ctrl+Shift+G`, strict mode on.
- Modifiers-only combinations (`Ctrl`, `Ctrl+Shift`) are supported.
- Mouse: `mouse_middle`, `mouse_x1`, `mouse_x2`. Left/right clicks are reserved for the interface.
- If the game runs as administrator, GhostWire must too, otherwise Windows does not deliver global input.

## Configuration

`config.json` and `logs\` live in `%APPDATA%\GhostWire\`. `auto_update` (default `true`) controls automatic update downloads. A config next to an older build is copied there once. Key file `config.example.json` is in the repository; a corrupt config is renamed to `config.json.broken`.

## Build

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean GhostWire.spec
```

Or `powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1` to build the app, helper, installer and no-temp fallback. Results: `dist\GhostWire-<version>.exe`, `dist\GhostWire-Setup-<version>.exe` and `dist\GhostWire-NoTemp-<version>.zip`.

## Troubleshooting
- If the portable one-file build reports `Could not create temporary directory!`, download `GhostWire-NoTemp-*.zip` from Releases, extract it, and run `GhostWire.exe` with the `_internal` folder beside it.

- **Start opens the admin dialog** — confirm UAC or use **Restart as administrator**.
- **No packets matched** — wrong process name or no match joined yet; use **Detect**, then wait for `... sockets`.
- **The game catches up for 1-5 s after release** — the server resends what was dropped. Keep holds to 3-10 s and stop in a calm moment.
- **Taskbar pin** — Windows blocks programmatic pinning; after installation open the Start Menu, right-click GhostWire, choose **Pin to taskbar**.
- **Uninstall** — use Windows Settings → Apps, or the **Remove** button in the setup. The setup installs `uninstall.exe` and registers it in Apps & Features.
- **Update check failed** — GitHub is unreachable or rate-limited; download the latest release manually from the Releases page.

## Scope

GhostWire is a network-laboratory and single-player testing tool. Use it only where lag switching is allowed. Traffic control needs WinDivert and administrator rights.

---

# GhostWire (Русский)

Компактный lag-switch для Windows: находит UDP-сокеты игры и удерживает только их через WinDivert, не трогая остальной трафик.

**Скачать:** [последний релиз](https://github.com/v33z10/GhostWire/releases/latest). `GhostWire-Setup-*.exe` — обычная установка, `GhostWire-*.exe` — портативная версия. Windows 10/11; для управления трафиком нужны права администратора.

![Панель](docs/screenshot-control-ru.png)

## Возможности

- **Freeze** — удерживает входящий поток: соперники замирают у вас, ваш ввод доходит до сервера.
- **Teleport** — удерживает оба направления: у вас никто не двигается, вас тоже не видят; после отпускания вы прыгаете к серверной позиции.
- **Keep-Alive** — пропускает UDP payload до N байт (1-9999), чтобы heartbeat не оборвался. Для Freeze ставьте 1-64; большие значения пропускают движение и ослабляют удержание. `9999` фактически отключает удержание.
- **Автообновление** с GitHub-релизов с проверкой SHA-256; установка при выходе или по кнопке.
- **Быстрая остановка** — чтение пакетов с коротким таймаутом, поэтому handle закрывается и интернет возвращается сразу.
- **Установщик** с тёмным закруглённым интерфейсом: ярлыки на рабочем столе и в меню Пуск, опциональный запуск от администратора без UAC (через задачу Windows), `uninstall.exe` для «Установки и удаления программ». Режим без UAC создаёт задачу Windows и просит одно подтверждение при установке; если задачу создать нельзя, установка не притворяется успешной.
- Авто-стоп, глобальные хоткеи, поверх окон, мини-режим, звуки, EN/RU.
- Настройки и логи в `%APPDATA%\GhostWire\`; один экземпляр; UAC при запуске.

## Быстрый старт

Запустите `GhostWire-Setup-*.exe`, выберите ярлыки и режим администратора. Для режима без UAC установщик один раз попросит подтверждение Windows. Затем откройте GhostWire и войдите в матч. Если внизу написано, что процесс не найден — **Настройки → Трафик → Определить**. Нажмите **Запустить**, держите 3-10 секунд.

## Хоткеи и Keep-Alive

Хоткей по умолчанию `Ctrl+Shift+G`; можно `Ctrl`, `Ctrl+Shift`, среднюю/боковые кнопки мыши. ЛКМ и ПКМ зарезервированы за интерфейсом.

Keep-Alive считает длину UDP payload без заголовков. Ставьте минимальное значение, при котором игра не отключается; после сессии лог покажет частые размеры пакетов.

## Сборка и проблемы

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
```

Результат: `dist\GhostWire-<версия>.exe` и `dist\GhostWire-Setup-<версия>.exe`.

- Нет прав — подтвердите UAC или нажмите **Перезапустить от админа**.
- Нет пакетов — проверьте процесс через **Определить** и дождитесь матча.
- Игра догоняет 1-5 с после стопа — сервер досылает отброшенное; держите удержание 3-10 с.
- Закрепить на панели задач — Windows запрещает программам делать это самим; после установки откройте меню Пуск, ПКМ по GhostWire → **Закрепить на панели задач**.
- Удаление — через «Параметры → Приложения» или кнопку **Удалить** в установщике. Setup ставит `uninstall.exe` и регистрирует его в системе.
- Не проверяются обновления — GitHub недоступен или сработал лимит; скачайте релиз вручную.

Инструмент для сетевых тестов и одиночной игры. Используйте только там, где lag switching разрешён.
