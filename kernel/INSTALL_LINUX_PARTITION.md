# Раздел для Linux (J714CLNX, 25 ГБ) и запись только в него

Раздел отрезается от контейнера TEST MACOS (69 → 44 ГБ, в нём занято 34 ГБ).
Основная macOS не затрагивается.

Защита:
- драйвер NVMe пропускает запись **только в блоки J714CLNX** (namespace 1). Границы вшиваются в ядро при
  сборке из `linux-window.conf`. Запись за пределы, TRIM, Write Zeroes, Format и т. п. отклоняются, в журнале
  `read-only: blocked ...`;
- initramfs монтирует систему, только если раздел начинается ровно там, где окно записи;
- в Fedora правило udev помечает все остальные разделы диска только для чтения.

## 1. Создать раздел (основная macOS, Терминал)

Проверить, что `disk0s3` — это TEST MACOS (`Apple_APFS Container disk3  69.0 GB  disk0s3`):

```bash
diskutil list disk0
```

Сжать контейнер и создать раздел (спросит пароль):

```bash
sudo diskutil apfs resizeContainer disk0s3 44g ms-dos J714CLNX 0
```

Появится раздел ~25 ГБ `J714CLNX`. Сообщить мне — я рассчитаю границы и соберу ядро.

## 2. Записать систему на раздел (после сборки ядра)

Скрипт сверяет раздел с `linux-window.conf` и спрашивает подтверждение (`yes`):

```bash
"$HOME/linux-m5max-t6050/kernel/install_rootfs.sh"
```

## 3. Новый boot.bin

```bash
cd "$HOME/linux-m5max-t6050/kernel" && ./make_standalone.sh && cp build/m1n1-j714c.bin /Volumes/J714CESP/m1n1/boot.bin
```

## 4. Загрузка

После `j714c: Linux system on /dev/nvme0n1pN. Press any key within 5 s for the rescue shell.`:
- ничего не нажимать — загрузится Fedora (вход root без пароля на экране);
- нажать клавишу — прежняя оболочка busybox в памяти (`nvme-check` и т. п.).

При первой загрузке файловая система растягивается на весь раздел (`j714c-grow-root.service`).
Проверка: `df -h /`, `nvme-check`.

## Откат

- Вернуть место TEST MACOS: стереть раздел (`diskutil eraseVolume free none <диск J714CLNX>`),
  затем `sudo diskutil apfs resizeContainer disk0s3 0`.
- Прежний boot.bin: `build/boot-before-nvme.bin`.
