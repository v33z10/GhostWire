# GhostWire

[![Latest release](https://img.shields.io/github/v/release/v33z10/GhostWire)](https://github.com/v33z10/GhostWire/releases/latest)

A compact Windows tool for UDP network testing. GhostWire looks up UDP sockets for the selected process and excludes ports also owned by other processes.

**Download:** [latest release](https://github.com/v33z10/GhostWire/releases/latest). Use `GhostWire-Setup-*.exe` for a normal install, or the portable `GhostWire-*.exe`. Windows 10/11; administrator rights are required for traffic control.

![Control panel](docs/screenshot-control-dark.png)

## Features

- **Process-scoped hold** — only the selected process's UDP sockets are filtered.
- **Freeze** — drops inbound traffic: opponents freeze on your screen, your input still reaches the server.
- **Teleport** — drops both directions: nobody moves on your screen, nobody sees you move; on release you snap to the server position.
- **Keep-Alive** — forwards UDP payloads up to N bytes (1-9999) so the heartbeat survives. For Freeze use 1-64; large values pass movement updates and weaken the hold. `9999` is effectively pass-through.
- **Auto-stop**, global hotkeys, always-on-top, mini mode, activation/deactivation sounds.
- **Updates** use a complete setup package. In-app installation requires the expected size, SHA-256 digest and Authenticode signatures from the same signing certificate. When GitHub rate-limits the API, GhostWire checks the public release page and its metadata. Windows requests administrator approval for Setup.
- **Stop and recovery** — GhostWire stops new capture, returns recent inbound UDP updates within a short drain window, and closes the filter before confirming Stop. Application or server retries can take longer. The localhost UDP test measures recovery on your own computer.
- **Tools** in Settings open the logs folder, copy a diagnostics report, run the localhost UDP test, browse session history, export CSV, and import, export or selectively reset settings.
- **UDP lab** under Settings → Tools generates its own traffic on localhost. Select a direction to test with loss, delay and jitter. The lab shows the UDP payload per probe, received counts and the delay queue. Save profiles for repeat runs. F8 works inside the lab window with Hold or Toggle behavior. The optional Windows Mini-HUD shows the time remaining.
- **Installer** with desktop and Start Menu shortcuts and `uninstall.exe` for Windows Settings. Setup detects an existing copy and offers to reinstall it while keeping settings and logs.
- **English and Russian**, switchable live.
- Settings and logs in `%APPDATA%\GhostWire\`; one instance only.

## Quick start

1. Run `GhostWire-Setup-*.exe` from your Windows administrator account and approve the Windows prompt. Setup installs GhostWire in `Program Files`. Close GhostWire before reinstalling or removing it.
2. Open the installed GhostWire from the same account. Windows Task Scheduler launches it with administrator rights using the permission granted during Setup.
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

With filtering stopped and the target's connection active, click **Measure (20s)**. GhostWire estimates the minimum threshold that covers the small, regular UDP packets in the selected mode's directions. If a direction lacks a regular signal, it uses the most frequent payload size between 1 and 512 bytes for that direction. A lower estimate appears below Keep-Alive with its own projected packet count and an **Apply** button. Whether a session stays connected depends on the application's protocol and the server.

## Hotkeys

- Default `Ctrl+Shift+G`, strict mode on.
- Modifiers-only combinations (`Ctrl`, `Ctrl+Shift`) are supported.
- Mouse: `mouse_middle`, `mouse_x1`, `mouse_x2`. Left/right clicks are reserved for the interface.
- Assign a separate Stop shortcut in Settings. Test Shortcut previews the toggle shortcut while leaving the session state unchanged.
- If the game runs as administrator, GhostWire must too, otherwise Windows does not deliver global input.

## Configuration

`config.json`, `sessions.json` and `logs\` live in `%APPDATA%\GhostWire\`. `auto_update` controls checking at startup and `auto_download` controls downloading. Installation requires the **Install and restart** action. Invalid settings files are preserved as `*.broken`. Settings import and reset create a backup before applying changes.

## Build

```powershell
python -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
```

Build on Windows x64 with Python 3.15.2 and the .NET Framework C# compiler. Pass `-SigningThumbprint` with the publisher certificate's thumbprint and, if needed, `-SignToolPath` with Windows SDK SignTool. The release script verifies signed files and creates `dist\GhostWire-Update.json` from the final Setup package. Upload the JSON beside Setup in the same GitHub release for in-app checking when the API is rate-limited. [Microsoft SignTool documentation](https://learn.microsoft.com/en-us/windows/win32/seccrypto/using-signtool-to-sign-a-file)

## Troubleshooting
- If the portable one-file build reports `Could not create temporary directory!`, download `GhostWire-NoTemp-*.zip` from Releases, extract it, and run `GhostWire.exe` with the `_internal` folder beside it.
- Setup writes installation errors to `%APPDATA%\GhostWire\logs\setup.log`.

- **Start opens the admin dialog** — confirm UAC or use **Restart as administrator**.
- **No packets matched** — wrong process name or no match joined yet; use **Detect**, then wait for `... sockets`.
- **Pages or games resume gradually** — GhostWire closes its driver handle before showing Stop. The program or server may need time to retry packets lost during the session. Use **Settings → Tools → Diagnostics** to measure localhost recovery.
- **Taskbar pin** — Windows blocks programmatic pinning; after installation open the Start Menu, right-click GhostWire, choose **Pin to taskbar**.
- **Uninstall** — use Windows Settings → Apps, or **Remove** in setup. Close GhostWire first. Uninstall preserves settings, logs and other files in the chosen directory.
- **Unsigned builds or a new signing certificate** — update by running a trusted setup manually.

## Scope

GhostWire is a network-laboratory and single-player testing tool. Use it only where lag switching is allowed. Traffic control needs WinDivert and administrator rights.

---

# GhostWire (Русский)

Компактная программа для тестирования UDP в Windows. GhostWire находит сокеты выбранного процесса и исключает порты, которыми владеют другие процессы.

**Скачать:** [последний релиз](https://github.com/v33z10/GhostWire/releases/latest). `GhostWire-Setup-*.exe` — обычная установка, `GhostWire-*.exe` — портативная версия. Windows 10/11; для управления трафиком нужны права администратора.

![Панель](docs/screenshot-control-ru.png)

## Возможности

- **Freeze** — удерживает входящий поток: соперники замирают у вас, ваш ввод доходит до сервера.
- **Teleport** — удерживает оба направления: у вас никто не двигается, вас тоже не видят; после отпускания вы прыгаете к серверной позиции.
- **Keep-Alive** — пропускает UDP payload до N байт (1-9999), чтобы heartbeat не оборвался. Для Freeze ставьте 1-64; большие значения пропускают движение и ослабляют удержание. `9999` фактически отключает удержание.
- **Обновления** используют полный установщик. При лимите API GhostWire проверяет публичную страницу релиза и файл метаданных. Установка из приложения проверяет размер, SHA-256 и совпадение действительных подписей Authenticode. Windows запрашивает права администратора для установщика.
- **Остановка** сразу прекращает перехват. GhostWire возвращает недавние входящие UDP-пакеты и закрывает фильтр. Игра или сайт могут дольше ждать очередной отправки. Длительность локального восстановления можно измерить в диагностике.
- **Настройки → Инструменты** открывают папку логов, отчёт диагностики, проверку UDP на localhost, историю сессий, экспорт CSV и перенос настроек.
- **Стенд UDP** в разделе «Настройки → Инструменты» генерирует тестовый трафик на localhost. Выберите направление, потери, задержку и джиттер. Стенд показывает полезную нагрузку одного пакета, число полученных пакетов и очередь. Сохраните параметры для повторных тестов. В окне стенда F8 работает на удержание или переключение. Mini-HUD в Windows показывает оставшееся время теста.
- **Установщик** создаёт ярлыки и добавляет `uninstall.exe` для Windows. Если GhostWire уже установлен, кнопка «Переустановить» заменяет файлы программы и сохраняет настройки и журналы.
- Авто-стоп, глобальные хоткеи, поверх окон, мини-режим, звуки, EN/RU.
- Настройки и логи в `%APPDATA%\GhostWire\`; один экземпляр приложения.

## Быстрый старт

Перед переустановкой или удалением закройте GhostWire. Запустите `GhostWire-Setup-*.exe` из своей учётной записи администратора и подтвердите запрос Windows. Установщик размещает программу в `Program Files`. При дальнейшем запуске GhostWire из той же учётной записи Планировщик заданий Windows запускает его с правами администратора без повторного запроса UAC.

## Хоткеи и Keep-Alive

Хоткей по умолчанию `Ctrl+Shift+G`; можно `Ctrl`, `Ctrl+Shift`, среднюю/боковые кнопки мыши. ЛКМ и ПКМ зарезервированы за интерфейсом.

Keep-Alive считает длину UDP payload без заголовков. Ставьте минимальное значение, при котором игра не отключается; после сессии лог покажет частые размеры пакетов.

Остановите фильтрацию и нажмите **Замер (20с)** при стабильном соединении выбранного процесса. GhostWire оценивает минимальный порог, покрывающий небольшие регулярные UDP-пакеты в направлениях выбранного режима. Если в каком-то направлении регулярных пакетов нет, программа берёт самый частый размер полезной нагрузки от 1 до 512 байт для этого направления. Меньшая оценка появляется под полем Keep-Alive вместе с расчётом пропуска и кнопкой **Применить**. Сохранение соединения зависит от протокола приложения и поведения сервера.

## Сборка и проблемы

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
```

Для сборки нужны Windows x64 и Python 3.15.2. Перед сборкой выполните `python -m pip install -r requirements-build.txt`. Чтобы подписать релиз, передайте `-SigningThumbprint` и при необходимости `-SignToolPath`. Публикуйте `GhostWire-Update.json` рядом с установщиком для проверки через публичные файлы при лимите GitHub API.

- Ошибки установки записываются в `%APPDATA%\GhostWire\logs\setup.log`.
- Нет прав — подтвердите UAC или нажмите **Перезапустить от админа**.
- Нет пакетов — проверьте процесс через **Определить** и дождитесь матча.
- Игра догоняет 1-5 с после стопа — сервер досылает отброшенное; держите удержание 3-10 с.
- Закрепить на панели задач — Windows запрещает программам делать это самим; после установки откройте меню Пуск, ПКМ по GhostWire → **Закрепить на панели задач**.
- Удаление — через «Параметры → Приложения» или кнопку **Удалить** в установщике. Сначала закройте GhostWire. Настройки, журналы и посторонние файлы сохраняются.
- Для обновления неподписанной сборки или смены сертификата используйте доверенный установщик.

Инструмент для сетевых тестов и одиночной игры. Используйте только там, где lag switching разрешён.
