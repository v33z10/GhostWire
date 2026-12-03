# GhostWire

GhostWire is a Windows desktop tool for controlling game traffic on demand: hold the connection for a chosen window of time, then release it. It ships with two hold strategies, a keep-alive byte bypass, an auto-shutdown timer, global shortcuts (keyboard and mouse), separate sounds for start and stop, instant English/Russian switching, and a dark or light interface built with CustomTkinter.

The packet layer is deliberately isolated: the application talks to a `NetworkModule` interface, so you can plug in a backend tailored to a specific game without touching the UI.

## Screenshots

| Control, dark | Control, light |
| --- | --- |
| ![Control dark](docs/screenshot-control-dark.png) | ![Control light](docs/screenshot-control-light.png) |

| Settings | Hotkey recorder |
| --- | --- |
| ![Settings](docs/screenshot-settings-dark.png) | ![Hotkey dialog](docs/screenshot-dialog-hotkey.png) |

Russian interface and the keep-alive editor:

| Control, Russian | Keep-Alive bytes |
| --- | --- |
| ![Control Russian](docs/screenshot-control-dark-ru.png) | ![Keep-Alive dialog](docs/screenshot-dialog-keepalive.png) |

## Features

- **Two modes.** `Freeze` holds inbound updates, `Teleport` holds outbound input. Both are selected from a segmented control on the main screen.
- **Keep-Alive.** A list of hex byte patterns that always pass the filter, so the game keeps its heartbeat and does not drop the session after 10-15 seconds.
- **Auto-shutdown.** A countdown in seconds that deactivates the session automatically and shows the remaining time.
- **Global hotkeys.** Record any combination, including mouse buttons (left, right, middle, side buttons). Re-pressing the combination stops the session early.
- **Strict hotkeys (on by default).** With strict mode the combination only fires when every other key is released; without it you can hold `W` and press the shortcut mid-movement.
- **Always on top.** Keeps the window above the game.
- **Sound cues.** Separate enable switches, file pickers, previews and reset-to-Windows-default for activation and deactivation sounds.
- **Instant localisation.** English and Russian, switchable at any time without a restart. All strings live in `locales/en.json` and `locales/ru.json`.
- **Own icon set.** 30 vector icons rendered to PNG at 1x/2x/3x in both light and dark variants, plus editable SVG sources. No emoji anywhere in the interface.
- **Persistent settings.** Everything is stored in `config.json` next to the executable and validated on load.

## Requirements

- Windows 10 or Windows 11
- Python 3.10 or newer (developed and tested on 3.15)
- Administrator rights for the WinDivert backend (not required for the default simulation module)

## Quick start

```powershell
git clone https://github.com/<your-account>/GhostWire.git
cd GhostWire
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

The application starts with the safe `null` network module: the interface, hotkeys, sounds, timer and keep-alive bookkeeping all work, but no packets are modified. Switch to the real backend in `config.json` when you are ready:

```json
"network_module": "pydivert"
```

## Build an executable

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean GhostWire.spec
```

or use the helper script:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

The result is `dist\GhostWire.exe`, a single file with the icons and locales embedded. On first run it creates `config.json` next to the executable. Start it as administrator if you use the WinDivert backend.

## Project layout

```text
GhostWire/
├── main.py                     # entry point, logging, window bootstrap
├── config/                     # typed settings + atomic JSON persistence
│   ├── paths.py                # app dir, config path, Windows sound defaults
│   ├── settings.py             # Settings dataclass and validation
│   └── manager.py              # load/save with quarantine of broken files
├── core/
│   ├── controller.py           # session state machine, timer, sound cues
│   ├── models.py               # Mode / Status enums
│   └── network/
│       ├── base.py             # NetworkModule interface
│       ├── null_module.py      # pass-through simulation (default)
│       ├── pydivert_module.py  # WinDivert packet loop with extension hooks
│       ├── patterns.py         # hex byte-pattern parsing
│       └── __init__.py         # backend factory
├── hotkeys/
│   ├── model.py                # token parsing, canonical order, aliases
│   ├── vkmap.py                # virtual-key codes to tokens (layout safe)
│   ├── listener.py             # global engine, strict-mode evaluation
│   └── recorder.py             # capture dialog backend
├── audio/player.py             # pygame mixer, ffmpeg fallback, winsound fallback
├── locales/                    # en.json, ru.json, runtime translator
├── ui/
│   ├── app.py                  # window shell, navigation, wiring
│   ├── theme.py                # palettes, fonts, colour pairs
│   ├── icons.py                # themed icon cache with runtime tinting
│   ├── widgets.py              # cards, segmented control, switches, toasts
│   ├── views/                  # dashboard and settings
│   └── dialogs/                # hotkey recorder and keep-alive editor
├── assets/
│   ├── app.ico
│   └── icons/                  # dark/, light/, mask/, svg/ + 1x/2x/3x PNGs
├── tools/
│   ├── build_icons.py          # regenerates the icon set and contact sheets
│   └── selfcheck.py            # contract and UI smoke tests
└── docs/                       # screenshots and icon sheets
```

## Plugging in a game-specific network module

`core/network/base.py` defines the contract:

```python
class NetworkModule(ABC):
    def activate(self, mode: Mode) -> None: ...
    def deactivate(self) -> None: ...
    def set_mode(self, mode: Mode) -> None: ...
    def set_keepalive_bytes(self, patterns: Sequence[str]) -> None: ...
    @property
    def is_active(self) -> bool: ...
```

The bundled `PyDivertNetworkModule` implements the handle lifecycle, a worker thread, keep-alive matching and mode-aware dropping. Two hooks are meant to be overridden:

```python
from core.models import Mode
from core.network.pydivert_module import PyDivertNetworkModule


class MyGameModule(PyDivertNetworkModule):
    """Example: hold everything except the heartbeat on port 27015."""

    name = "mygame"
    description = "My game backend"

    def _should_hold(self, packet) -> bool:
        if packet.dst_port != 27015 and packet.src_port != 27015:
            return False
        return super()._should_hold(packet)

    def _on_keepalive(self, packet, handle) -> None:
        # Craft the echo reply here, then re-inject it:
        #   reply = copy.deepcopy(packet)
        #   reply.src_addr, reply.dst_addr = packet.dst_addr, packet.src_addr
        #   reply.src_port, reply.dst_port = packet.dst_port, packet.src_port
        #   reply.payload = build_echo_reply(packet.payload)
        #   handle.send(reply)
        return None
```

Register it in `core/network/__init__.py`:

```python
if key == "mygame":
    return MyGameModule()
```

and select it in `config.json`:

```json
"network_module": "mygame"
```

Notes on the bundled loop:

- `Freeze` drops inbound packets, `Teleport` drops outbound packets.
- Packets containing any configured keep-alive pattern bypass the hold and are forwarded.
- The worker thread never raises into the UI: failures are recorded in `last_error` and reported through the controller event stream.
- WinDivert installs a kernel driver, so `activate()` requires administrator rights.

## Keep-Alive byte patterns

Patterns are hex bytes in any of these forms:

```text
0x1F 0x2B A0
1F 2B A0
0x1F2BA0
```

The dialog accepts one pattern per row and validates them before saving. To find the right bytes, capture the game's traffic in Wireshark (or with the module's own logging), look for the small UDP packet the client and server exchange every second or two, and copy the identifying bytes from its payload.

## Hotkeys

- Default: `Ctrl+Shift+G`, strict mode enabled.
- Recording accepts modifiers plus one key, or a mouse button: `mouse_left`, `mouse_right`, `mouse_middle`, `mouse_x1`, `mouse_x2`.
- Keys are resolved through Windows virtual-key codes, so the shortcut works the same on any keyboard layout.
- Strict mode compares the pressed set exactly: with `W` held the combination is ignored until you release it. Loose mode accepts the combination as a subset of whatever is held.
- The engine fires once per press and re-arms only after the combination is released, so auto-repeat cannot toggle the session repeatedly.

If a shortcut does not fire while the game is focused, the game is probably running elevated. Start GhostWire as administrator as well: Windows does not deliver global input from a normal process to an elevated window.

## Configuration reference

`config.json` next to the executable:

| Key | Type | Meaning |
| --- | --- | --- |
| `language` | `"en"` / `"ru"` | Interface language |
| `theme` | `"dark"` / `"light"` | Appearance |
| `mode` | `"freeze"` / `"teleport"` | Last selected hold strategy |
| `keepalive_enabled` | bool | Keep-Alive switch |
| `keepalive_bytes` | list of strings | Hex byte patterns |
| `auto_shutdown_enabled` | bool | Auto-shutdown switch |
| `auto_shutdown_seconds` | 1-3600 | Countdown length |
| `hotkey_enabled` | bool | Global shortcut switch |
| `hotkey` | string | Canonical combination, for example `ctrl+shift+g` |
| `strict_hotkey` | bool | Strict-mode switch |
| `always_on_top` | bool | Window stays above other windows |
| `sound_activation_enabled` | bool | Play a sound on start |
| `sound_activation_path` | string | Activation sound file |
| `sound_deactivation_enabled` | bool | Play a sound on stop |
| `sound_deactivation_path` | string | Deactivation sound file |
| `network_module` | `"null"` / `"pydivert"` | Backend selection |
| `window_geometry` | string | Last window position and size |

Invalid values are replaced with defaults, and a corrupt file is renamed to `config.json.broken` instead of crashing the application.

## Sounds and formats

The defaults are `C:\Windows\Media\Windows Notify System Generic.wav` for activation and `C:\Windows\Media\Windows Ding.wav` for deactivation. WAV, MP3, OGG and FLAC are decoded by SDL_mixer directly. M4A and other containers that SDL_mixer cannot read are converted through `ffmpeg` when it is available on `PATH` (the result is cached in the system temp folder); without ffmpeg the request degrades to the Windows system sound.

## Localisation

Strings live in `locales/en.json` and `locales/ru.json` as nested objects. To add a language, copy `en.json`, translate the values, and drop the file into `locales/` - the switcher and `config.json` validation pick it up automatically. `tools/selfcheck.py` verifies that both catalogs contain the same keys and the same format placeholders.

## Development checks

```powershell
python tools/selfcheck.py          # settings, config, patterns, hotkeys, controller, locales
python tools/selfcheck.py --ui     # the above plus a live window and dialog smoke test
python tools/build_icons.py --sheet  # regenerate icons and docs/icons_dark.png, docs/icons_light.png
```

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `cannot open WinDivert handle` | The process is not elevated. Run GhostWire as administrator. |
| Hotkeys do nothing in game | The game runs elevated; start GhostWire as administrator too. |
| Shortcut fires while typing in another app | Disable the hotkey switch, or record a combination you do not type. |
| No sound when starting or stopping | The path is missing or the format is unsupported; use the preview button to test, and install `ffmpeg` for M4A. |
| Window is behind the game | Enable "Always on top". |
| Settings reset after an update | `config.json` was not next to the new executable; copy it over. |

## Scope

GhostWire modifies traffic only through the backend you enable. The default module is a simulation. The WinDivert backend requires administrator rights, may be flagged by anti-cheat software, and should only be used where the rules of the game and the service allow it.

---

# GhostWire (Русский)

GhostWire - настольное приложение для Windows, которое удерживает игровой трафик по команде и затем отпускает его. Внутри два режима удержания, обход фильтра по байтовым шаблонам Keep-Alive, таймер авто-выключения, глобальные хоткеи (клавиатура и мышь), отдельные звуки запуска и остановки, мгновенное переключение языков English/Русский и тёмная или светлая тема на CustomTkinter.

Сетевой слой изолирован: интерфейс общается только с `NetworkModule`, поэтому под конкретную игру можно подключить собственный бэкенд, не трогая UI.

## Скриншоты

| Управление, тёмная тема | Управление, светлая тема |
| --- | --- |
| ![Управление, тёмная](docs/screenshot-control-dark.png) | ![Управление, светлая](docs/screenshot-control-light.png) |

| Настройки | Запись хоткея |
| --- | --- |
| ![Настройки](docs/screenshot-settings-dark.png) | ![Запись хоткея](docs/screenshot-dialog-hotkey.png) |

Русский интерфейс и редактор Keep-Alive:

| Управление, русский | Байты Keep-Alive |
| --- | --- |
| ![Управление, русский](docs/screenshot-control-dark-ru.png) | ![Диалог Keep-Alive](docs/screenshot-dialog-keepalive.png) |

## Возможности

- **Два режима.** `Freeze` удерживает входящие обновления, `Teleport` - исходящие данные. Переключатель находится на главном экране.
- **Keep-Alive.** Список hex-шаблонов, которые всегда проходят мимо фильтра, чтобы игра не разорвала сессию через 10-15 секунд.
- **Авто-выключение.** Обратный отсчёт в секундах: по истечении программа сама деактивируется, а на экране видно оставшееся время.
- **Глобальные хоткеи.** Запись любой комбинации, включая кнопки мыши (левая, правая, средняя, боковые). Повторное нажатие останавливает сессию досрочно.
- **Строгий режим (включён по умолчанию).** Хоткей срабатывает только после отпускания всех остальных клавиш. Без него можно зажать `W` и нажать комбинацию в движении.
- **Поверх всех окон.** Окно остаётся над игрой.
- **Звуки.** Отдельные переключатели, выбор файла, прослушивание и сброс к стандартному звуку Windows для запуска и остановки.
- **Мгновенная локализация.** English и Русский, переключение без перезапуска. Все строки лежат в `locales/en.json` и `locales/ru.json`.
- **Собственные иконки.** 30 векторных иконок в PNG 1x/2x/3x для тёмной и светлой темы плюс редактируемые SVG. Эмодзи в интерфейсе нет.
- **Сохранение настроек.** Всё хранится в `config.json` рядом с исполняемым файлом и проверяется при загрузке.

## Требования

- Windows 10 или Windows 11
- Python 3.10 или новее (разработка и проверка на 3.15)
- Права администратора для бэкенда WinDivert (для модуля-симуляции не нужны)

## Быстрый старт

```powershell
git clone https://github.com/<your-account>/GhostWire.git
cd GhostWire
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Приложение стартует с безопасным модулем `null`: интерфейс, хоткеи, звуки, таймер и учёт Keep-Alive работают, но пакеты не изменяются. Для реального удержания переключите бэкенд в `config.json`:

```json
"network_module": "pydivert"
```

## Сборка .exe

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean GhostWire.spec
```

или через вспомогательный скрипт:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

Результат - `dist\GhostWire.exe`: один файл со встроенными иконками и локалями. При первом запуске рядом создаётся `config.json`. Для WinDivert запускайте от имени администратора.

## Структура проекта

```text
GhostWire/
├── main.py                     # точка входа, логирование, запуск окна
├── config/                     # типизированные настройки и атомарный JSON
├── core/
│   ├── controller.py           # состояние сессии, таймер, звуки
│   ├── models.py               # Mode / Status
│   └── network/                # интерфейс модуля и реализации
├── hotkeys/                    # модель, виртуальные коды, движок, рекордер
├── audio/player.py             # pygame mixer, ffmpeg и winsound как резерв
├── locales/                    # en.json, ru.json, переводчик
├── ui/                         # оболочка, тема, иконки, виджеты, экраны, диалоги
├── assets/                     # app.ico и icons/{dark,light,mask,svg}
├── tools/                      # build_icons.py и selfcheck.py
└── docs/                       # скриншоты и контактные листы иконок
```

## Подключение модуля под конкретную игру

Контракт находится в `core/network/base.py`:

```python
class NetworkModule(ABC):
    def activate(self, mode: Mode) -> None: ...
    def deactivate(self) -> None: ...
    def set_mode(self, mode: Mode) -> None: ...
    def set_keepalive_bytes(self, patterns: Sequence[str]) -> None: ...
    @property
    def is_active(self) -> bool: ...
```

Готовая реализация `PyDivertNetworkModule` уже содержит цикл обработки пакетов, работу с keep-alive и учёт режима. Переопределяются два хука:

```python
from core.network.pydivert_module import PyDivertNetworkModule


class MyGameModule(PyDivertNetworkModule):
    name = "mygame"
    description = "Модуль моей игры"

    def _should_hold(self, packet) -> bool:
        if packet.dst_port != 27015 and packet.src_port != 27015:
            return False
        return super()._should_hold(packet)

    def _on_keepalive(self, packet, handle) -> None:
        # Здесь собирается ответ на эхо-запрос и отправляется через handle.send(...)
        return None
```

Модуль регистрируется в `core/network/__init__.py` и выбирается в `config.json`:

```json
"network_module": "mygame"
```

Особенности встроенного цикла:

- `Freeze` отбрасывает входящие пакеты, `Teleport` - исходящие.
- Пакеты, содержащие любой шаблон Keep-Alive, всегда проходят дальше.
- Ошибки воркера не всплывают в UI: они попадают в `last_error` и в поток событий контроллера.
- WinDivert ставит драйвер ядра, поэтому `activate()` требует прав администратора.

## Байты Keep-Alive

Шаблоны принимаются в любом из видов:

```text
0x1F 0x2B A0
1F 2B A0
0x1F2BA0
```

Диалог принимает по шаблону на строку и проверяет их перед сохранением. Чтобы найти нужные байты, снимите трафик игры в Wireshark: сервер и клиент обмениваются небольшим UDP-пакетом раз в одну-две секунды, из его payload и берутся опознавательные байты.

## Хоткеи

- По умолчанию: `Ctrl+Shift+G`, строгий режим включён.
- Запись принимает модификаторы плюс клавишу или кнопку мыши: `mouse_left`, `mouse_right`, `mouse_middle`, `mouse_x1`, `mouse_x2`.
- Клавиши определяются по виртуальным кодам Windows, поэтому комбинация работает при любой раскладке.
- Строгий режим требует точного совпадения нажатого набора: при зажатом `W` комбинация игнорируется до отпускания. Свободный режим срабатывает, как только комбинация входит в набор зажатого.
- Движок срабатывает один раз за нажатие и взводится заново только после отпускания комбинации, поэтому автоповтор не переключает сессию.

Если хоткей не срабатывает при активной игре, скорее всего игра запущена от администратора. Запустите GhostWire тоже от администратора: Windows не передаёт глобальный ввод из обычного процесса в привилегированное окно.

## Параметры config.json

| Ключ | Тип | Назначение |
| --- | --- | --- |
| `language` | `"en"` / `"ru"` | Язык интерфейса |
| `theme` | `"dark"` / `"light"` | Тема |
| `mode` | `"freeze"` / `"teleport"` | Последний режим |
| `keepalive_enabled` | bool | Переключатель Keep-Alive |
| `keepalive_bytes` | список строк | Hex-шаблоны |
| `auto_shutdown_enabled` | bool | Авто-выключение |
| `auto_shutdown_seconds` | 1-3600 | Длительность отсчёта |
| `hotkey_enabled` | bool | Глобальный хоткей |
| `hotkey` | строка | Каноническая комбинация, например `ctrl+shift+g` |
| `strict_hotkey` | bool | Строгий режим |
| `always_on_top` | bool | Окно поверх остальных |
| `sound_activation_enabled` | bool | Звук при запуске |
| `sound_activation_path` | строка | Файл звука запуска |
| `sound_deactivation_enabled` | bool | Звук при остановке |
| `sound_deactivation_path` | строка | Файл звука остановки |
| `network_module` | `"null"` / `"pydivert"` | Сетевой бэкенд |
| `window_geometry` | строка | Позиция и размер окна |

Некорректные значения заменяются значениями по умолчанию, а повреждённый файл переименовывается в `config.json.broken`, вместо того чтобы ронять приложение.

## Звуки и форматы

По умолчанию используются `C:\Windows\Media\Windows Notify System Generic.wav` для запуска и `C:\Windows\Media\Windows Ding.wav` для остановки. WAV, MP3, OGG и FLAC декодируются SDL_mixer напрямую. M4A и другие контейнеры, которые SDL_mixer не читает, конвертируются через `ffmpeg`, если он есть в `PATH` (результат кэшируется в системном temp); без ffmpeg проигрывается системный звук Windows.

## Локализация

Строки лежат в `locales/en.json` и `locales/ru.json` в виде вложенных объектов. Чтобы добавить язык, скопируйте `en.json`, переведите значения и положите файл в `locales/` - переключатель и проверка `config.json` подхватят его автоматически. `tools/selfcheck.py` проверяет совпадение ключей и плейсхолдеров в обоих каталогах.

## Проверка при разработке

```powershell
python tools/selfcheck.py            # настройки, конфиг, шаблоны, хоткеи, контроллер, локали
python tools/selfcheck.py --ui       # то же плюс живое окно и диалоги
python tools/build_icons.py --sheet  # пересобрать иконки и docs/icons_dark.png, docs/icons_light.png
```

## Возможные проблемы

| Симптом | Причина и решение |
| --- | --- |
| `cannot open WinDivert handle` | Нет прав администратора. Запустите GhostWire от администратора. |
| Хоткеи не работают в игре | Игра запущена от администратора; запустите GhostWire так же. |
| Хоткей срабатывает при вводе текста в другом приложении | Отключите переключатель хоткея или выберите комбинацию, которую не набираете. |
| Нет звука при запуске или остановке | Путь к файлу неверен или формат не поддержан; проверьте кнопкой прослушивания и установите `ffmpeg` для M4A. |
| Окно уходит под игру | Включите «Поверх всех окон». |
| Настройки сбросились после обновления | `config.json` не лежал рядом с новым .exe; скопируйте его. |

## Область применения

GhostWire изменяет трафик только через включённый вами бэкенд. Стандартный модуль - симуляция. Бэкенд WinDivert требует прав администратора, может определяться античит-системами и должен использоваться только там, где это разрешено правилами игры и сервиса.
