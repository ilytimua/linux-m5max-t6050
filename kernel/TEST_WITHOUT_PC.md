# Проверка загрузчика без ПК

Вопрос: почему `m1n1-j714c.bin` (24 МБ) не стартует — iBoot не принимает такой размер,
или падает новый код m1n1. Прежний m1n1 (5 МБ) работал.

| Файл | Размер | Что внутри |
|---|---|---|
| `build/m1n1-plain.bin` | 5,0 МБ | новый m1n1, без Linux |
| `build/m1n1-j714c-xz.bin` | 18,6 МБ | новый m1n1 + Linux, сжатие xz |
| `build/m1n1-j714c-lean.bin` | 11,1 МБ | новый m1n1 + компактное ядро (только Apple), xz |
| `build/m1n1-j714c.bin` | 24,1 МБ | новый m1n1 + Linux, gzip (не грузится) |

Результат 2026-10-23: `m1n1-plain.bin` загружается → новый код m1n1 исправен, мешает размер.
Следующий шаг — `m1n1-j714c-lean.bin` (компактное ядро: без чужих платформ, сети, PCI, USB, SCSI;
конфиг `kernel/j714c-lean.config`).

## Компактный образ (сначала скопировать в основной macOS)

```bash
cp "$HOME/linux-m5max-t6050/kernel/build/m1n1-j714c-lean.bin" "/Volumes/TEST MACOS - Data/Users/Shared/"
```

recoveryOS (выключить, держать кнопку питания, «Параметры» → «Утилиты» → «Терминал»):

```bash
kmutil configure-boot -c "/Volumes/TEST MACOS - Data/Users/Shared/m1n1-j714c-lean.bin" --raw --entry-point 2048 --lowest-virtual-address 0 -v "/Volumes/TEST MACOS"
```

Ожидается: m1n1, `Waiting 5 s ... none`, затем Linux с клавиатурой.

## 0. В обычной macOS скопировать файлы

```bash
cp "$HOME/linux-m5max-t6050/kernel/build/m1n1-plain.bin" "$HOME/linux-m5max-t6050/kernel/build/m1n1-j714c-xz.bin" "/Volumes/TEST MACOS - Data/Users/Shared/"
```

## 1. Новый m1n1 без Linux

recoveryOS → «Утилиты» → «Терминал»:

```bash
kmutil configure-boot -c "/Volumes/TEST MACOS - Data/Users/Shared/m1n1-plain.bin" --raw --entry-point 2048 --lowest-virtual-address 0 -v "/Volumes/TEST MACOS"
```

Загрузить TEST MACOS. Ожидается: логотип m1n1, строки текста,
`Waiting 5 s for a proxy connection (t605x)... none`, `No valid payload found`, `Running proxy...`.

- Так и есть → новый код m1n1 исправен, дело в размере образа. Переходить к шагу 2.
- Снова мигает яблоко → дело в новом коде m1n1. Вернуть прежний m1n1 (шаг 3) и написать мне.

## 2. Образ с Linux поменьше (xz)

```bash
kmutil configure-boot -c "/Volumes/TEST MACOS - Data/Users/Shared/m1n1-j714c-xz.bin" --raw --entry-point 2048 --lowest-virtual-address 0 -v "/Volumes/TEST MACOS"
```

Загрузить TEST MACOS. Ожидается: m1n1, 5 секунд ожидания, затем Linux с клавиатурой.
Распаковка xz медленнее gzip, Linux появится на несколько секунд позже.

- Linux загрузился → граница размера где-то между 18,6 и 24 МБ.
- Мигает яблоко → граница ниже 18,6 МБ. Нужно ядро меньшего размера (сделаю).

## 3. Вернуть прежний m1n1 (рабочее состояние)

```bash
kmutil configure-boot -c "/Volumes/TEST MACOS - Data/Users/Shared/m1n1.bin" --raw --entry-point 2048 --lowest-virtual-address 0 -v "/Volumes/TEST MACOS"
```

Если «TEST MACOS - Data» не смонтирован: `diskutil mount disk4s1`.
