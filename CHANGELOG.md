# Changelog

## 1.6.1

- A running filter narrows to the remaining verified UDP ports when one of the selected sockets closes. The log records why a session stops when the target or its remaining ports disappear.
- Added a 20-second UDP packet measurement beside Keep-Alive. It estimates a minimum threshold from small, regular packets. Directions without a regular signal use the most frequent eligible payload. A lower estimate can be applied from the result beside Keep-Alive.
- Moved the UDP lab and its graph into Settings → Tools. The lab shows each probe's UDP payload size, received totals and time remaining.

### Русский

- Если один из выбранных UDP-сокетов закрывается, фильтрация продолжается на оставшихся проверенных портах. Журнал показывает причину остановки сессии, если целевой процесс или все его порты исчезли.
- Рядом с Keep-Alive появился 20-секундный замер. Он оценивает минимальный порог по небольшим регулярным пакетам. В направлениях без регулярных пакетов он берёт самый частый подходящий размер полезной нагрузки. Меньшую оценку можно применить из результата под полем Keep-Alive.
- Стенд UDP и его график доступны в «Настройки → Инструменты». Стенд показывает размер полезной нагрузки одного пакета, счётчики полученных пакетов и время до конца теста.

## 1.6.0

- Added a localhost UDP lab with independent inbound and outbound probes, configurable packet loss, delay and jitter, and a timed stop.
- View live receive counts, payload bytes and delay queue activity in the lab. The control panel shows the lab graph for the latest run.
- Use four built-in presets, save custom profiles, and choose Hold or Toggle for F8 inside the lab. The optional Windows Mini-HUD shows the remaining test time.

### Русский

- Добавлен стенд UDP на localhost. Входящие и исходящие тестовые потоки можно проверять отдельно, задавая процент потерь, задержку, джиттер и таймер авто-стопа.
- Стенд показывает полученные пакеты, байты полезной нагрузки и состояние очереди. График последнего теста виден и в панели управления.
- Доступны четыре готовых пресета и сохранение своих профилей. Клавиша F8 в окне стенда поддерживает удержание и переключение. Mini-HUD в Windows показывает время до конца теста.

## 1.5.5

- Setup applies the destination folder's Windows permissions to installed files, runtimes and shortcuts before completing. A permissions error rolls back the file being replaced.
- Fixed an import error in the packaged Setup by sharing version and removal code outside the installer entry point. The release build now runs the packaged Setup and uninstaller before assembling the download.
- Setup requires administrator approval before opening. Installed copies launch with administrator rights from the same Windows account without another prompt. Setup detects an existing copy and offers to reinstall it while preserving settings and logs.
- Stop shuts down UDP capture, returns recent inbound updates within a shorter drain window, and confirms after the filter closes. Shared ports are excluded, coverage is visible and repeated reinjection failures end the capture.
- Update installed copies with a complete verified Setup package. If the GitHub REST API is rate-limited, check public release files. Checking, downloading and installing have separate controls.
- Added diagnostics, a local UDP test, session history with CSV export, an Open logs folder button, and settings import and selective reset.
- Added process search, a Stop-only shortcut, a shortcut test, keyboard focus indicators, and window recovery across display changes.
- The author link opens the GitHub profile of v33z10(vatrushki).

### Русский

- Установщик применяет права папки назначения к файлам, библиотекам и ярлыкам GhostWire. При ошибке применения прав заменяемый файл восстанавливается.
- Исправлена ошибка импорта в собранном установщике. При сборке релиза запускаются готовые установщик и деинсталлятор, чтобы проверить загрузку модулей до упаковки.
- Установщик требует подтверждения прав администратора при открытии. Установленная копия запускается с этими правами из той же учётной записи без повторного запроса. Для уже установленной программы появляется кнопка «Переустановить». Настройки и журналы сохраняются.
- При остановке GhostWire прекращает перехват новых UDP-пакетов, возвращает недавние входящие пакеты и закрывает фильтр. Панель подтверждает остановку после закрытия фильтра. Общие порты исключаются, в панели виден охват. Повторные ошибки отправки останавливают перехват.
- Установленная копия обновляется через полный проверенный установщик. При лимите GitHub API используются публичные файлы релиза. Проверкой, скачиванием и установкой можно управлять отдельно.
- Добавлены диагностика, проверка UDP на localhost, история сессий с экспортом CSV, кнопка «Открыть папку логов», импорт и выборочный сброс настроек.
- Добавлены поиск процессов, хоткей только для остановки, проверка хоткея, подсветка фокуса клавиатуры и восстановление положения окна при смене монитора.
- Строка автора v33z10(vatrushki) открывает его профиль на GitHub.

## 1.5.4

- The Windows taskbar uses GhostWire's icon and keeps dialogs attached to the main window when minimizing and restoring it.
- Setup and the installed app can run when Windows blocks PyInstaller's temporary extraction. Setup probes for a writable installation location, rejects invalid command-line arguments and records failures in `logs/setup.log`.
- Setup fixes first-time registration in Windows Settings. If Windows blocks registration or a shortcut, Setup reports it and finishes installing with `uninstall.exe` in the app folder.
- Uninstall removes GhostWire's installed files and shortcuts while preserving settings, logs and other files in the installation folder. Removal failures are reported.
- Setup no longer creates an elevated scheduled task. Reinstalling into the same folder removes the legacy task. Setup restores the previous installation files if replacement fails.
- Updates require the expected file size, SHA-256 digest and a valid Authenticode signature from the same signing certificate. A rejected update leaves the installed executable intact. Use a trusted setup to update unsigned builds or change certificates.
- The network session stops when its process or sockets disappear. Auto-stop runs independently of the window, and a failed stop keeps the current session status instead of reporting success.
- Added the missing `psutil` dependency for process detection. Configuration files with invalid encoding recover to defaults, as do non-finite numeric settings.

### Русский

- В панели задач Windows отображается значок GhostWire. Диалоги сворачиваются и восстанавливаются вместе с главным окном.
- Установщик и установленное приложение запускаются, когда Windows блокирует временную распаковку PyInstaller. Установщик ищет доступную для записи папку, отклоняет ошибочные аргументы и записывает сбои в `logs/setup.log`.
- Исправлена регистрация программы в параметрах Windows при первой установке. Если Windows запрещает регистрацию или создание ярлыка, установщик сообщает об этом и оставляет `uninstall.exe` в папке приложения.
- Деинсталлятор удаляет файлы GhostWire и его ярлыки. Настройки, журналы и посторонние файлы сохраняются. Ошибки удаления отображаются.
- Установщик убирает старую задачу запуска с повышенными правами при переустановке в ту же папку. Если замена файлов прерывается из-за ошибки, установщик восстанавливает прежние файлы.
- Модуль обновления проверяет размер, SHA-256 и подпись Authenticode. Сертификат подписи должен совпасть с сертификатом установленной версии. При ошибке проверки прежний EXE сохраняется. Для неподписанных сборок и смены сертификата используется доверенный установщик.
- Сетевая сессия завершается при исчезновении процесса или его сокетов. Таймер остановки работает независимо от окна. Если остановка не удалась, программа сохраняет текущий статус сессии и сообщает об ошибке.
- Добавлена зависимость `psutil` для поиска процессов. При ошибке кодировки файла настроек восстанавливаются значения по умолчанию. Неконечные числа в настройках также заменяются значениями по умолчанию.

## 1.5.3

- Stop the traffic filter as soon as its packet queue is idle, while forwarding packets already queued for reinjection. The stop path now has a short bounded drain instead of an unconditional wait.
- Build and publish the no-temp portable ZIP so users whose Windows temp directory blocks one-file extraction have a working fallback.

### Русский

- При остановке фильтр теперь ждёт только опустошения очереди и пропускает уже перехваченные пакеты; прежнее фиксированное ожидание заменено коротким ограниченным дренажем.
- Сборка релиза теперь создаёт ZIP-портативную версию без распаковки во временную папку.

## 1.5.2

- Recover from temporary WinDivert receive failures by closing and reopening the affected handle, with up to three bounded retries. A single transient receive error no longer disables the active network session.

### Русский

- Добавлено восстановление после временной ошибки чтения WinDivert: сбойный дескриптор закрывается и открывается заново, до трёх попыток. Одиночная ошибка чтения больше не отключает активную сетевую сессию.

## 1.5.1

- Fixed a shutdown race: the endpoint monitor could replace the WinDivert handle during the drain window. Stop could then close the old handle while the replacement kept intercepting traffic. Shutdown now closes the current handle after draining.
- Added `GhostWireNoTemp.spec`, an onedir build for systems where the one-file executable cannot create its temporary extraction directory.

### Русский

- Исправлена гонка при остановке: монитор сокетов мог заменить WinDivert-дескриптор во время дренажа. Программа закрывала старый дескриптор, а новый мог продолжить перехватывать трафик. Теперь после дренажа закрывается актуальный дескриптор.
- Добавлена сборка `GhostWireNoTemp.spec` без распаковки во временную папку — запасной вариант, если однофайловая версия не может создать временный каталог.
