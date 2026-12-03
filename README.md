# GhostWire

[![Latest release](https://img.shields.io/github/v/release/v33z10/GhostWire)](https://github.com/v33z10/GhostWire/releases/latest)

A compact Windows lag switch. GhostWire finds the game's UDP sockets and holds only that traffic through WinDivert; the rest of the machine is untouched.

**Download:** [latest release](https://github.com/v33z10/GhostWire/releases/latest) · Windows 10/11 · administrator rights required.

![Control panel](docs/screenshot-control-dark.png)

## Features

- **Process-scoped hold** — only the selected process's UDP sockets are filtered.
- **Freeze** — drops inbound traffic: opponents freeze on your screen, your input still reaches the server.
- **Teleport** — drops both directions: nobody moves on your screen, nobody sees you move; on release you snap to the server position.
- **Keep-Alive** — forwards UDP payloads up to N bytes (1-9999) so the heartbeat survives. `9999` is effectively pass-through.
- **Auto-stop**, global hotkeys, always-on-top, mini mode, activation/deactivation sounds.
- **English and Russian**, switchable live.
- Settings and logs in `%APPDATA%\GhostWire\`; one instance only; asks for UAC on launch.

## Quick start

1. Run the downloaded `GhostWire-*.exe` and confirm UAC.
2. Start the game and join a match.
3. If the bottom strip says the process is not running, open **Settings → Traffic → Detect** and pick the game.
4. Press **Start** or the hotkey; hold for 3-10 seconds.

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

`config.json` and `logs\` live in `%APPDATA%\GhostWire\`. A config next to an older build is copied there once. Key file `config.example.json` is in the repository; a corrupt config is renamed to `config.json.broken`.

## Build

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean GhostWire.spec
```

Or `powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1`. The result is `dist\GhostWire.exe`.

## Troubleshooting

- **Start opens the admin dialog** — confirm UAC or use **Restart as administrator**.
- **No packets matched** — wrong process name or no match joined yet; use **Detect**, then wait for `... sockets`.
- **The game catches up for 1-5 s after release** — the server resends what was dropped. Keep holds to 3-10 s and stop in a calm moment.

## Scope

GhostWire is a network-laboratory and single-player testing tool. Use it only where lag switching is allowed. Traffic control needs WinDivert and administrator rights.

---

# GhostWire (Русский)

Компактный lag-switch для Windows: находит UDP-сокеты игры и удерживает только их через WinDivert, не трогая остальной трафик.

**Скачать:** [последний релиз](https://github.com/v33z10/GhostWire/releases/latest) · Windows 10/11 · нужны права администратора.

![Панель](docs/screenshot-control-ru.png)

## Возможности

- **Freeze** — удерживает входящий поток: соперники замирают у вас, ваш ввод доходит до сервера.
- **Teleport** — удерживает оба направления: у вас никто не двигается, вас тоже не видят; после отпускания вы прыгаете к серверной позиции.
- **Keep-Alive** — пропускает UDP payload до N байт (1-9999), чтобы heartbeat не оборвался. `9999` фактически отключает удержание.
- Авто-стоп, глобальные хоткеи, поверх окон, мини-режим, звуки, EN/RU.
- Настройки и логи в `%APPDATA%\GhostWire\`; один экземпляр; UAC при запуске.

## Быстрый старт

Запустите exe, подтвердите UAC, войдите в матч. Если внизу написано, что процесс не найден — **Настройки → Трафик → Определить**. Нажмите **Запустить**, держите 3-10 секунд. Счётчики `held/seen` и `KA` показывают работу фильтра.

## Хоткеи и Keep-Alive

Хоткей по умолчанию `Ctrl+Shift+G`; можно `Ctrl`, `Ctrl+Shift`, среднюю/боковые кнопки мыши. ЛКМ и ПКМ зарезервированы за интерфейсом.

Keep-Alive считает длину UDP payload без заголовков. Ставьте минимальное значение, при котором игра не отключается; после сессии лог покажет частые размеры пакетов.

## Сборка и проблемы

```powershell
python -m PyInstaller --noconfirm --clean GhostWire.spec
```

- Нет прав — подтвердите UAC или нажмите **Перезапустить от админа**.
- Нет пакетов — проверьте процесс через **Определить** и дождитесь матча.
- Игра догоняет 1-5 с после стопа — сервер досылает отброшенное; держите удержание 3-10 с.

Инструмент для сетевых тестов и одиночной игры. Используйте только там, где lag switching разрешён.
