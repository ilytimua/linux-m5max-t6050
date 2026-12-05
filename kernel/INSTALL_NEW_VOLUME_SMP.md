# m1n1 на томе «macos 27 beta 3 for linux» (macOS 27.3) — проверка SMP

macOS 27.3 исправляет в mBoot «одно ядро при загрузке стороннего raw-образа на M5 Pro/Max/Ultra».
Этот том — отдельная установка 27.3 со своим вторым этапом загрузчика. Основная macOS не меняется.

- Том: `/Volumes/macos 27 beta 3 for linux`, Volume Group `<VOLUME-GROUP-UUID>`,
  контейнер disk5, FileVault выключен.
- Образ stage 1 на ESP: `/Volumes/J714CESP/m1n1/stage1-cfg.bin` (загружает `m1n1/boot.bin` с ESP
  `78531869-…0717`). Раздел Linux (`D6569990-…B82F`, смещение 1969742675968) не изменился.

## 0. Подготовка

1. Один раз загрузить новую macOS и пройти первичную настройку (создать пользователя-администратора):
   recovery спросит его логин и пароль при смене политики загрузки этого тома.
2. Сделать этот том загрузочным: «Системные настройки» → «Основные» → «Загрузочный диск» →
   «macos 27 beta 3 for linux». Тогда recovery (1TR) откроется именно для него.

## 1. Установка (recovery этого тома)

Выключить Mac, держать кнопку питания → «Параметры» → войти пользователем новой системы →
«Утилиты» → «Терминал».

```bash
diskutil mount J714CESP
```
```bash
bputil -v <VOLUME-GROUP-UUID> -n -k -c -a
```
```bash
csrutil disable
```
(если спросит том — выбрать «macos 27 beta 3 for linux»)
```bash
kmutil configure-boot -c /Volumes/J714CESP/m1n1/stage1-cfg.bin --raw --entry-point 2048 --lowest-virtual-address 0 -v "/Volumes/macos 27 beta 3 for linux"
```

## 2. Проверка в Linux

Перезагрузиться и выбрать «macos 27 beta 3 for linux» в меню загрузки (держать кнопку питания) —
загрузится Linux. Затем:

```bash
j smp-try15
```

- Бит `0x20000` пропал из маски — ядра исполняют код, исправление Apple работает.
- Маска прежняя — исправление в этом пути не помогло; тогда пришлю фото, разберём.

`boot.bin` на ESP сейчас от 28.10 (из другой сессии). Проверенная сборка с MMIO-меткой —
`boot-prev-1cpu.bin`; подставить её (из macOS):

```bash
cp /Volumes/J714CESP/m1n1/boot.bin /Volumes/J714CESP/m1n1/boot-1028.bin
```
```bash
cp /Volumes/J714CESP/m1n1/boot-prev-1cpu.bin /Volumes/J714CESP/m1n1/boot.bin
```

## 3. Откат

Основная macOS не затронута. Чтобы этот том снова грузил macOS 27.3 (из его recovery):

```bash
bputil -v <VOLUME-GROUP-UUID> -f
```

Или просто удалить контейнер disk5 в Дисковой утилите, когда он больше не нужен.
