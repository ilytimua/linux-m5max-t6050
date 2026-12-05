# Проверка NVMe (только чтение)

Ядро с драйвером внутреннего SSD, в котором **запись запрещена в самом драйвере**:

- I/O-очередь: проходит только `Read`. `Write`, `Flush`, `TRIM`, `Write Zeroes` и т. д. отклоняются
  до отправки на диск, в журнале появляется `read-only: blocked ...`.
- Админ-очередь: только безопасные команды (Identify, Get Log Page, Get Features, создание и удаление
  очередей и т. п.). Format, Sanitize, прошивка, namespace, security и команды производителя запрещены.
- Все диски и разделы помечены только для чтения (`ro=1`).
- Снять защиту можно только пересборкой ядра (`APPLE_NVME_READ_ONLY` в `patches/nvme_apple_readonly.py`).

Ничего не монтируется: в ядре нет APFS, система по-прежнему работает в initramfs.

## 1. Собрать boot.bin и положить на J714CESP (в macOS)

Ядро, DTB и initramfs уже лежат в `kernel/build`. Склеить их с m1n1 и скопировать на раздел:

```bash
cd "$HOME/linux-m5max-t6050/kernel" && cp /Volumes/J714CESP/m1n1/boot.bin build/boot-before-nvme.bin && ./make_standalone.sh && cp build/m1n1-j714c.bin /Volumes/J714CESP/m1n1/boot.bin
```

Прежний рабочий образ сохраняется в `build/boot-before-nvme.bin`.

## 2. Загрузиться в Linux

Выбрать TEST MACOS, как обычно. После загрузки:

```
nvme-check
```

Сфотографировать экран. Если вывод не помещается: `nvme-check | more`.

**Успех** выглядит так: есть `nvme0n1` с разделами `nvme0n1p1…`, у всех `ro=1`,
в конце `EFI PART`.

## Если что-то пошло не так

- **Паника или зависание на загрузке.** Сфотографировать экран. Потом выключить, удерживая кнопку питания,
  и загрузиться в macOS: при каждом включении iBoot заново запускает контроллер диска.
- **Linux загрузился, но диска нет.** Сфотографировать вывод `nvme-check`.

Вернуть прежний образ (в macOS):

```bash
cp "$HOME/linux-m5max-t6050/kernel/build/boot-before-nvme.bin" /Volumes/J714CESP/m1n1/boot.bin
```
