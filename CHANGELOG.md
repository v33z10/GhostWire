# Changelog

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
