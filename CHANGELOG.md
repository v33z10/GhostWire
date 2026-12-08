# Changelog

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
