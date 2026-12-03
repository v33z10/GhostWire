# GhostWire

[![Latest release](https://img.shields.io/github/v/release/v33z10/GhostWire)](https://github.com/v33z10/GhostWire/releases/latest)

**Download:** [latest release](https://github.com/v33z10/GhostWire/releases/latest) (Windows 10/11, administrator rights required).

A compact, always-on-top panel for holding game traffic on demand. GhostWire resolves the target process, collects its UDP sockets, and filters only those through WinDivert, so the two hold modes affect the game and nothing else on the machine.

The window is about 420x440, dark with an orange accent and a transparent orange ghost mark (no plate behind icons), and collapses into a 420x72 mini bar while you play. The header shows the program version and the author, v33z10, in the same line.

## Screenshots

| Control panel | Mini bar |
| --- | --- |
| ![Control panel](docs/screenshot-control-dark.png) | ![Mini bar](docs/screenshot-mini.png) |

| Settings | Hotkey recorder |
| --- | --- |
| ![Settings](docs/screenshot-settings.png) | ![Hotkey recorder](docs/screenshot-dialog-hotkey.png) |

| Russian interface | Process picker |
| --- | --- |
| ![Russian interface](docs/screenshot-control-ru.png) | ![Process picker](docs/screenshot-dialog-process.png) |

## Features

- **Process-scoped traffic hold.** Only the UDP sockets of the selected process are filtered.
- **Freeze and Teleport.** Freeze holds inbound traffic; Teleport holds both directions and snaps to the authoritative position on release.
- **Keep-Alive by packet size.** Payloads up to N bytes (1-9999) bypass the hold, so the game keeps its heartbeat. 9999 effectively forwards almost everything and weakens the hold; use the smallest value that keeps the game connected.
- **Auto-shutdown.** Countdown in seconds with a live timer.
- **Global hotkeys.** Keyboard combinations and mouse buttons, strict mode on by default.
- **Always on top** with a one-click mini mode.
- **Automatic elevation.** On launch GhostWire asks for administrator rights so traffic control works immediately; if you decline, the panel still opens and explains what is missing.
- **One instance only.** A second launch focuses the existing copy instead of starting another traffic filter.
- **Sound cues.** Separate activation and deactivation sounds with preview and reset.
- **English and Russian**, switched instantly.
- **Live diagnostics.** The bottom strip shows the target process, socket count and `held/seen` packet counters.

## How traffic control works

1. On activation GhostWire resolves the target image name to PIDs (`psutil`).
2. It reads the Windows UDP endpoint table (`GetExtendedUdpTable`) and collects the local ports owned by those PIDs.
3. It opens a WinDivert handle with a filter limited to exactly those ports:

   ```text
   udp and ((udp.SrcPort == 53640 or udp.DstPort == 53640) or ...)
   ```

4. Every matching packet is re-injected except the held direction:
   - `Freeze` drops inbound packets: your client stops receiving server updates, so opponents freeze on your screen while your input still reaches the server.
   - `Teleport` drops packets in both directions: you stop seeing updates and the server stops receiving your input. Nobody moves on your screen, nobody sees you move, and on release the client snaps to the authoritative position - the teleport. Keep-Alive above ~200 lets packets through and weakens the effect.
5. Packets are read and re-injected one by one through the stable pydivert path. A monitor thread refreshes the port list every two seconds and reopens the handle only when the game moves to a completely different port set.
6. Payloads of the configured Keep-Alive size are always forwarded.

The filter never matches the whole machine, so unrelated UDP traffic is untouched. The default targets are `RobloxPlayerBeta.exe` and `Windows10Universal.exe` (the Microsoft Store build); pick any other process with **Detect**.

> WinDivert installs a kernel driver, so real traffic control requires administrator rights. Without elevation the panel opens normally, but **Start** explains the requirement instead of pretending to work.

## Requirements

- Windows 10 or Windows 11
- Python 3.10 or newer (developed on 3.15)
- Administrator rights for real traffic control
- Optional: `ffmpeg` on `PATH` for `.m4a` sounds

## Quick start

```powershell
git clone https://github.com/<your-account>/GhostWire.git
cd GhostWire
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Then:

1. The UAC prompt appears on launch. If you decline it, pressing **Start** offers **Restart as administrator** again.
2. Start the game and join a match. If the bottom strip says `Not running`, open Settings > Traffic > **Detect** and pick the process with the most sockets.
3. Wait for `RobloxPlayerBeta.exe · N sockets`, then press **Start** or the hotkey.
4. Hold for 3-10 seconds and watch the result; the strip shows `held/seen` so you can see the filter working.

## Reading the status strip

| Text | Meaning |
| --- | --- |
| `Administrator rights required` | WinDivert cannot start; press Elevate or run as administrator |
| `Simulation — traffic is not modified` | Settings > Traffic > Backend is set to Simulation |
| `Not running: RobloxPlayerBeta.exe` | The image name does not match a running process; use Detect |
| `Waiting for UDP traffic` | The process has no UDP sockets yet; join a match |
| `RobloxPlayerBeta.exe · 3 sockets` | Ready to hold |
| `... · held 42/seen 128` | Holding works; 42 of 128 packets were dropped |
| `... · KA 0` | Keep-Alive is on but no small packet has matched yet; raise the size |

If the session runs for three seconds with `seen 0`, the panel warns you: no packet matched the filter, so either the process or the game state is wrong.

## Modes

| Mode | Dropped direction | What you see | What others see |
| --- | --- | --- | --- |
| Freeze | Inbound | Opponents stop moving | You keep moving normally |
| Teleport | Both directions | Nobody moves on your screen | Nobody sees you move; you snap on release |

## Keep-Alive

Keep-Alive is a maximum packet payload size, not a byte pattern. The length is the UDP payload only, without the IP/UDP headers. Set the field to a size slightly above the game's heartbeat payload (1-9999 bytes, for example `180` or `500`). Every held packet whose payload is at most that size is forwarded, while the large game-state packets stay held. `9999` is effectively pass-through and disables the hold. After each session the log records the most common payload sizes and how many packets Keep-Alive rescued, so you can verify the heartbeat size instead of guessing.

Open the field in the panel, type the size and press Enter or click elsewhere (the value commits on focus loss). The value is stored in `%APPDATA%\GhostWire\config.json` and survives restarts.

## Hotkeys

- Default: `Ctrl+Shift+G`, strict mode enabled.
- The recorder accepts modifiers, a key, or a mouse button: `mouse_middle`, `mouse_x1`, `mouse_x2`. Left and right clicks are reserved for the window, so Save and Cancel always work.
- Modifier-only shortcuts are supported: `Ctrl`, `Ctrl+Shift`, `Alt+Shift` and so on. A bare modifier fires every time it is pressed.
- Keys are resolved through Windows virtual-key codes, so the shortcut works on any keyboard layout.
- Strict mode requires the pressed set to match the combination exactly; loose mode fires as soon as the combination is held.

If the game runs elevated, GhostWire must run elevated as well, otherwise Windows does not deliver global input to it.

## Configuration

`config.json` in `%APPDATA%\GhostWire\` (Roaming). A config left next to an older build is copied there once on first launch; logs live in `%APPDATA%\GhostWire\logs\`:

| Key | Type | Meaning |
| --- | --- | --- |
| `language` | `"en"` / `"ru"` | Interface language |
| `mode` | `"freeze"` / `"teleport"` | Last selected mode |
| `network_module` | `"process"` / `"null"` | Real backend or simulation |
| `network_process` | string | Target image names, comma-separated (default: web and Store builds) |
| `keepalive_enabled` | bool | Keep-Alive switch |
| `keepalive_size` | 1-9999 | Maximum payload size forwarded during a hold |
| `auto_shutdown_enabled` | bool | Auto-shutdown switch |
| `auto_shutdown_seconds` | 1-3600 | Countdown length |
| `hotkey_enabled` | bool | Global shortcut switch |
| `hotkey` | string | Canonical combination, for example `ctrl+shift+g` |
| `strict_hotkey` | bool | Strict-mode switch |
| `always_on_top` | bool | Keep the panel above other windows |
| `sound_activation_enabled` | bool | Play a sound on start |
| `sound_activation_path` | string | Activation sound file |
| `sound_deactivation_enabled` | bool | Play a sound on stop |
| `sound_deactivation_path` | string | Deactivation sound file |
| `window_geometry` | string | Last panel position and size |

The window is dark-only; there is no light theme. A corrupt file is renamed to `config.json.broken` instead of crashing the app.

## Build an executable

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean GhostWire.spec
```

or:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

The result is `dist\GhostWire.exe` with icons and locales embedded. Run it as administrator to use real traffic control.

## Project layout

```text
GhostWire/
├── main.py                     # entry point, logging, window bootstrap
├── config/                     # typed settings + atomic JSON persistence
├── core/
│   ├── controller.py           # session state machine, timer, sound cues
│   ├── platform.py             # administrator checks and elevation
│   ├── models.py               # Mode / Status
│   └── network/
│       ├── base.py             # NetworkModule interface
│       ├── process_module.py   # WinDivert UDP hold for a process
│       ├── udp_table.py        # endpoint table and process summary
│       ├── null_module.py      # simulation backend
│       └── __init__.py         # backend factory
├── hotkeys/                    # token model, VK map, engine, recorder
├── audio/player.py             # pygame mixer with graceful fallbacks
├── locales/                    # en.json, ru.json, runtime translator
├── ui/                         # flat dark shell, theme, icons, views, dialogs
├── assets/icons/               # dark icons, masks and SVG sources
├── tools/                      # icon builder, screenshot capture, self-check
└── docs/                       # screenshots
```

## Custom backend

`core/network/base.py` defines the contract (`activate`, `deactivate`, `set_mode`, `set_keepalive_size`). `ProcessUdpNetworkModule` implements the full loop and exposes two hooks: `_should_hold(packet)` for narrowing the hold and `_on_keepalive(packet, handle)` for synthesising a heartbeat reply.

Register a subclass in `core/network/__init__.py` and select it through `network_module`.

## Sounds and formats

Defaults are `C:\Windows\Media\Windows Notify System Generic.wav` for activation and `C:\Windows\Media\Windows Ding.wav` for deactivation. WAV, MP3, OGG and FLAC decode directly through SDL_mixer; other containers are transcoded with `ffmpeg` when available, otherwise the Windows default sound is played.

## Development checks

```powershell
python tools/selfcheck.py                 # settings, config, hotkeys, UDP table, hold logic
python tools/selfcheck.py --ui            # plus a live window, mini mode and dialogs
python tools/capture_screenshots.py       # refresh docs/screenshot-*.png
python tools/build_icons.py --sheet       # regenerate icons
```

For isolated runs set `GHOSTWIRE_CONFIG` to a temp path and `GHOSTWIRE_NO_ELEVATE=1` to skip the launch UAC prompt (the tests do this automatically).

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| Start opens an administrator dialog | WinDivert needs elevation; confirm the UAC prompt |
| `held 0/seen 0` after a few seconds | Wrong process or no game traffic yet; use Detect and join a match |
| `Not running: ...` | The image name is wrong; pick the process from the list |
| Hotkeys do nothing in game | The game runs elevated; start GhostWire elevated too |
| Hold has no visible effect | Hold for 3-10 seconds; the game may resynchronise quickly after release |
| Antivirus complains | PyInstaller executables and pynput hooks are often flagged; add an exclusion |
| After Stop the game catches up for 1-5 s | The server's reliable channel resends what was dropped. GhostWire flushes its queue on stop, but the remaining pause is Roblox reconciliation; keep holds to 3-10 s. |
| No sound | Check the path with the preview button; install `ffmpeg` for M4A |

## Scope

GhostWire changes traffic only through the backend you enable and only for the configured process. WinDivert requires administrator rights, may be flagged by anti-cheat software, and should only be used where the rules of the game and the service allow it.

---

# GhostWire (Русский)

Компактная панель поверх игры для удержания трафика по команде. GhostWire находит целевой процесс, собирает его UDP-сокеты и фильтрует только их через WinDivert, поэтому режимы действуют на игру и ни на что больше.

Окно примерно 420x440, тёмное с оранжевым акцентом и прозрачным оранжевым призраком (без плашек под иконками), сворачивается в полосу 420x72. В шапке в одной строке видны версия и автор, v33z10.

## Скриншоты

| Панель | Мини-режим |
| --- | --- |
| ![Панель](docs/screenshot-control-dark.png) | ![Мини-режим](docs/screenshot-mini.png) |

| Настройки | Запись хоткея |
| --- | --- |
| ![Настройки](docs/screenshot-settings.png) | ![Запись хоткея](docs/screenshot-dialog-hotkey.png) |

| Русский интерфейс | Выбор процесса |
| --- | --- |
| ![Русский интерфейс](docs/screenshot-control-ru.png) | ![Выбор процесса](docs/screenshot-dialog-process.png) |

## Возможности

- **Удержание только для процесса.** Фильтруются только UDP-сокеты выбранного процесса.
- **Freeze и Teleport.** Freeze удерживает входящий поток; Teleport удерживает оба направления и после отпускания прыгает к серверной позиции.
- **Keep-Alive по размеру пакета.** Payload до N байт (1-9999) проходит мимо удержания, чтобы игра не теряла heartbeat. 9999 фактически пропускает почти всё и ослабляет удержание; ставьте минимальное значение, при котором игра не отключается.
- **Авто-выключение.** Отсчёт в секундах с живым таймером.
- **Глобальные хоткеи.** Клавиатура и кнопки мыши, строгий режим включён.
- **Поверх всех окон** и мини-режим в один клик.
- **Автоматическое повышение прав.** При запуске GhostWire сразу запрашивает права администратора, чтобы управление трафиком работало без лишних шагов; при отказе панель открывается и объясняет, чего не хватает.
- **Только один экземпляр.** Повторный запуск не создаёт второй фильтр трафика.
- **Звуки.** Отдельные звуки запуска и остановки, прослушивание, сброс.
- **English и Русский** с мгновенным переключением.
- **Живая диагностика.** Нижняя строка показывает процесс, число сокетов и счётчики `удержано/всего`.

## Как это работает

1. При активации GhostWire находит PID по имени процесса (`psutil`).
2. Читает таблицу UDP-эндпоинтов Windows (`GetExtendedUdpTable`) и собирает локальные порты этих PID.
3. Открывает WinDivert с фильтром строго по этим портам:

   ```text
   udp and ((udp.SrcPort == 53640 or udp.DstPort == 53640) or ...)
   ```

4. Каждый подходящий пакет возвращается в стек, кроме удерживаемого направления:
   - `Freeze` отбрасывает входящие: клиент не получает обновления сервера, соперники замирают у вас на экране, а ваш ввод продолжает доходить.
   - `Teleport` отбрасывает пакеты в обе стороны: вы не получаете обновления, сервер не получает ваш ввод. Никто не двигается у вас на экране, никто не видит вашего движения, а после отпускания клиент прыгает к серверной позиции - это и есть телепорт. Keep-Alive выше ~200 пропускает пакеты и ослабляет эффект.
5. Пакеты читаются и возвращаются по одному через стабильный путь pydivert. Поток-монитор раз в две секунды обновляет порты и переоткрывает handle только при полной смене набора портов.
6. Пакеты указанного размера Keep-Alive всегда проходят.

Фильтр никогда не покрывает весь компьютер, поэтому посторонний UDP-трафик не затрагивается. По умолчанию это `RobloxPlayerBeta.exe` и `Windows10Universal.exe` (версия из Microsoft Store); любой другой процесс выбирается кнопкой **Найти**.

> WinDivert ставит драйвер ядра, поэтому для реального удержания нужны права администратора. Без них панель открывается, но **Запуск** честно объясняет требование вместо тихой имитации работы.

## Требования

- Windows 10 или Windows 11
- Python 3.10 или новее (разработка на 3.15)
- Права администратора для реального удержания
- Опционально: `ffmpeg` в `PATH` для `.m4a`

## Быстрый старт

```powershell
git clone https://github.com/<your-account>/GhostWire.git
cd GhostWire
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Далее:

1. При запуске появится запрос UAC. Если отказаться, при нажатии **Запустить** снова откроется диалог с кнопкой **Перезапустить от админа**.
2. Запустите игру и зайдите в матч. Если строка снизу показывает `Не запущен`, откройте Настройки > Трафик > **Найти** и выберите процесс с наибольшим числом сокетов.
3. Дождитесь `RobloxPlayerBeta.exe · N сокетов` и нажмите **Запустить** или хоткей.
4. Держите 3-10 секунд и смотрите на результат; счётчики `удержано/всего` показывают, что фильтр работает.

## Как читать строку состояния

| Текст | Значение |
| --- | --- |
| `Нужны права администратора` | WinDivert не стартует; нажмите «От админа» или запустите exe от администратора |
| `Симуляция — трафик не изменяется` | В настройках выбран бэкенд «Симуляция» |
| `Не запущен: RobloxPlayerBeta.exe` | Имя не совпадает с запущенным процессом; используйте «Найти» |
| `Ожидание UDP-трафика` | У процесса ещё нет UDP-сокетов; зайдите в матч |
| `RobloxPlayerBeta.exe · 3 сокетов` | Готово к удержанию |
| `... · удержано 42/128` | Удержание работает: 42 из 128 пакетов отброшено |
| `... · KA 0` | Keep-Alive включён, но небольших пакетов пока нет; поднимите размер |

Если сессия идёт три секунды с `всего 0`, панель предупредит: ни один пакет не совпал с фильтром, значит процесс или состояние игры выбраны неверно.

## Режимы

| Режим | Что отбрасывается | Что видите вы | Что видят другие |
| --- | --- | --- | --- |
| Freeze | Входящие | Соперники останавливаются | Вы двигаетесь как обычно |
| Teleport | Обе стороны | У вас никто не двигается | Вас не видят; после отпускания вы прыгаете |

## Keep-Alive

Keep-Alive - это максимальный размер payload, а не байтовый шаблон. Длина считается по UDP payload, без заголовков IP/UDP. Укажите размер чуть больше heartbeat-пакета игры (1-9999 байт, например `180` или `500`). Все удерживаемые пакеты с payload не больше этого значения проходят, а крупные пакеты игрового состояния остаются в удержании. `9999` фактически пропускает всё и отключает удержание. После каждой сессии в лог пишутся самые частые размеры payload и сколько пакетов спас Keep-Alive - так размер heartbeat можно проверить, а не угадывать.

Поле находится на панели: введите размер и нажмите Enter или кликните в другое место (значение сохраняется при потере фокуса). Значение хранится в `%APPDATA%\GhostWire\config.json`.

## Хоткеи

- По умолчанию: `Ctrl+Shift+G`, строгий режим включён.
- Рекордер принимает модификаторы, клавишу или кнопку мыши: `mouse_middle`, `mouse_x1`, `mouse_x2`. ЛКМ и ПКМ зарезервированы за интерфейсом, поэтому Save и Cancel всегда нажимаются.
- Сочетания только из модификаторов поддерживаются: `Ctrl`, `Ctrl+Shift`, `Alt+Shift` и т.п. Одиночный модификатор срабатывает при каждом нажатии.
- Клавиши определяются по виртуальным кодам Windows, поэтому работают при любой раскладке.
- Строгий режим требует точного совпадения набора; свободный срабатывает, как только комбинация входит в набор зажатого.

Если игра запущена от администратора, GhostWire тоже должен быть запущен от администратора.

## Конфигурация

`config.json` в `%APPDATA%\GhostWire\` (Roaming). Старый конфиг рядом с прошлой сборкой один раз копируется туда при первом запуске; логи лежат в `%APPDATA%\GhostWire\logs\`:

| Ключ | Тип | Назначение |
| --- | --- | --- |
| `language` | `"en"` / `"ru"` | Язык интерфейса |
| `mode` | `"freeze"` / `"teleport"` | Последний режим |
| `network_module` | `"process"` / `"null"` | Реальный бэкенд или симуляция |
| `network_process` | строка | Имена целевых процессов через запятую (по умолчанию веб- и Store-версия) |
| `keepalive_enabled` | bool | Переключатель Keep-Alive |
| `keepalive_size` | 1-9999 | Максимальный размер payload, проходящего при удержании |
| `auto_shutdown_enabled` | bool | Авто-выключение |
| `auto_shutdown_seconds` | 1-3600 | Длительность отсчёта |
| `hotkey_enabled` | bool | Глобальный хоткей |
| `hotkey` | строка | Каноническая комбинация, например `ctrl+shift+g` |
| `strict_hotkey` | bool | Строгий режим |
| `always_on_top` | bool | Панель поверх остальных окон |
| `sound_activation_enabled` | bool | Звук при запуске |
| `sound_activation_path` | строка | Файл звука запуска |
| `sound_deactivation_enabled` | bool | Звук при остановке |
| `sound_deactivation_path` | строка | Файл звука остановки |
| `window_geometry` | строка | Последняя позиция и размер панели |

Тема только тёмная; светлой нет. Повреждённый файл переименовывается в `config.json.broken`.

## Сборка .exe

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean GhostWire.spec
```

или:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

Результат - `dist\GhostWire.exe` со встроенными иконками и локалями. Для реального удержания запускайте от администратора.

## Структура проекта

```text
GhostWire/
├── main.py                     # точка входа, логирование, запуск окна
├── config/                     # типизированные настройки и атомарный JSON
├── core/
│   ├── controller.py           # состояние сессии, таймер, звуки
│   ├── platform.py             # проверка прав и перезапуск с UAC
│   ├── models.py               # Mode / Status
│   └── network/
│       ├── base.py             # интерфейс NetworkModule
│       ├── process_module.py   # удержание UDP процесса через WinDivert
│       ├── udp_table.py        # таблица эндпоинтов и список процессов
│       ├── null_module.py      # симуляция
│       └── __init__.py         # фабрика бэкендов
├── hotkeys/                    # модель, VK-карта, движок, рекордер
├── audio/player.py             # pygame mixer с резервными вариантами
├── locales/                    # en.json, ru.json, переводчик
├── ui/                         # плоская тёмная оболочка, тема, экраны, диалоги
├── assets/icons/               # тёмные иконки, маски и SVG
├── tools/                      # сборка иконок, скриншоты, self-check
└── docs/                       # скриншоты
```

## Свой бэкенд

Контракт описан в `core/network/base.py` (`activate`, `deactivate`, `set_mode`, `set_keepalive_size`). `ProcessUdpNetworkModule` реализует цикл и предоставляет хуки `_should_hold(packet)` и `_on_keepalive(packet, handle)`.

## Звуки и форматы

По умолчанию используются `C:\Windows\Media\Windows Notify System Generic.wav` для запуска и `C:\Windows\Media\Windows Ding.wav` для остановки. WAV, MP3, OGG и FLAC декодируются через SDL_mixer; остальные контейнеры конвертируются через `ffmpeg`, иначе играет системный звук Windows.

## Проверки при разработке

```powershell
python tools/selfcheck.py                 # настройки, конфиг, хоткеи, UDP-таблица, логика удержания
python tools/selfcheck.py --ui            # плюс живое окно, мини-режим и диалоги
python tools/capture_screenshots.py       # обновить docs/screenshot-*.png
python tools/build_icons.py --sheet       # пересобрать иконки
```

Для изолированного запуска задайте `GHOSTWIRE_CONFIG` (путь к временному конфигу) и `GHOSTWIRE_NO_ELEVATE=1`, чтобы пропустить запрос UAC при старте (тесты делают это сами).

## Возможные проблемы

| Симптом | Причина и решение |
| --- | --- |
| При запуске открывается диалог прав | WinDivert требует повышения прав; подтвердите UAC |
| `удержано 0/всего 0` через несколько секунд | Неверный процесс или ещё нет игрового трафика; используйте «Найти» и зайдите в матч |
| `Не запущен: ...` | Неверное имя процесса; выберите из списка |
| Хоткеи не работают в игре | Игра запущена от администратора; запустите GhostWire так же |
| Удержание незаметно | Держите 3-10 секунд; игра может быстро синхронизироваться после отпускания |
| Антивирус ругается | Сборки PyInstaller и хуки pynput часто попадают под эвристику; добавьте исключение |
| После остановки игра догоняет 1-5 с | Надёжный канал сервера досылает отброшенное. GhostWire опустошает свою очередь при остановке, но оставшаяся пауза - синхронизация Roblox; держите удержание 3-10 с. |
| Нет звука | Проверьте путь кнопкой прослушивания; для M4A установите `ffmpeg` |

## Область применения

GhostWire изменяет трафик только через включённый бэкенд и только для настроенного процесса. WinDivert требует прав администратора, может определяться античит-системами и должен использоваться только там, где это разрешено правилами игры и сервиса.
