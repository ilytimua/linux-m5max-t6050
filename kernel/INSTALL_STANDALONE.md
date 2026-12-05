# Самостоятельная загрузка Linux на J714c (без ПК)

Образ `build/m1n1-j714c.bin` = m1n1 с правками t6050 + дерево устройств + ядро + initramfs.
Собирается `./make_standalone.sh`. Ставится вместо текущего m1n1 на раздел TEST MACOS.

## Установка

1. В обычной macOS скопировать образ туда, где его увидит recoveryOS:

```bash
cp "$HOME/linux-m5max-t6050/kernel/build/m1n1-j714c.bin" "/Volumes/TEST MACOS - Data/Users/Shared/m1n1-j714c.bin"
```

2. Выключить Mac, держать кнопку питания → «Параметры» → «Утилиты» → «Терминал».
   Permissive Security у TEST MACOS уже включён, `csrutil`/`bputil` повторять не нужно.

```bash
kmutil configure-boot -c "/Volumes/TEST MACOS - Data/Users/Shared/m1n1-j714c.bin" --raw --entry-point 2048 --lowest-virtual-address 0 -v "/Volumes/TEST MACOS"
```

Если «TEST MACOS - Data» не смонтирован: `diskutil mount disk4s1`.

## Как это работает

- Выбрать TEST MACOS в меню загрузки (держать кнопку питания).
- m1n1 5 секунд ждёт подключения ПК (на экране: `Waiting 5 s for a proxy connection`).
  Нет ПК — загружает Linux сам. Через ~15 секунд: отчёт и `root@j714c:~#`.
- Система живёт в памяти, после перезагрузки всё сбрасывается (диск ещё не поддержан).
- `reboot` перезагружает. `poweroff` останавливает систему, дальше — держать кнопку питания.

## Режим разработки (с ПК)

Запустить скрипт на ПК **до** включения Mac — он ждёт `/dev/m1n1` до 2 минут, а m1n1 предлагает
подключение только первые 5 секунд:

```bash
~/Desktop/"Macos fix"/kernel/pc_boot_linux.sh
```

## Откат

- На m1n1 без Linux (только режим ПК): та же команда `kmutil` с `m1n1-t6050/build/m1n1.bin`.
- Полностью вернуть macOS на TEST MACOS: в recoveryOS `bputil -f` для TEST MACOS
  (или «Утилита безопасности загрузки» → «Полная безопасность»).
