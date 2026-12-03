# GhostWire

A compact always-on-top panel for holding game traffic on demand. GhostWire resolves a target process, collects its UDP sockets, and filters only those through WinDivert, so the two hold modes affect the game and nothing else on the machine.

The window is 460x520 and can collapse into a 460x78 mini bar while you play.

## Screenshots

| Control panel | Mini bar over the game |
| --- | --- |
| ![Control panel](docs/screenshot-control-dark.png) | ![Mini bar](docs/screenshot-mini.png) |

| Light theme | Settings |
| --- | --- |
| ![Light theme](docs/screenshot-control-light.png) | ![Settings](docs/screenshot-settings-dark.png) |

| Russian interface | Hotkey recorder |
| --- | --- |
| ![Russian interface](docs/screenshot-control-dark-ru.png) | ![Hotkey recorder](docs/screenshot-dialog-hotkey.png) |

## Features

- **Process-scoped traffic hold.** The filter is built from the target process' own UDP ports; other applications are never touched.
- **Freeze and Teleport.** Inbound hold and outbound hold, selected from the panel.
- **Keep-Alive.** Hex byte patterns that always pass the filter, so the game keeps its heartbeat.
- **Auto-shutdown.** Countdown in seconds with a live timer.
- **Global hotkeys.** Keyboard combinations and mouse buttons, with strict mode on by default.
- **Always on top.** The panel stays above the game; mini mode reduces it to a single bar.
- **Sound cues.** Separate activation and deactivation sounds, file pickers, previews and reset.
- **English and Russian**, switched instantly without a restart.
- **Own icon set** (33 vector icons, light and dark variants, 1x/2x/3x) and a dark or light theme built with CustomTkinter.

## How traffic control works

1. On activation GhostWire resolves the target image name to PIDs (`psutil`).
2. It reads the Windows UDP endpoint table (`GetExtendedUdpTable`) and collects the local ports owned by those PIDs.
3. It opens a WinDivert handle with a filter limited to exactly those ports:

   ```text
   udp and ((udp.SrcPort == 53640 or udp.DstPort == 53640) or ...)
   ```

4. The packet thread re-injects everything except the held direction:
   - `Freeze` drops inbound packets: the client stops receiving server updates, so opponents freeze on your screen while your input still reaches the server.
   - `Teleport` drops outbound packets: the server stops receiving your input, so you appear frozen to other players while you still see them.
5. A monitor thread refreshes the port list every two seconds and reopens the handle when the game opens new sockets.
6. Packets containing a keep-alive byte pattern always bypass the hold.

Because the filter never matches the whole machine, unrelated UDP traffic is left alone. The default target is `RobloxPlayerBeta.exe`.

## Requirements

- Windows 10 or Windows 11
- Python 3.10 or newer (developed on 3.15)
- Administrator rights for real traffic control (WinDivert installs a kernel driver)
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

1. If the bottom strip says **Administrator rights required**, click **Elevate** and confirm the UAC prompt.
2. Start the game and join a match.
3. Wait until the strip shows **RobloxPlayerBeta.exe · N sockets**.
4. Press **Start** or the hotkey. The status changes to ACTIVE and the timer appears if auto-shutdown is enabled.

## If it looks like nothing happens

| What the panel shows | Meaning | Fix |
| --- | --- | --- |
| Simulation — traffic is not modified | Backend is set to simulation | Settings > Traffic > Backend > Process |
| Administrator rights required | WinDivert cannot start without elevation | Click Elevate, or run the exe as administrator |
| Not running: RobloxPlayerBeta.exe | The image name does not match a running process | Settings > Traffic > Target process |
| Waiting for UDP traffic | The process has no UDP sockets yet | Join a match, then press Start again |
| Session starts, no visible effect | Hold window too short, or the game reconnects quickly | Hold for 3-10 seconds and watch the other players |

Both modes only become visible after a few seconds of held traffic, and the game may resynchronise immediately after release.

## Modes

| Mode | Dropped direction | What you see | What others see |
| --- | --- | --- | --- |
| Freeze | Inbound | Opponents stop moving | You keep moving normally |
| Teleport | Outbound | Opponents keep moving | You appear frozen |

Select the mode before starting a session. Switching during an active session is supported and applies immediately.

## Keep-Alive

Patterns are hex bytes in any of these forms:

```text
0x1F 0x2B A0
1F 2B A0
0x1F2BA0
```

Open the editor with the code icon in the Keep-Alive tile. To find useful bytes, capture the game's traffic in Wireshark and look at the small UDP packet the client sends every second or two; the pattern match is a plain substring search over the UDP payload.

## Hotkeys

- Default: `Ctrl+Shift+G`, strict mode enabled.
- The recorder accepts modifiers plus a key, or a mouse button: `mouse_left`, `mouse_right`, `mouse_middle`, `mouse_x1`, `mouse_x2`.
- Keys are resolved through Windows virtual-key codes, so the shortcut works on any keyboard layout.
- Strict mode requires the pressed set to match the combination exactly: with `W` held the shortcut is ignored until you release it. Loose mode fires as soon as the combination is held.
- One press triggers one toggle; the engine re-arms only after the combination is released.
- If the game runs elevated, GhostWire must run elevated too, otherwise Windows does not deliver global input to it.

## Compact panel and mini mode

- The panel opens at 460x520 and remembers its height and position in `config.json`.
- The chevron in the header collapses it to a 460x78 bar with status, mode, timer and the Start button.
- The expand button restores the previous geometry.
- Always on top is enabled by default, so the bar stays above the game.

## Configuration

`config.json` next to the executable (or the project root when running from source):

| Key | Type | Meaning |
| --- | --- | --- |
| `language` | `"en"` / `"ru"` | Interface language |
| `theme` | `"dark"` / `"light"` | Appearance |
| `mode` | `"freeze"` / `"teleport"` | Last selected mode |
| `network_module` | `"process"` / `"null"` | Real backend or simulation |
| `network_process` | string | Target image name; several names may be comma-separated |
| `keepalive_enabled` | bool | Keep-Alive switch |
| `keepalive_bytes` | list of strings | Hex byte patterns |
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

A corrupt file is renamed to `config.json.broken` instead of crashing the app.

## Build an executable

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean GhostWire.spec
```

or:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

The result is `dist\GhostWire.exe` with icons and locales embedded. The WinDivert driver is bundled through `pydivert`; run the executable as administrator to use real traffic control.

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
│       ├── udp_table.py        # GetExtendedUdpTable wrapper
│       ├── null_module.py      # simulation backend
│       ├── patterns.py         # hex byte-pattern parsing
│       └── __init__.py         # backend factory
├── hotkeys/                    # token model, VK map, engine, recorder
├── audio/player.py             # pygame mixer with graceful fallbacks
├── locales/                    # en.json, ru.json, runtime translator
├── ui/                         # compact shell, theme, icons, views, dialogs
├── assets/icons/               # dark/, light/, mask/, svg/ and 1x/2x/3x PNGs
├── tools/                      # icon builder, screenshot capture, self-check
└── docs/                       # screenshots and icon sheets
```

## Writing a game-specific backend

`core/network/base.py` defines the contract (`activate`, `deactivate`, `set_mode`, `set_keepalive_bytes`). `ProcessUdpNetworkModule` implements the full loop and exposes two hooks:

```python
from core.network.process_module import ProcessUdpNetworkModule


class MyGameModule(ProcessUdpNetworkModule):
    name = "mygame"

    def _should_hold(self, packet) -> bool:
        # Narrow the hold to specific remote ports if needed.
        return super()._should_hold(packet)

    def _on_keepalive(self, packet, handle) -> None:
        # Craft and send a heartbeat reply for this protocol.
        return None
```

Register it in `core/network/__init__.py` and set `"network_module"` accordingly.

## Sounds and formats

Defaults are `C:\Windows\Media\Windows Notify System Generic.wav` for activation and `C:\Windows\Media\Windows Ding.wav` for deactivation. WAV, MP3, OGG and FLAC decode directly through SDL_mixer; other containers are transcoded with `ffmpeg` when available, otherwise the Windows default sound is played.

## Localisation

Strings live in `locales/en.json` and `locales/ru.json`. Copy `en.json`, translate the values, and add the file to `locales/`; the switcher and `config.json` validation pick it up automatically. `tools/selfcheck.py` verifies key and placeholder parity between catalogs.

## Development checks

```powershell
python tools/selfcheck.py                 # settings, config, patterns, hotkeys, UDP table, module logic
python tools/selfcheck.py --ui            # the above plus a live window, mini mode and dialogs
python tools/capture_screenshots.py       # refresh docs/screenshot-*.png
python tools/build_icons.py --sheet       # regenerate icons and contact sheets
```

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `cannot open WinDivert: ...` | Not elevated. Restart as administrator. |
| Hotkeys do nothing in game | The game runs elevated; start GhostWire elevated too. |
| No sockets for the process | Join a match first; the UDP socket appears only in game. |
| Antivirus complains | PyInstaller executables and pynput hooks are frequently flagged; add an exclusion. |
| No sound | Check the path with the preview button; install `ffmpeg` for M4A. |
| Settings reset after an update | `config.json` was not next to the new executable; copy it over. |

## Scope

GhostWire changes traffic only through the backend you enable and only for the configured process. WinDivert requires administrator rights, may be flagged by anti-cheat software, and should only be used where the rules of the game and the service allow it.

---

# GhostWire (Русский)

Компактная панель поверх игры для удержания трафика по команде. GhostWire находит целевой процесс, собирает его UDP-сокеты и фильтрует только их через WinDivert, поэтому режимы действуют на игру и ни на что больше.

Окно занимает 460x520 и сворачивается в полосу 460x78, пока вы играете.

## Скриншоты

| Панель управления | Мини-режим поверх игры |
| --- | --- |
| ![Панель управления](docs/screenshot-control-dark.png) | ![Мини-режим](docs/screenshot-mini.png) |

| Светлая тема | Настройки |
| --- | --- |
| ![Светлая тема](docs/screenshot-control-light.png) | ![Настройки](docs/screenshot-settings-dark.png) |

| Русский интерфейс | Запись хоткея |
| --- | --- |
| ![Русский интерфейс](docs/screenshot-control-dark-ru.png) | ![Запись хоткея](docs/screenshot-dialog-hotkey.png) |

## Возможности

- **Удержание только для процесса.** Фильтр строится из UDP-портов целевого процесса; другие приложения не затрагиваются.
- **Freeze и Teleport.** Удержание входящего и исходящего потока, выбор на панели.
- **Keep-Alive.** Hex-шаблоны, которые всегда проходят мимо фильтра, чтобы игра не теряла heartbeat.
- **Авто-выключение.** Отсчёт в секундах с живым таймером.
- **Глобальные хоткеи.** Комбинации клавиш и кнопки мыши, строгий режим включён по умолчанию.
- **Поверх всех окон.** Панель держится над игрой; мини-режим сокращает её до одной полосы.
- **Звуки.** Отдельные звуки запуска и остановки, выбор файла, прослушивание, сброс.
- **English и Русский** с мгновенным переключением без перезапуска.
- **Собственный набор иконок** (33 векторные иконки, светлый и тёмный варианты, 1x/2x/3x) и тёмная или светлая тема на CustomTkinter.

## Как это работает

1. При активации GhostWire находит PID по имени процесса (`psutil`).
2. Читает системную таблицу UDP-эндпоинтов (`GetExtendedUdpTable`) и собирает локальные порты этих PID.
3. Открывает WinDivert с фильтром строго по этим портам:

   ```text
   udp and ((udp.SrcPort == 53640 or udp.DstPort == 53640) or ...)
   ```

4. Поток обработки пакетов возвращает всё, кроме удерживаемого направления:
   - `Freeze` отбрасывает входящие: клиент перестаёт получать обновления сервера, соперники замирают у вас на экране, а ваш ввод продолжает доходить до сервера.
   - `Teleport` отбрасывает исходящие: сервер перестаёт получать ввод, для других вы замираете, но их движение вы видите.
5. Поток-монитор раз в две секунды обновляет список портов и переоткрывает handle, если игра открыла новые сокеты.
6. Пакеты с байтами Keep-Alive всегда проходят мимо удержания.

Фильтр никогда не покрывает весь компьютер, поэтому посторонний UDP-трафик не затрагивается. Целевой процесс по умолчанию - `RobloxPlayerBeta.exe`.

## Требования

- Windows 10 или Windows 11
- Python 3.10 или новее (разработка на 3.15)
- Права администратора для реального удержания трафика (WinDivert ставит драйвер ядра)
- Опционально: `ffmpeg` в `PATH` для звуков `.m4a`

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

1. Если нижняя строка показывает **Нужны права администратора**, нажмите **От админа** и подтвердите UAC.
2. Запустите игру и зайдите в матч.
3. Дождитесь строки **RobloxPlayerBeta.exe · N сокетов**.
4. Нажмите **Запустить** или хоткей. Статус сменится на АКТИВНО, а при включённом авто-выключении появится таймер.

## Если кажется, что ничего не происходит

| Что показывает панель | Значение | Что делать |
| --- | --- | --- |
| Симуляция — трафик не изменяется | Бэкенд стоит на симуляции | Настройки > Трафик > Бэкенд > Процесс |
| Нужны права администратора | WinDivert не стартует без повышения прав | Нажмите «От админа» или запустите exe от администратора |
| Не запущен: RobloxPlayerBeta.exe | Имя образа не совпадает с запущенным процессом | Настройки > Трафик > Целевой процесс |
| Ожидание UDP-трафика | У процесса ещё нет UDP-сокетов | Зайдите в матч и нажмите «Запустить» снова |
| Сессия активна, эффекта нет | Слишком короткое удержание или игра быстро переподключается | Держите 3-10 секунд и смотрите на соперников |

Оба режима становятся заметны через несколько секунд удержания; после отпускания игра может сразу синхронизироваться.

## Режимы

| Режим | Что отбрасывается | Что видите вы | Что видят другие |
| --- | --- | --- | --- |
| Freeze | Входящие | Соперники останавливаются | Вы двигаетесь как обычно |
| Teleport | Исходящие | Соперники продолжают двигаться | Вы выглядите застывшим |

Режим выбирается до запуска сессии. Переключение во время активной сессии поддерживается и применяется сразу.

## Keep-Alive

Шаблоны - hex-байты в любом из видов:

```text
0x1F 0x2B A0
1F 2B A0
0x1F2BA0
```

Редактор открывается иконкой кода в плитке Keep-Alive. Чтобы найти нужные байты, снимите трафик игры в Wireshark и посмотрите небольшой UDP-пакет, который клиент отправляет раз в одну-две секунды: совпадение ищется как подстрока в payload.

## Хоткеи

- По умолчанию: `Ctrl+Shift+G`, строгий режим включён.
- Рекордер принимает модификаторы плюс клавишу или кнопку мыши: `mouse_left`, `mouse_right`, `mouse_middle`, `mouse_x1`, `mouse_x2`.
- Клавиши определяются по виртуальным кодам Windows, поэтому комбинация работает при любой раскладке.
- Строгий режим требует точного совпадения набора: при зажатом `W` комбинация игнорируется до отпускания. Свободный режим срабатывает, как только комбинация входит в набор зажатого.
- Одно нажатие даёт одно переключение; движок взводится заново только после отпускания комбинации.
- Если игра запущена с повышенными правами, GhostWire тоже должен быть запущен от администратора, иначе Windows не передаёт ему глобальный ввод.

## Компактная панель и мини-режим

- Панель открывается размером 460x520 и запоминает высоту и позицию в `config.json`.
- Шеврон в шапке сворачивает её в полосу 460x78 со статусом, режимом, таймером и кнопкой запуска.
- Кнопка разворота возвращает прежнюю геометрию.
- «Поверх всех окон» включено по умолчанию, поэтому полоса остаётся над игрой.

## Конфигурация

`config.json` рядом с исполняемым файлом (или в корне проекта при запуске из исходников):

| Ключ | Тип | Назначение |
| --- | --- | --- |
| `language` | `"en"` / `"ru"` | Язык интерфейса |
| `theme` | `"dark"` / `"light"` | Тема |
| `mode` | `"freeze"` / `"teleport"` | Последний режим |
| `network_module` | `"process"` / `"null"` | Реальный бэкенд или симуляция |
| `network_process` | строка | Имя целевого процесса; можно несколько через запятую |
| `keepalive_enabled` | bool | Переключатель Keep-Alive |
| `keepalive_bytes` | список строк | Hex-шаблоны |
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

Повреждённый файл переименовывается в `config.json.broken`, вместо того чтобы ронять приложение.

## Сборка .exe

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean GhostWire.spec
```

или:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

Результат - `dist\GhostWire.exe` со встроенными иконками и локалями. Драйвер WinDivert включается через `pydivert`; для реального управления трафиком запускайте exe от администратора.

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
│       ├── udp_table.py        # обёртка GetExtendedUdpTable
│       ├── null_module.py      # симуляция
│       ├── patterns.py         # разбор hex-шаблонов
│       └── __init__.py         # фабрика бэкендов
├── hotkeys/                    # модель, VK-карта, движок, рекордер
├── audio/player.py             # pygame mixer с резервными вариантами
├── locales/                    # en.json, ru.json, переводчик
├── ui/                         # компактная оболочка, тема, иконки, экраны
├── assets/icons/               # dark/, light/, mask/, svg/ и PNG 1x/2x/3x
├── tools/                      # сборка иконок, скриншоты, self-check
└── docs/                       # скриншоты и контактные листы
```

## Свой бэкенд под игру

Контракт описан в `core/network/base.py` (`activate`, `deactivate`, `set_mode`, `set_keepalive_bytes`). `ProcessUdpNetworkModule` уже реализует цикл и предоставляет два хука:

```python
from core.network.process_module import ProcessUdpNetworkModule


class MyGameModule(ProcessUdpNetworkModule):
    name = "mygame"

    def _should_hold(self, packet) -> bool:
        # При необходимости сузьте удержание до конкретных удалённых портов.
        return super()._should_hold(packet)

    def _on_keepalive(self, packet, handle) -> None:
        # Здесь можно собрать и отправить ответ на heartbeat.
        return None
```

Модуль регистрируется в `core/network/__init__.py` и выбирается ключом `"network_module"`.

## Звуки и форматы

По умолчанию используются `C:\Windows\Media\Windows Notify System Generic.wav` для запуска и `C:\Windows\Media\Windows Ding.wav` для остановки. WAV, MP3, OGG и FLAC декодируются напрямую через SDL_mixer; остальные контейнеры конвертируются через `ffmpeg`, если он доступен, иначе играет стандартный звук Windows.

## Локализация

Строки лежат в `locales/en.json` и `locales/ru.json`. Скопируйте `en.json`, переведите значения и положите файл в `locales/`; переключатель и проверка `config.json` подхватят его автоматически. `tools/selfcheck.py` проверяет совпадение ключей и плейсхолдеров.

## Проверки при разработке

```powershell
python tools/selfcheck.py                 # настройки, конфиг, шаблоны, хоткеи, UDP-таблица, логика модуля
python tools/selfcheck.py --ui            # то же плюс живое окно, мини-режим и диалоги
python tools/capture_screenshots.py       # обновить docs/screenshot-*.png
python tools/build_icons.py --sheet       # пересобрать иконки и контактные листы
```

## Возможные проблемы

| Симптом | Причина и решение |
| --- | --- |
| `cannot open WinDivert: ...` | Нет прав администратора. Перезапустите от администратора. |
| Хоткеи не работают в игре | Игра запущена от администратора; запустите GhostWire так же. |
| У процесса нет сокетов | Сначала зайдите в матч: UDP-сокет появляется только в игре. |
| Антивирус ругается | Сборки PyInstaller и хуки pynput часто попадают под эвристику; добавьте исключение. |
| Нет звука | Проверьте путь кнопкой прослушивания; для M4A установите `ffmpeg`. |
| Настройки сбросились после обновления | `config.json` не лежал рядом с новым exe; скопируйте его. |

## Область применения

GhostWire изменяет трафик только через включённый бэкенд и только для настроенного процесса. WinDivert требует прав администратора, может определяться античит-системами и должен использоваться только там, где это разрешено правилами игры и сервиса.
