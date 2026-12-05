# Загрузка Linux без ПК: m1n1 по цепочке с внутреннего диска

**Проверено, работает (2026-10-23):** Linux загружается без ПК, клавиатура работает.
Схема как в Asahi Linux:

- **stage 1** — маленький m1n1 с поддержкой чтения диска (`build/m1n1-stage1.bin`, 5,1 МБ),
  ставится через recoveryOS **один раз**;
- **stage 2** — m1n1 + Linux (`build/m1n1-j714c.bin`), файл `m1n1/boot.bin` на отдельном
  разделе FAT32 `J714CESP` на внутреннем SSD. Размер не ограничен.
  **Обновить ядро = заменить этот файл** из macOS, без recoveryOS.

**Требование iBoot (t6050):** размер raw-образа должен быть кратен 16 КБ (0x4000). Иначе
iBoot его не запускает: яблоко мигает, затем recovery. Голая сборка m1n1 всегда выровнена,
а после дописывания настройки или Linux — нет. Поэтому `make_stage1.sh` и `make_standalone.sh`
добивают файл нулями до границы 16 КБ (m1n1 нули пропускает: `No more payloads`).
(Сначала я ошибочно считал, что дело в размере больше 0x4D0000; `MAX_CPUS` = 24 осталось от этой версии,
оно безвредно.)

Раздел отрезается от контейнера TEST MACOS (70 → 69 ГБ), основная macOS не затрагивается.
Перед этим рекомендуется резервная копия Time Machine.

## 1. Создать раздел FAT32 (в основной macOS, Терминал)

Проверить, что TEST MACOS — это `disk0s3`:

```bash
diskutil list disk0
```

В строке `3:` должно быть `Apple_APFS Container disk4  70.0 GB  disk0s3`. Затем (спросит пароль):

```bash
sudo diskutil apfs resizeContainer disk0s3 69g ms-dos J714CESP 0
```

Появится раздел ~1 ГБ, смонтированный как `/Volumes/J714CESP`.

## 2. Положить на раздел stage 2

```bash
mkdir -p /Volumes/J714CESP/m1n1 && cp "$HOME/linux-m5max-t6050/kernel/build/m1n1-j714c.bin" /Volumes/J714CESP/m1n1/boot.bin
```

## 3. Собрать stage 1 с ID раздела и скопировать в TEST MACOS

```bash
"$HOME/linux-m5max-t6050/kernel/make_stage1.sh"
```

В конце должна быть строка `chainload=<uuid>;m1n1/boot.bin`. Затем:

```bash
cp "$HOME/linux-m5max-t6050/kernel/build/m1n1-stage1-cfg.bin" "/Volumes/TEST MACOS - Data/Users/Shared/"
```

## 4. Установить stage 1 (recoveryOS)

Выключить, держать кнопку питания → «Параметры» → «Утилиты» → «Терминал».
Имя и пароль — администратора TEST MACOS. В конце не должно быть `Error`.

```bash
kmutil configure-boot -c "/Volumes/TEST MACOS - Data/Users/Shared/m1n1-stage1-cfg.bin" --raw --entry-point 2048 --lowest-virtual-address 0 -v "/Volumes/TEST MACOS"
```

## 5. Загрузка

Выбрать TEST MACOS. Ожидается: m1n1 → `Waiting 5 s ... none` → `chainload: ...` (чтение диска)
→ второй m1n1 → ещё 5 секунд → Linux с клавиатурой.

Если чтение диска на M5 не заработает, m1n1 напишет ошибку на экране (`nvme: ...`, `sart: ...`,
`chainload: ...`) и останется в режиме ожидания ПК — сфотографировать экран.

## Обновление ядра потом

```bash
cp "$HOME/linux-m5max-t6050/kernel/build/m1n1-j714c.bin" /Volumes/J714CESP/m1n1/boot.bin
```

## Откат

- stage 1 → прежний m1n1: та же команда `kmutil` с `m1n1.bin` или `m1n1-plain.bin`.
- Убрать раздел и вернуть место TEST MACOS: `diskutil eraseVolume free none <диск J714CESP>`,
  затем `sudo diskutil apfs resizeContainer disk0s3 0`.
