# Проверка SMP с загрузчиком основной macOS (27.3)

Зачем: в macOS 27.3 Apple исправила в mBoot «только одно ядро при загрузке стороннего raw-образа на
M5 Pro/Max/Ultra». TEST MACOS (26.7.1) обновить нельзя — нет места. Поэтому на время проверки stage 1 m1n1
ставится на основной том «Macintosh HD» (его второй этап загрузчика — mBoot-20457.60.65, из 27.3).

Пока m1n1 стоит на основном томе, выбор «Macintosh HD» загружает Linux, а не macOS. Данные macOS
не трогаются: Linux пишет только в свой раздел (J714CLNX). Вернуть macOS — раздел «Откат».

Тома (Volume Group UUID): Macintosh HD `<MAIN-VOLUME-GROUP-UUID>`,
TEST MACOS `<TEST-VOLUME-GROUP-UUID>`. FileVault на основном томе включён.

## 0. В обычной macOS, до всего

Сохранить текущую политику загрузки основного тома (понадобится для отката):

```bash
sudo bputil -d -v <MAIN-VOLUME-GROUP-UUID> > ~/Desktop/bputil-main-before.txt
```

Образ stage 1 уже лежит на ESP: `/Volumes/J714CESP/m1n1/stage1-cfg.bin`
(sha256 `4e7aede9…6f8f`, загружает `m1n1/boot.bin` с той же ESP).

`m1n1/boot.bin` сейчас от 28.10 (из другой сессии). Ядро с `poke`/`fill`/`sysreg`, на котором проверены
`smp-try15`/`smp-try17`, — `boot-prev-1cpu.bin` (25.10). Чтобы проверять на нём:

```bash
cp /Volumes/J714CESP/m1n1/boot.bin /Volumes/J714CESP/m1n1/boot-1028.bin
```
```bash
cp /Volumes/J714CESP/m1n1/boot-prev-1cpu.bin /Volumes/J714CESP/m1n1/boot.bin
```

## 1. Установка (recoveryOS основного тома)

Выключить Mac, держать кнопку питания → «Параметры» → войти → «Утилиты» → «Терминал».

```bash
diskutil mount J714CESP
```

Разрешить свой образ для основного тома. Без `-s`: при включённом FileVault SSV отключить нельзя.

```bash
bputil -v <MAIN-VOLUME-GROUP-UUID> -n -k -c -a
```

Отключить SIP для этого тома (он сейчас выключен, а `-n` пересоздаёт политику):

```bash
csrutil disable
```

Если спросит том — выбрать «Macintosh HD».

Поставить stage 1:

```bash
kmutil configure-boot -c /Volumes/J714CESP/m1n1/stage1-cfg.bin --raw --entry-point 2048 --lowest-virtual-address 0 -v "/Volumes/Macintosh HD"
```

Если `/Volumes/Macintosh HD` не смонтирован: «Дисковая утилита» → выбрать «Macintosh HD» → «Подключить»
(спросит пароль FileVault), затем повторить команду.

## 2. Проверка в Linux

Перезагрузиться, выбрать «Macintosh HD» в меню загрузки. Загрузится Linux. Затем:

```bash
j smp-try15
```

- Бит `0x20000` пропал из маски — ядра исполняют код, исправление Apple работает.
- Маска прежняя — исправление не в этом этапе загрузчика (или нужен ещё и новый TEST MACOS).

## 3. Откат (recoveryOS основного тома)

Вернуть основной том к штатной загрузке macOS. Надёжный способ — полная безопасность
(может понадобиться подключение к Wi-Fi в recovery):

```bash
bputil -v <MAIN-VOLUME-GROUP-UUID> -f
```

То же самое через интерфейс: «Утилиты» → «Утилита безопасности загрузки» → «Macintosh HD» →
«Полная безопасность».

После этого основная macOS грузится как обычно. Если нужно вернуть прежние послабления (SIP выключен,
свои boot-args) — сравнить с `~/Desktop/bputil-main-before.txt` и в recovery повторить, например:

```bash
csrutil disable
```

TEST MACOS при этом не меняется: m1n1 на нём остаётся, как был.

## Если что-то пошло не так

- Mac не грузит ни macOS, ни Linux: выключить, держать кнопку питания до «Загрузка параметров…» —
  recoveryOS (1TR) запускается всегда, из него выполнить откат.
- 1TR не запускается: восстановление через DFU с другого Mac (Apple Configurator), данные при «Revive»
  сохраняются.
