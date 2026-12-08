# Этап 0 — сведения об устройстве (MacBook Pro M5 Max)

Собрано 2026-10-22 на macOS 27.2 (26B118), прошивка mBoot-20457.41.3.

> ⚠️ `adt/adt.plist`, `adt/adt.txt`, `adt/ioservice.txt`, `info/key_nodes.txt` содержат
> уникальные идентификаторы машины (ECID, серийные номера, nonce). Никому не отправлять.

## Машина

| | |
|---|---|
| Модель | Mac17,7, плата J714c (`J714cAP`), MGDQ4LL/A |
| SoC | M5 Max, **t6050** |
| CPU | 18 ядер: 12 × `apple,sawtooth` (cluster M) + 6 × `apple,everest` (Super) |
| RAM | 36 ГБ LPDDR5 (Samsung), ECC, страница 16 КБ |
| GPU | `gpu,t6050`, драйвер `AGXG17X` (новое поколение G17) |
| Ядро | xnu-13432.41.4, RELEASE_ARM64_T6050 |

## Содержимое

- `kc/kernelcache.macho` — распакованный kernelcache (124 МБ)
- `kc/kexts/` — 369 отдельных kext
- `adt/adt.plist`, `adt/adt.txt` — дерево устройств (663 узла)
- `adt/adt_summary.tsv` — таблица: путь, compatible, MMIO-адреса, прерывания
- `info/system.txt`, `info/key_nodes.txt`, `info/boot_firmware.txt`, `info/kexts_in_kernelcache.txt`
- `tools/adt_summary.py`, `tools/adt_node.py` — разбор дерева

## Ключевые устройства для запуска Linux

| Устройство | Узел / compatible | Адрес | Что есть в Asahi | Оценка |
|---|---|---|---|---|
| UART | `uart0`, `uart-1,samsung` | 0x505200000 | `samsung_tty` (тот же тип) | 🟢 почти готово |
| Контроллер прерываний | `aic`, **`aic,3`** (rev 0x0b) | 0x280400000 | только aic,1 / aic,2 | 🟡 новая версия, kext `AppleInterruptControllerV3` |
| Таймер/IPI | `no-aic-ipi-required` у CPU | — | fast IPI есть | 🟢 |
| Питание | `pmgr`, `pmgr1,t6050` | 0x280600000 | `apple-pmgr-pwrstate` | 🟡 новые таблицы доменов |
| NVMe | `ans`, `iop,ascwrap-v6`, ANS2, `sart-ans` | 0x419600000 | `apple-nvme` + RTKit + SART | 🟡 |
| IOMMU | `dart,t8110` | разные | `apple-dart` (t8110 поддерживается) | 🟢 |
| Клавиатура/трекпад | `dockchannel-mtp` + `mtp` (RTKit) | 0x294b00000 | dockchannel-hid (M2) | 🟡 |
| USB | `usb-drd*` `t6050,t8142`, `atc-phy*` `t6050,t6040` | 0x2a2280000… | DWC3 + atcphy | 🟡 новый PHY |
| PCIe (Wi‑Fi) | `apcie0` `apcie,t6050` | 0x1eb0000000 | `pcie-apple` | 🟡 |
| SMC (батарея, датчики) | `smc`, `iop,ascwrap-v6` | 0x28c600000 | `macsmc` | 🟡 |
| SPMI / PMU | `nub-spmi*`, `aapl,spmi` | 0x28a…  | `spmi-apple` | 🟡 |
| Дисплей | `dcp`, `disp0,t605x` | 0x48ae00000 | DCP (протокол меняется с каждой прошивкой) | 🟠 сначала simplefb от iBoot |
| GPU | `sgx`, `gpu,t6050`, `gfx-asc` | 0x2300000000 | нет для G17 | 🔴 вне плана |
| Звук | `admac-*`, `audio-*-proxy` = `isolated-stream-proxy` | — | — | 🔴 похоже, ушёл в Exclaves |
| Камера | `isp0` + `isp-exclave-proxy` | — | — | 🔴 похоже, ушла в Exclaves |

## Главный риск: SPTM / TXM / Exclaves

iBoot загружает для macOS: `Ap,SecurePageTableMonitor`, `Ap,TrustedExecutionMonitor`,
`Ap,ExclaveOS`, `Ap,cL4` (см. `info/boot_firmware.txt`). Неясно:

1. Даст ли iBoot на t6050 запустить свой код (m1n1) в режиме Permissive Security, и в каком
   уровне привилегий (EL2 или под SPTM).
2. Будут ли доступны устройства, которые в macOS обслуживает Exclave (звук, камера, часть SEP).

Пункт 1 проверяется только установкой m1n1 на раздел второй macOS (`TEST MACOS`, disk4).

## Состояние безопасности сейчас

- SIP: выключен
- `effective-security-mode-ap = 1`, `secure-boot = 1`: судя по флагам, основная ОС не в Permissive (точно покажет `bputil -d`)
- Activation Lock включён (это не мешает, но для смены политики загрузки нужен пароль администратора)

## Этап 1 — m1n1 на железе (2026-10-22)

Результаты: `results/20261022-180704-probe/` (`log.txt`, `adt-t6050.bin`, разбор `adt-t6050.txt`, `nodes-iboot.tsv`).

- m1n1 загружается из TEST MACOS (macOS 26.7.1, iBoot OS `mBoot-18000.161.10.701.1`), **работает в EL2**: SPTM над ним нет, гипервизор m1n1 доступен.
- Связь с ПК: порт USB‑C рядом с MagSafe (первый из двух на этой стороне), USB `1209:316d`, на ПК `/dev/m1n1`.
- Процессор: MIDR `0x611f0681`, part **0x68** rev 0x11 → в таблице m1n1 это `M5 Max Sotra C (M core)`. Chip-ID при этом 0x6050.
- Консоль m1n1 внутри Mac — **dockchannel UART** @ 0x288e28000 (не samsung uart0).
- Память: 36 ГБ (`mem_size_act` 0x900000000), RAM base 0x10000000000.
- Фреймбуфер от iBoot: 3024×1964, 30 bpp, stride 0x2f40, base 0x108d310c000 → годится для simplefb.
- Не поддержано в m1n1: `MCC: Unsupported version:mcc,t6050`, `cpufreq: Chip 0x6050 is unsupported`. На старт не влияет.
- Дерево iBoot (26.7) и дерево из macOS 27.2 содержат один и тот же набор устройств; различия — узлы, которые создаёт сама macOS.

### Устройства, отданные Exclaves (`exclave-assigned`)

`isp0` (камера), `ane0` (Neural Engine), микрофонные пути (`audio-hp-mic-proxy`, `lp-mic-io-buffer-device`,
`admac-hp-mic-ec-proxy`), `audio-sllb-proxy`, voice trigger, `eic`, `esm`, `exbrightpil`.
В macOS ими владеет ExclaveOS. Под m1n1/Linux ExclaveOS не запускается, поэтому железо, вероятно,
доступно напрямую, но драйверы придётся писать без опоры на kext macOS (они там тонкие прокси).

## Этап 2 — первый запуск Linux

- Попытка 1 (2026-10-22 18:33, под гипервизором `run_guest.py`): гость не стартовал.
  Хозяйский m1n1 упал с `ESR 0x2000000` сразу после `usb_dwc3_shutdown` (rel 0x44414),
  на ПК — обрыв USB. В `hv.log`: `CPUSTART unknown for this SoC!`. Вывод: гипервизор m1n1 на t6050
  не готов, отложено.
- Попытка 2: прямая загрузка `t6050_linux.py` (без SMP и cpufreq), консоль на фреймбуфер
  (`fbcon=font:TER16x32`), uart0 в дереве выключен.
- Попытка 2 (18:56 и 18:58): Linux не стартовал. m1n1 в `kboot_boot` → `dapf_init_all()` получил SError
  на записи в DAPF `dart-aop` (reg[1] = 0x2890fc000, `L2C_ERR_ADR ...2890fc180`). AOP на t6050 частично
  принадлежит Exclaves. Обход: `t6050_linux.py` переименовывает на месте узлы `dart-aop` и `dart-isp0`
  в живом ADT m1n1 (та же длина имени), чтобы DAPF их пропустил.
- Попытка 3 (19:16): DAPF-обход сработал, m1n1 передал управление ядру (`Preparing to boot kernel at
  0x10010400000`). На экране — только логотип m1n1: ядро остановилось до fbcon. Добавлена ранняя консоль:
  патч ядра `kernel/patches/applefb_earlycon.py` (параметр `applefb=`) + `earlycon=efifb`,
  `t6050_linux.py` подставляет параметры фреймбуфера из boot_args m1n1.
- Попытка 4 (с исправленным applefb): **ядро Linux 7.1.13 стартовало на M5 Max**, ранняя консоль на экране
  работает. Паника в `aic_init_cpu+0x9c`: `Undefined instruction` на записи в
  `SYS_IMP_APL_VM_TMR_FIQ_ENA_EL2` (S3_5_C15_C1_3) — на M4+ Apple-регистры заблокированы на запись
  (в m1n1 это `apple_sysregs_unlocked = false`). Запись делается только в VHE (EL2).
  Обход: `kvm_arm.mode=nvhe` — ядро работает в EL1, ветка не выполняется.
- Попытка 5 (`kvm_arm.mode=nvhe`): не сработало — `SYS_ID_AA64MMFR1_EL1[11:8]: impossible override`,
  ядра Apple не умеют nVHE (E2H всегда 1), ядро остаётся в EL2. Паника та же.
  Исправление: патч `kernel/patches/aic_sysregs_locked.py` — свойство `apple,sysregs-locked` в узле AIC
  отключает запись в VM_TMR_FIQ_ENA_EL2, PMCR0, UPMCR0 в `aic_init_cpu`; KVM выключен в конфиге.
- **Попытка 6 (2026-10-22 ~19:55): успех — `j714c: Linux userspace is alive`.**
  Ядро 7.1.13-gded796cc7ee4 (патчи applefb + aic_sysregs_locked, KVM выкл.), initramfs busybox.
  1 CPU (part 0x068), MemTotal 36439280 kB, таймер arch_timer через AIC-FIQ работает (87 тиков за ~3 с),
  simpledrm: /dev/fb0, /dev/dri/card0, консоль 189x59. Ошибок ядра нет.
  Устройства: только framebuffer, smbios, soc, timer (+ буферы m1n1 `flash`).

## Дальше (этап 3)

1. SMP: остальные 17 ядер (spin-table, MPIDR из m1n1, `CPU start offset T6031`).
2. Клавиатура/трекпад: dockchannel-mtp + MTP (RTKit) — чтобы был ввод.
3. NVMe (ANS2 + SART) — чтобы ставить систему на диск.
4. USB (DWC3 + atc-phy t6050) — внешние устройства и сеть через адаптер.

## Этап 3 — SMP

- Проба `t6050_smp_probe.py` (20:15): все 18 ядер `Failed!`. RVBAR у всех заблокирован и равен
  базе m1n1 (0x10004ce8000, в старших битах — номер кластера). Для `m1n1.bin` это верный адрес:
  в «сырой» сборке вектор сброса лежит в начале образа (`mov x9,#0x30; b cpu_reset`), а не на +0x10000
  (колонка `match` в пробе ошибочна). m1n1 не жаловался на RVBAR. Совпадает с заметкой в коммите
  b2d3f5eb: «ядра включаются, но не выполняют наш код».
- Следующий опыт `t6050_smp_marker.py`: заглушка в хвосте первой записи вектора сброса пишет MPIDR
  каждого дошедшего ядра в буфер, затем идёт в обычный `cpu_reset`.
- Маркер (20:33): заглушка записана через RW-алиас RAM (`base | REGION_RW_EL0`), но **0 ядер** до неё
  дошли → ядра не исполняют ни одной инструкции; проблема в самом старте, не в коде после сброса.
  (Первая попытка 20:25 не записала заглушку: текст m1n1 RO, data abort 0x9600004f.)
- Разбор macOS (личное использование, совместимость): XNU `PE_cpu_start_internal` → `gPMGR->enableCPUCore(id, 0)`
  → ApplePMGR `enableCPUCores` → `configMiscCores` → `writeReg32(RegGroup 8)`.
  `AppleT6050PMGR::initRegGroups`: группа 8 = (RegMap 0, 0x88000) — тот же блок, что у m1n1.
  Но в `+0x4` Apple пишет бит кластера из таблицы топологии, а m1n1 — `1 << (4*cluster+core)`;
  индекс слова `+0x8+4*N` тоже из таблицы. Проверка: `t6050_smp_try.py`.
- Опыт `t6050_smp_try.py` (21:11): блок PMGR+0x88000 изначально `+0x0 = +0x4 = 0x0003fffe` —
  биты 1..17 = линейные номера ядер 1..17 (не `4*cluster+core`). Запись в `+0x4` работает как W1C и
  сбрасывает биты одновременно в `+0x0` и `+0x4` (0x3f → 0x3ffc0, 0xffffffff → 0). `+0x8..+0x3c` читаются
  как 0, запись `1<<1` в `+0x8` не сохраняется. Ни одна комбинация не запустила ядро (маркер пуст),
  штатная попытка m1n1 — тоже. Вывод: регистр старта найден верно, но на M5 для запуска нужен ещё
  какой-то шаг (вероятно, питание ядра/кластера через ACC/CPM), которого нет ни в m1n1, ни в наших пробах.
  SMP отложен.

## Этап 3 — клавиатура и трекпад (MTP)

- Узлы по образцу t6031 (M3 Max): `mtp` 0x294600000 + SRAM 0x294c00000, `mtp_mbox` 0x294608000 (irq 676–679),
  `mtp_dart` 0x294808000 (irq 659, адрес по аналогии с M3 — не проверен), `mtp_dockchannel` 0x294b14000,
  данные 0x294b28000.. (irq 660), `mtp_hid` с keyboard/multi-touch/stm/actuator/tp_accel.
- Прошивка MTP предзагружена iBoot (`pre-loaded = 1`): сегменты 0x294c00000+0x54000, 0x294c54000+0x6c000 (SRAM),
  журнал 0x10006470000+0x3000 (DRAM, адрес от iBoot). Резервируются в DT через метки 0xdead…N,
  `t6050_linux.py` подставляет живые адреса из ADT (проверено на сохранённом ADT).
- Без GPIO сброса AFE/STM (у нас нет SMC GPIO) и без прошивки трекпада: ждём в первую очередь клавиатуру.
- Драйверы: APPLE_MAILBOX, APPLE_RTKIT(_HELPER), APPLE_DART, APPLE_DOCKCHANNEL, HID_DOCKCHANNEL, HID_APPLE, INPUT_EVDEV.
- Попытка 1 (21:37): fastfetch работает. `apple-dart 294808000: Too many streams (506 > 256)` — адрес DART
  по аналогии с M3 (+0x8000) неверен. MTP ответил по mailbox (`RTKit: Initializing (protocol version 12)`),
  но `Failed to wake up coprocessor` (-ETIME), вероятно из-за неработающего DART. dockchannel-hid не дождался MTP.
  Журнал MTP в этот раз был по 0x1000506c000 — адрес меняется, подстановка нужна.
  Исправление: `mtp_dart` → 0x294800000 (ADT reg[0]).
- Попытка 2 (21:54): DART 0x294800000 работает (`16 streams, bypass support 1, AS 42`). MTP отвечает
  (`RTKit: Initializing (protocol version 12)`), но `Failed to wake up coprocessor`; в журнале есть
  трасса с `apple_dart_irq` (вероятно, ошибка доступа через DART). Для диагностики: ядро с DYNAMIC_DEBUG,
  `apple_rtkit.dyndbg=+p`, отчёт `init` на трёх экранах.
- Попытка 3 (22:06, отладка RTKit): endpoints 0x517 (0,1,2,4,8,0xa), системные запущены,
  `buffer request for 0x4000 bytes at 0x0`, затем `waiting for IOP power state ACK` → -ETIME.
  Через ~1 с `irq 41: nobody cared`, обработчик `apple_dart_irq` (ERROR_FLAG не взведён), IRQ отключён.
  Гипотеза: MTP ходит через другой stream (в ADT `sid = 0`, `remap = [0x2_00000001, 0x4_00000003]`).
  Диагностика: патч `kernel/patches/dart_t8110_debug.py` — состояние потоков от iBoot до сброса
  и сырые регистры ошибки.
- Попытка 4 (22:19, диагностика DART): iBoot DART MTP не включал (`ENABLE_STREAMS 0`, TCR=1 у всех,
  TTBR — мусор). IRQ 659 приходит сразу после `buffer request for 0x4000`, но ERROR/ADDR/STREAMS = 0.
  Изменения: `apple,dma-range` по ADT `vm-base 0x10000004000` / `vm-size 0xffff0000` (как у DCP на t600x);
  DART reg 0xc000 + DAPF; патч `dart_t8110_debug2.py` печатает ошибки соседних страниц и DAPF.
- Попытка 5 (22:32, dma-range): окно применилось, результат тот же. Соседние страницы DART (+0x4000 пусто,
  +0x8000 = 0x310a — не DART) и DAPF (настроенные фильтры) источник IRQ 659 не показали.
  Опыт 6: DART MTP отключён в DT (`status = "disabled"`), без `iommus` — как оставил iBoot
  (ENABLE_STREAMS 0, MTP при этом работает). Буферы по физическим адресам (маска rtkit-helper 44 бита).
  Вариант с DART сохранён в `kernel/t6050-j714c.dts.with-dart`.
- Опыт 6 (22:41, без DART): шквала IRQ нет, но MTP всё равно не подтверждает включение.
- **Причина найдена в ADT:** `mtp.iommu-parent = 179` → `/arm-io/dart-mtp/mapper-mtp`, `reg = 0` →
  MTP и mtp-transport ходят через **stream 0** (на t6031 — 1). У dart-mtp есть `error-reflector`,
  поэтому ошибки не видны в ERROR самого DART. Возврат к варианту с DART, `iommus = <&mtp_dart 0>`.
  Вариант без DART сохранён в `kernel/t6050-j714c.dts.no-dart`.
- **Попытка 7 (22:52): клавиатура работает** (DART stream 0). Набор команд в shell на tty0, fastfetch.
- Доработки после: busybox `init` как PID 1 (`kernel/rootfs/etc/inittab`, отчёт в `/etc/rc.report`),
  `/etc/passwd`, `/etc/group`, `/etc/profile`; watchdog `apple,t8103-wdt` @0x28836c000 irq 721 для `reboot`.
  `poweroff` без драйвера SMC только останавливает систему — дальше кнопка питания.

## Самостоятельная загрузка (2026-10-23)

- iBoot на t6050 запускает raw boot object только если его размер **кратен 16 КБ**. Голый m1n1 выровнен;
  образы с дописанной настройкой/Linux — нет (мигает яблоко, затем recovery). Скрипты добивают нулями.
  (Версии «предел 24/18/11 МБ» и «предел 0x4D0000» оказались неверными.)
- **Работает:** stage 1 m1n1 (CHAINLOADING=1) + `chainload=<uuid>;m1n1/boot.bin` → читает FAT32 `J714CESP`
  на внутреннем SSD → stage 2 (m1n1 + Linux) → Linux с клавиатурой, без ПК.
- Значит, **NVMe в m1n1 на t6050 работает** (ANS2 + RTKit + SARTv4) — хороший знак для NVMe в Linux.
- Обновление ядра: заменить `/Volumes/J714CESP/m1n1/boot.bin` из macOS.

## NVMe (2026-10-23): драйвер только для чтения

- **SART v4** (ADT `sart-version 4`, `sart,coastguard`). В macOS регистры пишет не ядро, а SPTM
  (`/System/Volumes/Preboot/<uuid>/restore/Firmware/sptm.t6050.release.im4p`, `ipsw img4 im4p extract`).
  Таблица версий в SPTM (записи по 0x2c байт, "SRT1".."SRT4"): v4 = v3 с 24 записями:
  CONFIG `0x00+4i`, PADDR `0x60+4i`, SIZE `0xc0+4i`, единицы 4 КБ, максимум 0x3fffffff.
  Патч `kernel/patches/sart_v4.py`.
- **ANS**: регистр IOQA `0x1210` такой же, как в Linux ANS2. Режим CoastGuard (очереди через SPTM)
  включается только по запросу ОС; Linux его не включает, остаётся обычный путь ANS2 (как у m1n1).
- **Питание**: таблица ADT pmgr `devices` (записи по 48 байт: родитель u16 @0x4, смещение u16 @0x10,
  индекс reg @0x13, id u16 @0x1a, имя @0x20). ANS (id 0x8e) = pmgr reg[1] + 0x140, родитель FAB6_SOC
  (0x8d, +0x138), его родитель FAB0_PIOGW (reg[0] + 0x1d8).
- DT: ANS asc `0x419600000`, mailbox `+0x8000` (прерывания 1347–1350), NVMe `0x41dcc0000`
  (прерывание 2338), SART `0x41dc50000`.
- Защита: `kernel/patches/nvme_apple_readonly.py` — белый список команд в `apple_nvme_queue_rq`
  и `NVME_QUIRK_FORCE_RO`. Проверка: `kernel/TEST_NVME.md`, команда `nvme-check`.
- Первая проба (20:20): прошивка ANS ответила (`RTKit: Initializing (protocol version 12)`), затем
  зависание всей системы. Причина (по macOS `IOCoastGuardSARTMapper::iovmMapMemory`): у SART есть
  затвор питания — `sart-power-managed`, `sart-power-reg-offset` 0x13e8 в sart-ans reg[2]
  (0x41dcc0000). Включить: записать 0 и ждать чтения 0; выключить: записать 1.
  Патч `kernel/patches/sart_power.py`, в загрузочных параметрах `loglevel=8` для отладки.
- Вторая проба (20:33): SART включается, записи загрузчика 0–5 и 7, Linux пишет буферы RTKit в 6 и 8 —
  SART работает. Зависание после этого, до `ANS booted successfully` (нет даже `Run /init`: ядро ждёт
  асинхронный зонд NVMe). Все ожидания RTKit ограничены 1 с, ошибок нет — похоже на остановку процессора.
  Следующая сборка: `kernel/patches/nvme_apple_trace.py` (шаги сброса с паузой 100 мс),
  `apple_rtkit.dyndbg=+p`, `nvme_core.admin_timeout=5`.
- Третья проба (20:40, трассировка): ANS полностью загружается — `boot_status 0xde71ce55`, свой syslog
  (`apcie … power up done`, `asi … CMD size`), RTKit AP/IOP power 0x20. Зависание при записи регистров
  очередей. Разбор SPTM (`nvme.c`, bootstrap): при `nvme-secure-bar` (и без `nvme-secure-reg-layout`)
  SPTM пишет AQA 0x24, ASQ 0x28/0x2c, ACQ 0x30/0x34, базы I/O SQ 0x1200/0x1204 и CQ 0x1208/0x120c,
  IOQA 0x1210 в **защищённую копию BAR** = ADT ans reg[9] `0x45dcc0000`; NVMMU — в обычной BAR
  (+0x28000: 0x28100 = 0x3f, 0x28108/0x28110 базы TCB); всё 32-битными половинами.
  Патч `kernel/patches/nvme_apple_secure_bar.py`, в DT reg "secure".
- Четвёртая проба (20:55): `secure bar: yes`, зависание сразу после — до трассы после записи
  LSQ_CTRL `0x24908`. В macOS на M5 класс `AppleANS3CGv2Controller`; при CoastGuard он вообще не вызывает
  EnableLinearSQ (флаг 0x910), без CG пишет 1 в 0x24908 (или 0x2813c при `nvme-secure-reg-layout`).
  Звонки SQ у ANS3: 0x2490c/0x24910 (как в Linux). Обе пробы зависли в окне 1,07–1,28 с после старта —
  возможно, дело не в записи, а в событии после загрузки ANS. Проверка: `nvme_apple_lsq_probe.py`
  (2 с ожидания с трассой и счётчиком прерываний, затем отдельные чтение и запись 0x24908).
- Пятая проба (21:05): 2 с ожидания без проблем (1 прерывание NVMe), чтение `LSQ_CTRL` = **0x1**
  (уже включено после загрузки ANS), **запись в него вешает машину**. Теперь все регистры настройки
  очередей читаются и пишутся только при отличии (`nvme_apple_set_if_changed.py`, трасса каждого шага).
- **Шестая проба (21:12): NVMe работает (только чтение).** `nvme0n1` APPLE SSD AP2048Z, 1863 GiB,
  разделы p1 550 MiB (iBootSystemContainer), p2 1,75 TiB (основная macOS), p3 64 GiB (TEST MACOS),
  p4 953 MiB (J714CESP), p5 5 GiB (recovery); ещё служебные namespace `nvme0n2`, `nvme0n3`. Все `ro=1`.
  Логический сектор 4096 байт (GPT по смещению 4096). Регистры после загрузки ANS: `LSQ_CTRL` = 1 (запись
  вешает), ASQ/ACQ/TCB содержат прежние адреса m1n1, переписываются без проблем. `CAP` = 0x20f00100fd.
  Трасса оставлена в dyndbg (`nvme_apple.dyndbg=+p loglevel=8`), паузы убраны (`nvme_apple_quiet.py`).
- **Раздел Linux (2026-10-23):** `J714CLNX` = disk0s7 в macOS, но **`nvme0n1p4` в Linux** (diskutil переупорядочил записи GPT), 25 ГБ, отрезан от TEST MACOS
  (69 → 44 ГБ). PARTUUID <LINUX-PARTUUID>, LBA (4 КБ) 480894208 + 6103552, кончается
  ровно у J714CESP. Окно записи драйвера = этот раздел (`kernel/linux-window.conf`,
  `nvme_apple_write_window.py`). Система: Fedora 44 aarch64 (`make_rootfs.sh`, ext4 UUID 6a714c00-…-0001),
  запись из macOS `install_rootfs.sh`, переход initramfs → `switch_root` после проверки начала раздела.
- **Запись (2026-10-24):** одна запись 4 КБ + flush проходит; запись 1 МБ (несколько страниц в команде)
  роняет ANS (`crashed` = 3, I/O error после 60 блоков, контроллер удалён). Чтение больших блоков работает.
  Монтирование ext4 на запись падало по той же причине. Автопереход в Fedora временно выключен
  (`NOROOT=1 make_initramfs.sh`); проверка размеров записи и вывод причины: `nvme-write-test`.
- Причина падения при записи (`nvme-write-test`): `assert failed: [7454]:CQ (Host I/O) DB error, status_reg 0x4,
  head: 63`. Не запись как таковая, а оборот кольца I/O CQ после ~63 команд: в защищённой BAR 0x1210 —
  это IOQA (как AQA, 0-based: SPTM считает SQ = (поле+1)·64 байт), а Linux писал 64|64<<16 (смысл
  MAX_PEND_CMDS у M1) → прошивка считала очереди на 65 элементов. Исправление `nvme_apple_ioqa.py` (63|63<<16).
- **Запись работает (2026-10-24):** после исправления IOQA `nvme-write-test` — все размеры 4 КБ…1 МБ ok,
  100 циклов «запись 16 КБ → чтение» без расхождений и падений. Автопереход в Fedora возвращён.
- **Fedora с раздела загрузилась (2026-10-24):** ext4 растянута до 23 ГБ, systemd, вход root. Ошибка: правило udev
  `60-j714c-readonly.rules` срабатывало до импорта ID_FS_UUID и пометило ro и сам корень (`Trying to write to
  read-only block-device nvme0n1p4`). Исправлено: `99-j714c-readonly.rules` + проверка ID_PART_ENTRY_UUID.

## USB, этап 1: шина SPMI и PD-контроллеры (2026-10-24)

- На M5 PD-контроллеры USB-C (`hpm0/1/5` на `nub-spmi-a0`, `hpm2` на `nub-spmi-a1`, `usbc,sn201202x,spmi`) —
  на SPMI, как у M3 (в Asahi: `tipd/spmi.c`, `t8122-usbpd-spmi.dtsi`, `t603x-j514-j516.dtsi`). Отличие: в ADT
  три прерывания (interrupt-type 0,2,3 = irq, sleep, wake), нет `select` → `tipd_spmi_no_select.py` (опрос).
- Порты: usb-drd0/1/2 (`usb-drd,t6050|t8142`, DART t8110 по +0xc80000/+0xd00000 как у M3), atc-phy0..3
  (`atc-phy,t6050|t6040`, у каждого свой сопроцессор `acio-phy-cpuN`, RTKit). Это этап 2.
- Ядро: SPMI_APPLE, TYPEC, TYPEC_SN201202X, USB-сеть (cdc_ether, cdc_ncm, rndis_host), SND_USB_AUDIO встроены.
- Образ Fedora: systemd-networkd (DHCP на USB-сетевых картах), resolved, `usb-check`.
- Проба 1 (11:30): шины SPMI работают — на `/sys/bus/spmi` устройства `0-08 0-0a 0-0c 1-0c`; но драйвера
  `sn201202x` нет: каталог `drivers/usb/typec/tipd/` подключается только по `CONFIG_TYPEC_TPS6598X` (был `m`),
  поэтому встроенный SPMI-вариант не компилировался. Исправлено: `TYPEC_TPS6598X=y`.
- Проба 2 (11:45): драйвер sn201202x запускается, но каждая транзакция SPMI — `failed to wait for RX FIFO
  not empty`, -110. Причина: в ADT у шин `gen = 4`; в macOS у каждого поколения свой обработчик
  (`AppleGenNSPMIHandler::initHandler` заполняет таблицу регистров). Gen0 (Linux): статус +0, команда +4,
  ответ +8, маска IRQ +0x20, ack +0x60, RX пуст бит 24. Gen4: +0x200, +0x210, +0x220, +0x400, +0x600,
  бит 30 (константы из kernelcache 0xfffffe00076c2ce0…). Патч `spmi_apple_gen4.py` (notify выключен, опрос).
- **Этап 1 работает (2026-10-24, 12:00):** с раскладкой Gen4 SPMI отвечает, `sn201202x` поднимает 4 порта Type-C:
  port0 = hpm0 (левый задний), port1 = hpm1 (левый передний), port2 = hpm5 (MagSafe: зарядка, sink, PD),
  port3 = hpm2 (правый): флешка → роль host + source, без PD. Данные USB — этап 2 (dwc3 + DART + atcphy).

## USB, этап 2: данные (USB 2.0), 2026-10-24

- Узлы как у M3 Max (`t6031-dieX.dtsi`): на порт dwc3 (`apple,t8103-dwc3`, core +0x2280000 0xcd00,
  apple +0x228cd00), два DART t8110 (+0x2f00000/+0x2f80000), atcphy (core +0x3000000, usb2phy +0x2a90000,
  pipehandler +0x2a84000). Базы ATC0/1/2 = 0x2a0000000 / 0x2a8000000 / 0x380000000 (M3: 0x700000000…).
  IRQ dwc3 1419/1451/1483, DART 1423/1455/1487. Порты: hpm0↔ATC0, hpm1↔ATC1, hpm2↔ATC2 (acio-parent).
- Питание: ATCn_USB (pmgr reg2 +0x150/0x168/0x180) ← ATCn_COMMON (reg0 +0x208/0x210/0x238) + ATCn_USB_AON
  (reg2 +0x148/0x160/0x178); FAB3_SOC/FAB5_SOC (reg0 +0x1e0/0x1f0) always-on.
- PHY M5 (`atc-phy,t6050|t6040`) со своим сопроцессором и другими калибровками → пока режим «только USB2»
  (`atcphy_t6050_usb2.py`): USB2PHY совпадает с M1–M3 (tunable_USB2PHY_HOST: +0x08 маска 0x7003), SS-линии
  выключены, PIPE на заглушке, `maximum-speed = high-speed`.
- Проба 1 этапа 2 (12:45): система грузится, но `ATCn_USB_AON` не включаются — `Failed to reach power state 0xf
  (now: 0x8710000f / 0x8510000f)`: бит 31 (APPLE_PMGR_RESET) остаётся выставленным, `apple_pmgr_ps_set` его не
  трогает. PHY/DART/dwc3 из-за этого в deferred. Патч `pmgr_clear_reset.py` (`apple,clear-reset` на USB_AON и USB,
  плюс лог исходных значений доменов t6050).
- Проба 2 этапа 2 (13:00): бит сброса снимается (0x0710000f / 0x0510000f), но USB_AON так и не включается.
  Корень Fedora теперь rw, остальные разделы ro (правило udev 99- работает). Следующая проба: USB_AON не
  описан (оставлен прошивке), ATCn_USB зависит только от ATCn_COMMON.
- Проба 3 этапа 2 (13:15): исходные значения PS (лог при загрузке): fab3/5/6, ans, atcN_common — вкл. (`…ff`);
  atc0_usb `0x87100000`, atc1/2_usb `0x85100400` — выкл., сброс (бит 31), у 1/2 ещё DEV_DISABLE (бит 10):
  m1n1 полностью обесточил USB перед kboot. Без AON-родителя atcN_usb тоже не включается.
  Следующая проба: таймаут 100 мс вместо 100 мкс, лог фактического значения (`pmgr_t6050_slow.py`), AON снова родитель.
- Проба 4 этапа 2 (13:40): значение после записи = исходному → запись в 0x280000000+… не действует. Причина:
  байт 0x13 записи PMGR `devices` — это **группа регистров PS**, а не индекс `reg` ADT.
  `AppleT6050PMGR::initRegGroups`: группа 2 = (RegMap 0, +0x20000), 3 = (0, +0x100000), 8 = (0, +0x88000 —
  блок запуска ядер), 0x16 = (1, +0x35000), 0x20/0x22–0x24 — другие карты. Группы 0/1 = начала reg[0]/reg[1].
  USB-домены перенесены: ATCn_USB_AON/USB = 0x280620148/150, …160/168, …178/180.
- Проба 5 этапа 2 (13:55): ATCn_COMMON (группа 0) реально переключаются из Linux (0x0/0xf reached), но
  `0x280620148…` (группа 2 по таблице initRegGroups) читается 0 — регистров там нет. Значения по старому
  адресу `0x280000000+…` правдоподобны (сброс/DEV_DISABLE, видимо от выключения USB в m1n1), но запись
  игнорируется. В macOS `_setPSLevel` пишет через внешнюю функцию ядра — вероятно, эти PS защищены (SPTM/
  аналог). **Этап 2 приостановлен**: основной DTS возвращён к этапу 1, наработки — `kernel/t6050-j714c-usb2-wip.dts`.
  Патчи atcphy USB2-only, pmgr clear-reset/лог/таймаут остаются в ядре (на этап 1 не влияют).

## SMC (2026-10-24)

- ADT `/arm-io/smc` (iop,ascwrap-v6, RTKit запущен iBoot): asc 0x28c600000, mailbox +0x8000, IRQ 899–902
  (ADT 0x383–0x386); SRAM = `iop-smc-nub` region-base 0x28de00000, 0x140000 (у M3 Max 0x2a4400000/0x2a5e00000).
- Драйверы Asahi: `macsmc` (MFD, `apple_rtkit_wake`), `macsmc-power` (батарея/зарядка), `macsmc-input`
  (кнопка питания, крышка), `macsmc-reboot` (MBSE = off1 / phra; ячейки nvmem PMU необязательны, не описаны).
- Проба 1 (14:20): SMC работает — RTKit отвечает, `macsmc-input` (кнопка питания/крышка) и `macsmc-reboot`
  («Handling reboot and poweroff requests via SMC») зарегистрированы, прошивка SMC не упала. Затем на 1,13 с
  зависание без сообщений. Следующий драйвер — `macsmc-power`: при запуске он **пишет** ключи зарядки
  (CHTE/CH0C, CH0I, CH0K, CH0B). Патч `macsmc_power_readonly.py`: на t6050 без записей, только чтение, лог начала/конца.
- Проба 2 (14:35): с MagSafe, драйвер батареи без записей — зависание сразу после `macsmc-power: probe start
  (read-only)`, значит, виснет уже чтение ключей батареи (B0AV/CHIS/BCF0/CHWA… или регистрация power_supply).
  Батарея временно выключена (`MACSMC_POWER` off); SMC, кнопка питания и выключение остаются — проверяем poweroff.
- Проба 3 (14:50): **reboot через SMC работает**. `poweroff` выключает, но Mac тут же включается — нет ячеек
  PMU (shutdown_flag/boot_stage). PMU: ADT nub-spmi0 (gen 4, IRQ 726) / spmi-abbeyL1 (`pmu,abbey`, SPMI 0xe),
  info-leg_scrpad 0xf800 и clock_offset 0x2100 как у M3 Max → те же ячейки (f801, f802, f80f bit 3, 2100).
  Кнопка: SMC пишет в syslog «SMC HID Event: 01 06 01/00», но уведомлений в Linux нет → трасса NTAP и уведомлений.
- **Проба 4 (15:05): `poweroff` полностью выключает Mac** (ячейки PMU работают). NTAP = 0, 3866 ключей SMC.
  Кнопка: уведомления приходят — 0x72010601/0x72010600 = SMC_EV_BTN, кнопка 0x06 (BTN_TOUCHID), нажата/отпущена;
  macsmc-input выдаёт KEY_POWER. Реакции нет — проверить systemd-logind в образе Fedora.
- Проба 5: кнопка помечена `power-switch`, но `systemd-logind` = failed — в минимальном образе не было D-Bus.
  Образ Fedora пересобран с `dbus-broker` (logind, hostnamectl, timedatectl).
- Батарея: все команды SMC с таймаутом, а Mac виснет целиком → подозрение на доступ к общему буферу SRAM
  (данные > 4 байт идут через `smc->shmem`, окно SRAM взято из ADT `iop-smc-nub region-base` наугад).
  Трасса `macsmc_cmd_trace.py`: адрес shmem, первые 120 обращений к ключам и каждое чтение/запись SRAM.
- Проба 6 (15:30): окно SRAM верное (shmem iova 0x28de8e000… внутри 0x28de00000–0x28df3ffff); 8-байтное чтение
  через SRAM (CHNC) работает, а 255-байтное (BMDN) вешает Mac внутри memcpy_fromio — он читает хвост байтами.
  SRAM SMC на t6050, видимо, принимает только 32/64-битные обращения. Патч `macsmc_sram32.py`: весь обмен
  с SRAM (чтение, запись, key info, атомарная запись) 32-битными словами. Трасса оставлена в dyndbg.
- Проба 8: с readq-only то же зависание на BMDN r255 → дело не в ширине доступа, а в запросе 255 байт
  (ключ строки меньше). Патч `macsmc_power_strings.py`: BMDN/BMSN/BMDT читаются размером из key info.
- **Батарея работает (2026-10-24, 15:40):** с чтением строк по настоящему размеру ключа (BMDN r32, BMSN r21,
  BMDT r7) `macsmc-power: probe done: battery yes, AC yes`, система грузится до Fedora. Уведомление SMC
  0x71020000 (вероятно, событие питания). Отладка SMC убрана в dyndbg, `audit=0` в параметрах (шум audit).
  Шум NVMe «PANICLOG not yet written, ERR_ABORT» — сообщения самой прошивки ANS, безвредны.

## USB, этап 2, попытка 2 (2026-10-24)

- Разбор `ApplePMGR::_getDevicePsRegGroup/_getDevicePsRegIndex/_setPSLevel`: у записи `devices` байт 0x13 —
  группа PS, индекс = (u32@0x10 >> 3) & 0x1fffff, регистр = база группы + индекс·8. База группы — из ADT
  `pmgr/ps-groups` (12 байт на группу: индекс reg ADT, смещение): 0→reg[0], 1→reg[1], **2→reg[9] = 0x288300000**
  (блок AON, там же watchdog), 3→reg[51], 4→reg[46], 5→reg[49]. (initRegGroups — другие группы регистров.)
- USB-домены: ATCn_USB_AON/USB = 0x288300148/150, 160/168, 178/180. Этап 2 возвращён в основной DTS
  (поверх SMC), питание USB — новый узел `pmgr_aon`.
- Проба 1 (16:05): загрузка без ошибок питания (домены USB AON в группе 2 приняты), батарея в fastfetch (98 %, 89 Вт).
  Зависание при подключении флешки. Трасса шагов `usb_trace.py` (mux → USB2 PHY → reset → dwc3 core → xHCI).
- Проба 2 (16:15, правый порт = ATC2): `mux set mode 1` → `usb2 phy power on: ctl 0xb sig 0x1c0000f` → зависание
  (USB2PHY читается). Подозрение: запись в ядро PHY (`ATCPHY_EVT_USB2_CTL`, core +0x0) без питания
  ATCn_PHYMXWRAP (группа 2, +0x158/0x170/0x188). Домены PHYMXWRAP добавлены родителями ATCn_USB, трасса подробнее.
- Проба 3 (16:25): с PHYMXWRAP зависание то же — точно на записи в ядро PHY (`EVT_USB2_CTL`, core +0x0).
  Ядро PHY на t6050 из Linux недоступно (видимо, его держит сопроцессор acio-phy). В USB2-режиме запись пропущена.
- ВМ сборки дважды останавливалась с несброшенными файлами (пустые объекты git и .o) → после коммитов и сборки `sync`.
- **USB 2.0 работает (2026-10-24, 16:35):** правый порт, флешка ASolid 32 ГБ: mux → USB2 PHY → dwc3 core → xHCI
  (USB 3.1 SuperSpeed контроллер, `maximum-speed = high-speed`) → `usb 1-1: new high-speed USB device` →
  usb-storage → `sda`, FAT смонтирована, файлы читаются. Ключ: без записи в ядро PHY (EVT_USB2_CTL).
  Трасса USB — в dyndbg. USB 3 потребует ядра PHY (линии SS), которое на t6050 вешает шину — следующий этап.
- **Проверено (2026-10-24, 17:00):** внешняя USB-клавиатура Keychron K5 SE (full-speed), интернет через
  Android-телефон (rndis_host → enu1, DHCP networkd, адрес 10.209.220.108), `dnf update` и установка пакетов
  (btop) из Fedora прямо на Mac. btop: батарея 99 %, 9 Вт, температура CPU 32 °C (SMC).

## SMP, попытка 2 (2026-10-24)

- AppleT6050PMGR наследует **ApplePMGR** (v1). Цепочка: `configCPUComplexPowerState(complex, on)` →
  `ApplePMGR::enableCluster(phys_cluster, on, wait, ...)`: читает регистр RegGroup 2 (= RegMap 0 + 0x20000 =
  **0x280620000**) + phys_id·4, ставит младший полубайт 0xf/0 (как PS), затем `waitReg32` и `getClusterPowerState`.
  phys_id — `getPhysicalClusterID` из таблицы кластеров (вероятно, ADT pmgr `acc-clusters`: 0x16/0, 0x17/1, 0x05/2).
- Топология: 3 кластера по 6 ядер — MCPU0 (PS 0x280600000+8·0..5), MCPU1 (+8·6..11), PCPU (+8·12..17);
  кластерные PS: MCPM0 +0x90, MCPM1 +0x98, PCPM +0xa0.
- В прошлых пробах кластеры не включались — вероятный недостающий шаг. Инструмент: debugfs
  `/sys/kernel/debug/j714c/mmio` (`j714c_mmio.py`, только блоки PMGR), скрипт `smp-probe` (только чтение).
- smp-probe (17:00, после загрузки по цепочке):
  - PS всех 18 ядер и 3 CPM = 0x1f0 (цель 0, **факт 0xf**, бит 8) → ядра и кластеры **запитаны** (авто-PM).
  - Блок 0x280620000: слова 0–4 = 0xf (кластеры включены), дальше 0x104, 0x40, 0x104, 0x100, 0x100, 0, 1,1,1,1;
    +0x54 = ffffffff, +0x58 = ffffffe0, +0x88 = 0x16. Включение кластера — не недостающий шаг.
  - Блок старта +0x88000: +0x0 = +0x4 = **0x3c000** (было 0x3fffe): биты 1..13 сброшены — это попытки m1n1
    (stage1 и stage2) записать W1C `1<<(4·кластер+ядро)` (кл. 0: 0–5, 1: 4–9, 2: 8–13). Остались 14..17.
- configMiscCores (ветка «v2», [this+0x238c]==2), группа 8: пишет `+0x4` = 1<<бит_кластера (по die), затем
  `+0x8+4·индекс_кластера` = 1<<бит_ядра. Регистры +0x8.. — «спусковые» (читаются 0).
- ADT /cpus: MPIDR cpu0 0x0, cpu6 0x100, cpu12 0x200, cpu17 0x205 (Linux видит 0x40000 — бит Aff2);
  cpu-impl-reg 0x21{0,1,2}{0..5}50000 (шаг ядра 0x100000, размер 0x9018), acc-impl-reg 0x21{0,1,2}f00000 (0x40088),
  cpm-impl-reg 0x21{0,1,2}e40000 (0xc020), reg-private 0x21X010000; cpu0 «running», остальные «waiting»;
  у кластера P `cluster-power-down`. Сравнительное чтение регистров ядра 0 и «ждущих» ядер (MMIO-инструмент).
- smp-cpuregs, попытка 1: Mac завис на первом чтении acc-impl-reg кластера 0 (0x210f00000) через
  обычный ioremap (posted, nGnRE). Инструмент переведён на ioremap_np (nGnRnE, как требует внутренняя
  шина Apple); порядок чтения: cpu-impl-reg (cpu0 первым), ACC/CPM в конце.
- smp-cpuregs, попытка 2 (ioremap_np): cpu0 cpu-impl-reg 0x210050000 = `0411c001 00100100 0 0` →
  RVBAR = 0x001001000411c001: бит 0 = lock, адрес 0x1000411c000 (база stage1 m1n1), бит 52 — флаг.
  Зависание на 0x210051000 — ошибка скрипта (шаг ядер 0x100000, не 0x1000; cpu1 = 0x210150000). Исправлено.
- smp-cpuregs, попытка 3: cpu-impl-reg всех 18 ядер читаются: `0591c001 0X100100 0 0` — RVBAR у всех один,
  0x1000591c000 (база stage1 m1n1, меняется от загрузки к загрузке: 0x4ce8000/0x411c000/0x591c000), lock = 1;
  в старшем слове биты 56+ = номер кластера, бит 52 — флаг. CPM 0x210e40000 = 0; на ACC 0x210f00000 зависание
  (и с ioremap_np).
- Опыт `smp-try` (ядро j714c-smp + DT `reserved-memory/j714c-rvbar@10004000000`, 32 МиБ, в линейной карте):
  заглушка по адресу RVBAR пишет MPIDR и CurrentEL ядра в слот кластер·8+ядро; затем запросы старта:
  A — W1C бит 14 в +0x4, B/C — запись macOS (+0x4 бит кластера, +0x8+4·кластер бит ядра).
- smp-try (17:50): заглушка записана по RVBAR 0x10004ea8000 (в резерве), **0 ядер** дошли до неё во всех опытах.
  A: W1C 0x4000 → +0x0/+0x4 = 0x38000 (бит 14 сброшен), ядро не стартовало; B/C: +0x8../+0x10 читаются 0, ядер нет.
  Гипотеза: бит в +0x4 — «ядру разрешён старт» (m1n1 делает set32, iBoot оставил 0x3fffe), старт — запись
  в +0x8+4·кластер; сброшенный бит блокирует старт. Нетронуты биты 15..17 → опыт `smp-try2`
  (только слово кластера, +0x4 не трогаем; затем запись в +0x0).
- smp-try2 (18:00, RVBAR 0x10004b38000): D/E/F — запись 1<<3 в +0x10/+0x8/+0xc при взведённом бите в +0x4:
  ядер нет. G — запись в +0x0: регистр только для чтения (не меняется). **0 ядер** во всех опытах.
  Вывод: блок +0x88000 сам по себе ядра не запускает (или нужен предварительный шаг вне его).
- Разбор macOS, уточнение: XNU запускает ядро через platform function из ADT `cpuN/function-enable_core` =
  <pmgr phandle 0x1ea, 'Core', 1<<cpu-id> → `ApplePMGR::enableCPUCores(mask, on)` → `configMiscCores`.
  В configMiscCores (ветка ==2): ядро ищется в ADT pmgr `acc-cores` (8 байт: id, 0, линейный №, № в кластере,
  кластер); `+0x4` (на die) = 1<<линейный № (как W1C у нас); затем для каждого кластера пишется
  `+0x8 + 4·поле_кластера` = биты ядер. Поле кластера — вероятно, физический ID из `acc-clusters`
  (MCPU0 0x16, MCPU1 0x17, PCPU 0x05) → слова **+0x60, +0x64, +0x1c**, а не +0x8..+0x10. Опыт `smp-try3`.
- smp-try3 (18:05, RVBAR 0x10004338000): блок +0x00..+0xc4 — всё 0, кроме +0x0/+0x4 = 0x3c000. Записи в
  +0x60/+0x64/+0x1c не держатся (читаются 0), **0 ядер**. Новая проверка (`smp-try4`): попадает ли заглушка
  в DRAM — диапазон stage1 m1n1 может быть защищён от записи (AMCC/CTRR), тогда ядра видят старый код.
- smp-try4 (18:15, RVBAR 0x10004ee4000): до записи по RVBAR лежит вектор сброса stage1 m1n1
  (`d2800609 1400023e` = mov x9,#0x30; b cpu_reset), после — заглушка, **в DRAM** (защиты нет).
  Запрос ядра 15 (+0x4 W1C → 0x34000, +0x1c/+0x10 = 1<<3) — **0 ядер**. Итог: ядра не выходят из сброса;
  записи в блок PMGR +0x88000 принимаются (биты +0x4 гаснут), но шага, который реально снимает сброс,
  у нас нет. Кандидаты: путь XNU `cpu_start` на SPTM-платформе (SPTM мапит cpu-impl-reg/acc-impl-reg),
  регистры ядра в cpu-impl-reg/reg-private, ACC (на чтении висит).
- Разбор XNU/SPTM (18:30): `PE_cpu_start` — заглушка «unimplemented»; XNU `cpu_start()` (строка
  "cpu_start() cpu: %d") в конце вызывает `gPMGR->enableCPUCore(cpu_id)` (vtable +0x880) →
  `enableCPUCores(1<<cpu, 1)` → `configMiscCores`. SPTM ядра не запускает (только `sptm_register_cpu`
  на пришедшем ядре). Парсер топологии XNU: поле кластера +0x20 = ADT `die-cluster-id` (0/1/2),
  поле ядра +0x7c = `cluster-core-id` → macOS пишет ровно `+0x4 = 1<<линейный`, `+0x8+4·кластер = 1<<ядро`
  (наши опыты B/C/K). Значит, не хватает предварительного состояния. Кандидат: `ApplePMGR::enableCluster`
  — RegGroup 2 (0x280620000) + 4·физ. ID (`getPhysicalClusterID`, вероятно `acc-clusters` 0x16/0x17/0x05 →
  +0x58/+0x5c/+0x14), младший полубайт = 0xf, ожидание. В пробе там 0xffffffe0 и 0x104 — не «включено».
  Опыт `smp-try5`: запрос кластера PCPU (+0x14), старт ядра 16; затем ещё PS ядра 17 = on и старт.
- smp-try5 (18:40, RVBAR 0x10004a1c000): блок 0x280620000 = прежний (0–4: 0xf; +0x14 0x104, +0x18 0x40,
  +0x1c 0x104, +0x20/+0x24 0x100, +0x2c..+0x38 1, +0x54 ffffffff, +0x58 ffffffe0, +0x88 0x16).
  N: запись 0x10f в +0x14 игнорируется (остаётся 0x104), старт ядра 16 — 0 ядер.
  O: PS ядра 17 (0x280600088) 0x1f0 → запись 0x1ff даёт 0xf0: бит 8 — W1C, **цель (0..3) не пишется**
  (PS ядер заблокированы/управляются аппаратно); старт ядра 17 — 0 ядер.
  Итог серии: последовательность macOS (+0x4, +0x8+4·кластер) повторена точно, ядра не выходят из сброса;
  регистры кластеров и цели PS ядер для нас только на чтение. Вероятно, на M5 часть управления ядрами
  закрыта (lockdown после iBoot) или нужен шаг вне PMGR (ACC/cpu-impl), который macOS делает неявно.
  SMP отложен; Linux работает на одном ядре.
- Продолжаем SMP (18:50). AppleT6050PMGR не переопределяет путь запуска (enableCPUCore/configMiscCores/
  writeReg32 — общие ApplePMGR; writeReg32 пишет MMIO напрямую). RegMap 9 (ACCPwrCtl) на t6050 не
  отображён. Таблица RegMap→ADT reg в `initRegMaps` (0→0, 2→1, 0x5b→2, 5→3, …, 0x88→0x3b).
  Новая зацепка: XNU `cpu_start()` перед вызовом PMGR пишет 0xc5acce55 в +0xfb0 CoreSight-блока ядра
  (ADT `coresight-reg`, cpu0 0x210010000, cpu1 0x210110000, cpu14 0x212210000) — разблокировка внешней
  отладки. Через неё видно состояние ядра (EDPRSR) и есть EDPRCR (запрос питания/тёплого сброса).
  Проба `smp-dbg` — только чтение.
- smp-dbg (19:00): Mac завис на первом чтении CoreSight cpu0 (0x210010d00) — внешняя отладка закрыта.
  Перепроверка XNU: запись 0xc5acce55 в +0xfb0 выполняется только при отладочном флаге → ложный след.
- Публичные источники (2026-10-24):
  - Блог Yureka Lilian «The forgetful CPU (Linux on M4)», https://yuka.dev/blog-2026-10-02-linux-m4.html —
    на M4 вторичные ядра стартуют обычной PMGR-последовательностью M1–M3, RVBAR уже верный (запись не нужна);
    на M4+ WFI теряет архитектурное состояние → Linux нужен `idle=nop` (+ WFxT override). Пригодится после старта.
  - Проект m5-azahi PR #5, https://github.com/Sowyu/m5-azahi/pull/5 — M5 (t6050, J714s): та же картина,
    тот же разбор configMiscCores (+0x4 линейный бит, +0x8), гипотеза «причина вне PMGR / сброс принадлежит
    защищённому монитору», железных опытов нет. Упоминают отсутствующую запись ACC restore в T6050
    frequency setup и политику CPM gating (boot-arg XNU).
- Гипотеза: ждущие ядра тактируются (их cpu-impl-reg читаются) — возможно, они не в сбросе, а «припаркованы»
  iBoot (ADT state = waiting). Проба `smp-impl`: первые 0x100 байт cpu-impl-reg cpu0/cpu1/cpu6/cpu14.
- smp-impl, попытка 1 (19:10): cpu-impl cpu0 читается до +0x8c, на +0x90 зависание. cpu0:
  +0x00 04c48001 00100100 0 0 | +0x10..+0x2c 0 | +0x30 024e1e00 10000980 02000000 19400000 |
  +0x40 0 0 88001fe0 9c881804 | +0x50 0 00000308 08001000 1665a000 | +0x60 0c020000 00006008 03980200 0 |
  +0x70 00000200 00040000 0 0 | +0x80 0. Скрипт ограничен 0x00..0x8c, ждущие ядра первыми (cpu1, cpu6, cpu14).
- smp-impl, попытка 2 (19:20): cpu-impl +0x00..+0x8c у cpu1/cpu6/cpu14 совпадает с cpu0 всем, **кроме +0x18**:
  у ждущих ядер `+0x18 = 3`, у работающего cpu0 `0`. (RVBAR в эту загрузку 0x10005738000.)
  Похоже на удержание ядра (сброс/запрет). Опыт `smp-try6`: cpu14 +0x18 3→2→0, затем PMGR-старт;
  cpu15 — сначала PMGR-старт, затем +0x18 = 0.
- smp-try6 (19:30): cpu-impl +0x18 не пишется (3 остаётся) — это статус; PMGR-старт его не меняет, 0 ядер.
- Гипотеза: ждущие ядра спят в WFI (на M4+ WFI теряет состояние, пробуждение = старт с RVBAR) → будить IPI.
  Ядро: j714c-smp получил команды `sev`, `ipig <v>` / `ipil <v>` (быстрые IPI Apple, s3_5_c15_c0_1/0).
  Опыт `smp-try7`: SEV, IPI cpu14/cpu1/cpu6, проверка заглушки и статуса +0x18. Нужен новый boot.bin.
- smp-try7 (19:45): SEV и быстрые IPI (global 0x20002 → cpu14, local 1 → cpu1, global 0x10000 → cpu6) —
  0 ядер, статус +0x18 = 3 без изменений. MPIDR загрузочного ядра = **0x80040000** (Aff2 = 4 — на M1–M3
  такого нет; важно для cpu_logical_map и IPI позже).
- Источник: блог Yureka (M4) — ядра M4 заработали с `smp_start_offset` базовых M1–M3, а не с ожидаемым.
  Asahi progress report 7.2 (https://asahilinux.org/2026/08/progress-report-7-2/): у Yureka на M4/M5 Linux
  падал при >1 ядре — т.е. у них вторичные ядра стартуют. Проба `smp-scan`: блоки +0x54000/+0x34000/+0x28000.
- smp-scan (19:55): +0x88000 читается (0x3c000 маска); на +0x54000 зависание — блока нет.
- Разбор AppleT6050PMGR: переопределяет `writeReg32` (vtable 0x1068), но лишь отбрасывает RegMap 2 +0x298 и
  зовёт базовый. `writeACCReg(complex, off, val)` — через таблицу `accMapping` (3×11 записей, regmap→логич.
  начало): 0xe20000, 0xe40000 (CPM), 0xe50000, 0xe70000, 0x050000..0x550000 (ядра 0–5), 0xf00000 (ACC);
  логическое смещение = от базы кластера 0x21c000000. `restoreACC(c)` пишет **1 в 0xe440f8 = CPM+0x40f8**
  (0x210e440f8 / 0x211e440f8 / 0x212e440f8) — «ACC restore» из заметок m5-azahi. Опыт `smp-try8`.
- smp-try8, попытка 1 (20:05): зависание на 32-битном чтении 0x210e440f0. Регистры ACC пишутся macOS через
  writeReg64 → в инструмент добавлены 64-битные `q`/`Q` (readq/writeq); скрипт читает/пишет только +0x40f8.
- smp-try8, попытка 2 (20:10): 64-битное чтение CPM+0x40f8 работает, у всех кластеров 0. Запись 1 в PCPU
  принята (читается снова 0 — триггер), старт ядра 16 — **0 ядер**, статус +0x18 = 3. Затем зависание:
  почти наверняка запись CPM+0x40f8 кластера MCPU0 (на нём работает Linux) — так делать нельзя.
- Полная цепочка macOS подтверждена: `AppleARMCPU::startCPU` → platform function `enable_core`
  (`ApplePMGRFunctionEnableCPUCore::callFunction(1)`) → `enableCPUCores` → `configMiscCores`. Других записей
  перед стартом нет. Базовый `ApplePMGR::restoreACC` — счётчики/энергия/фичи ACC (восстановление после сна).
  `enableCPMPowerDomainGating` — бит 31 в SOC power-gate регистрах (+0x2c120…), не про ядра.
- Журнал m1n1 (22.10): stage1 сам пытается стартовать ядра — `Starting CPU 1..17 … Failed!`; перед этим
  `pmgr: Cleaning up device states…`; гипервизор m1n1: `CPUSTART unknown for this SoC!`; m1n1 уже добавляет
  `idle=nop arm64.nowfxt`. Гипотеза: состояние, мешающее старту, создаётся до Linux (iBoot raw-режим или
  stage1 m1n1: cleanup PMGR / его неудачные попытки старта). Проверить это можно только в m1n1 (вне моей работы).
- (20:15) По решению пользователя — локальная правка копии m1n1-t6050 (не официальный m1n1, без коммитов
  и пушей): в stage2 (`payload.c`) для T6050 не вызывается `smp_start_secondaries()`. Причина: m1n1 пишет
  +0x4 = 1<<(4·кластер+ядро) — для 6-ядерных кластеров t6050 это чужие биты; его старт ядер не работает.
  Очистка PMGR в m1n1 безвредна (лишь включает родителей активных устройств; в журнале ничего не включила).
  Stage1 (chainload) ядра не трогает → переустановка stage1 не нужна. Опыт `smp-try9`: ожидаем +0x4 = 0x3fffe,
  старт cpu1/cpu6/cpu14 последовательностью macOS на «чистых» ядрах.
- smp-try9 (20:25), stage2 m1n1 без старта ядер: блок запуска = **0x3fffe / 0x3fffe** (маска iBoot цела —
  правка m1n1 подхватилась). Последовательность macOS на нетронутых ядрах: cpu1 (+0x4=0x2 → 0x3fffc,
  +0x8=0x2), cpu6 (+0x4=0x40, +0xc=0x1), cpu14 (+0x4=0x4000, +0x10=0x4) — **0 ядер**, статус +0x18 = 3.
  Гипотеза «m1n1 портит состояние» опровергнута: ядра не стартуют и с нетронутой маской. Остаётся состояние
  от iBoot в raw-режиме (или условие, которого нет в коде macOS PMGR/XNU).
- Поиск отличий raw-режима iBoot (20:20): iBoot (mBoot-20457, Preboot restore/Firmware/all_flash/
  iBoot.j714c.RELEASE.im4p) не зашифрован (LZFSE) — распакован и дизассемблирован в work/kc/iboot/ (локально,
  не в git). Найдено: iBoot пишет PMGR **+0x80000** (0x280680004/…28/…2c; +0x4 — номер страницы физ. адреса,
  та же величина в AON 0x288330024 — служебный «почтовый ящик»), заполняет ADT (cluster-enable-timeout-ms = 50);
  /chosen/lock-regs — только AMCC CTRR. Прямого кода старта ядер пока не видно.
- Новый шаг: сравнить ADT raw-загрузки с ADT macOS. ADT iBoot лежит в зарезервированной нами области
  (0x10004000000–0x10006000000; по журналу m1n1 ~0x100051c8000) → ядро даёт read-only
  /sys/kernel/debug/j714c_smp/lowmem (весь диапазон, 32 МиБ) для выгрузки на флешку.
- Дамп всей области (lowmem, 32 МиБ) подвесил систему (Caps Lock/кнопка питания живы — их ведут MTP/SMC,
  tty не переключаются): в диапазоне есть закрытые участки. lowmem убран. Вместо него локальная правка
  копии m1n1 (kboot.c, только T6050): /chosen `j714c,adt` = <phys, size> ADT iBoot; ядро отдаёт
  /sys/kernel/debug/j714c_smp/adt только этого размера и только внутри зарезервированного диапазона.
- ADT raw-загрузки (из Linux через /chosen j714c,adt; work/adt/adt-raw.bin, не в git) vs ADT macOS:
  /cpus совпадает (state waiting, function-enable_core, адреса), отличается phandle pmgr (0x1e5 vs 0x1ea).
  /chosen: в raw-режиме boot-object-manifests = только `fuos` (в macOS krnl/sptm/trxm/…), iboot-stage-two-tag
  = mBoot-18000.161.10.701.1 (пара TEST MACOS), stage-one = mBoot-20457.41.3. Разборщики: work/tools/adt_raw.py,
  adt_txt.py.
- iBoot (дизассемблирован, work/kc/iboot): функция 0x18b470 пишет RVBAR = (entry & 0x3fffffff800) | 1 всем ядрам
  (список адресов 0x210050000 | кластер<<24 | ядро<<20, die<<38). **Перед этим** (0x3fdd8) iBoot пишет 64-битную 1
  в 0x21ce80000 каждого кластера — регистр, которого нет в карте PMGR macOS. Опыт `smp-try10`: прочитать его
  на всех кластерах, записать 1 на P/MCPU1 и стартовать ядро.
- smp-try10 (25.10): 0x21ce80000 = 1, +0x8 = 0xe у всех трёх кластеров уже в raw-режиме — iBoot этот шаг сделал.
  Повторная запись 1 + старт cpu14/cpu6 (маска 0x3fffe нетронута) — **0 ядер**, статус +0x18 = 3. Гипотеза отпала.
- iBoot второго этапа raw-режима — mBoot-18000 из Preboot тома TEST MACOS (boot/E06C…/usr/standalone/firmware/
  iBoot.img4, путь совпадает с boot-objects-path raw-ADT); распакован и дизассемблирован локально (iboot18.dis).
  Те же шаги, что в 20457: RVBAR-сеттер 0x18a1e8, перед ним 1 → 0x21ce80000, после — 1 → AON 0x288335200..228.
  Флаг uses_sptm (байт 0x47ed1c) читается только в пути восстановления из гибернации.
  Передача управления ОС — 0x47740: MMU off, чистка кешей, затем по флагам x25 bit0/bit1 ставит **бит 42**
  в 64-битных 0x2100f8100 / 0x2100f8108, ждёт S3_3_C15_C7_0 bit63 = 0, обнуляет регистры, прыгает.
  Опыт `smp-try11`: прочитать эти регистры, при сброшенном бите 42 — поставить и стартовать ядра.
- smp-try11 (25.10): 0x2100f8100/8108 и те же смещения в кластерах 1/2 читаются как ffffffffffffffff (похоже на
  «нет ответа»/закрытый доступ, а не на реальное значение); бит 42 формально «уже стоит», запись не делалась.
  Старт cpu1/cpu14 (маска нетронута) — **0 ядер**, статус +0x18 = 3. Зацепка из handoff iBoot не подтвердилась.
- Гипотеза PMP (25.10): в XNU t6050 `PE_cpu_start` не реализован → вторичные ядра стартуют только после загрузки
  kext (ApplePMGR); к этому моменту ApplePMP уже поднял прошивку PMP (отвечает на её MemInitReq/RegistryInitReq).
  Если на M5 включение ядра по запросу PMGR выполняет прошивка PMP, в raw-режиме (нет драйвера PMP) запрос никто
  не обслужит. Прошивка PMP загружена iBoot в обоих режимах (ADT pmp0 segment-ranges). Проба `smp-pmp`
  (только чтение): ASC CPU control +0x44 и mailbox +0x8110/+0x8114 у PMP0 (0x284e00000) и SMC (0x28c600000).
- smp-pmp, попытка 1: зависание на блочном чтении SMC ASC с +0x40. По драйверу macOS AppleASCWrapV6:
  +0x44 CPU control (бит 4 run), +0x8000 idle (биты 0–1), +0x8110/+0x8114 mailbox; +0x40 читается только при
  флаге. ADT reg[0]: SMC 0x28c600000, PMP0 0x284e00000. Проба переписана: только эти слова, по одному.
- smp-pmp (25.10): **SMC ASC +0x44 = 0x10 (работает), PMP ASC +0x44 = 0x00 (остановлен)**; idle SMC 0x68, PMP 0x6a;
  mailbox обоих 0x20001 (пусты). В raw-режиме iBoot загружает прошивку PMP, но не запускает её — это делает
  macOS ApplePMP (+ ответы на MemInitReq/RegistryInitReq). Сильный кандидат на причину.
  ASC v6 (AppleASCWrapV6): IORVBAR = reg[1]+0 (64-бит, bit0 lock; у PMP 0x284850000), run = +0x44 | 0x10.
  Опыт `smp-pmp2`: прочитать IORVBAR, поставить run, проверить сообщение PMP в I2A, стартовать cpu14.
- smp-pmp2 (25.10): IORVBAR PMP = 0x284500001 (iBoot прописал адрес SRAM-прошивки и заблокировал). После run
  (+0x44 = 0x10) PMP ожил: I2A mailbox 0x00100101 — одно сообщение (вероятно RTKit HELLO). Старт cpu14 —
  **0 ядер**, статус 3 (PMP ждёт инициализации от ОС).
- Протокол ApplePMPv2 (эндпоинт PMP0Endpoint1): класс = биты 52–55 (1 mem, 2 PM, 3/4 registry), тип = 48–51
  (mem: 0 InitReq, 2 AllocReq, 4 FreeReq; registry: 0 InitReq, 2 AddEntry, 4 Remove, 6/7 SetEntry). MemInitReq:
  ОС отображает для PMP окна регистров (`pio-reg-index` нуба) через DART pmp0 и отвечает (0x11… — Cnf);
  затем RegistryInit — передача ADT-свойств iop-pmp0-nub. Полный драйвер — дни работы.
- Порядок в IORegistry macOS: AppleARMCPU (0x3b3…0x425) → AppleT6050PMGR (0x4b4) → RTBuddy(PMP0) (0x599) →
  ApplePMPv2 (0x8b9). Ядра стартуют через PMGR → вероятно, до поднятия PMP, т.е. PMP для старта ядер, скорее
  всего, не нужен (не доказано: момент вызова startCPU не зафиксирован).
- Драйвер PMP (25.10): в дереве Asahi уже есть drivers/soc/apple/pmp.rs (Rust, "apple,t6000-pmp-v2"):
  RTKit, эндпоинт 0x20, opcodes 0x10 iova-table / 0x12 malloc / 0x14 free / 0x30 set-buf / 0x32 register-ioreg
  (именованные «tunables» → DT apple,tunable-<имя>) / 0x34 set-ioreg; перед стартом патчит bootargs в SRAM
  (BDID, DVID). Включены CONFIG_RUST=y, CONFIG_APPLE_PMP=y (rustc 1.99 в VM). DT: pmp_dart @0x2841a0000
  (+0x2841b0000, IRQ 371, apple,dma-range = vm-base 0x10000000000 / vm-size 0x1000000000, поток 0, locked
  iBoot), pmp_mbox @0x284e08000 (IRQ 396–399), pmp @0x284500000 (SRAM, "pmp") + asc 0x284e00000,
  dram-vendor-id 1, board-id 0xa. Tunables PMP пока не переданы (в ADT они в iop-pmp0-nub). Опыт `smp-pmp3`.
- smp-pmp3 (25.10): PMP запущен драйвером (+0x44 = 0x10), RTKit «Initializing (protocol version 12)», но
  «failed buffer request for 0x4000 bytes (-12)» → probe -62. Причина: DART PMP locked iBoot → Linux «Limited to
  ias=36 due to lock», а apple,dma-range (vm-base 0x10000000000) вне 36 бит. Убран dma-range (как у Asahi t600x/t602x).
  Ядра: 0, статус 3.
- smp-pmp3, попытка 2: без dma-range буферы выделяются, но probe снова -62 ровно через 1 с после «RTKit:
  Initializing (protocol version 12)» — PMP не подтверждает IOP power state. Прошивка объявляет системный
  эндпоинт 0x07, Linux его не запускает («Unknown system endpoint: 0x07»), а по комментарию rtkit.c без запуска
  системных эндпоинтов RTKit «отказывается загружаться». Патч `rtkit_ep7.py`: запускать и эндпоинт 7.
- smp-pmp3, попытка 3: после запуска EP7 PMP шлёт на нём 0x0010200000000000 (тип 1 = запрос буфера, размер 2),
  Linux не отвечал («message to unknown endpoint 07») → снова -62. Патч `rtkit_ep7_rx.py`: EP7 обслуживается как
  ioreport (буфер по запросу, остальные сообщения — эхо-ACK с логом «RTKit: EP07 …»).
- smp-pmp3, попытка 4: EP07 buffer request обслужен, но -62 остаётся. Вероятная причина: драйвер Asahi «будит»
  PMP (apple_rtkit_wake: сначала IOP power state INIT) — так на M1 Pro/Max, где iBoot оставляет PMP работающим.
  У нас PMP стартует с нуля и сам подтверждает питание после EPMAP. Патч `pmp_cold_boot.py`: если бит run не стоял —
  apple_rtkit_boot(), иначе wake(). Для диагностики — dyndbg для rtkit.c.
- smp-pmp3, попытка 5 (cold boot + dyndbg rtkit): HELLO (ver 12) → EPMAP: системные 0,1,2,3,4,7 + 0x20 → запуск
  системных → буферы 0x4000, 0x60000, EP07 (2), 0x2000 → «waiting for IOP power state ACK» → тишина → -62.
  Патч `rtkit_pwr_on_fallback.py`: при таймауте ACK отправить SET_IOP_PWR_STATE ON и ждать ещё 5 с (лог результата).
- smp-pmp3, попытка 6: и явный SET_IOP_PWR_STATE ON не дал ACK (state 0x0, -62). Разбор RTBuddy (macOS):
  эндпоинты — 0 Management, 1 Crashlog, 2 Syslog, 4 IOReporting, **7 CoreAnalytics**, 8 OSLog, 0xd Entropy, Kdebug,
  TraceKit. CoreAnalytics: тип 55:54 (0/1 запрос буфера, 2 событие), единица 53:52 (1 = 4K, 2 = 1M, 3 = 2M), число
  51:44, IOVA 43:0; ответ на буфер 1<<54 | unit<<52 | count<<44 | IOVA, на событие 3<<54 | (msg & 0xffff00000000).
  Linux отвечал в общем формате (тип 1 в бите 52) — PMP читал это как новый запрос и ждал. Патч
  `rtkit_ep7_coreanalytics.py`.
- smp-pmp3, попытка 7 (CoreAnalytics-ответ): **PMP загрузился** — «IOP power state 0x0 -> 0x20», «AP power state
  0x0 -> 0x20», syslog (16×0x80). Затем драйвер: GET_IOVA_TABLE/MALLOC/SET_BUF/REGISTER_IOREG; запрошены tunables
  `afc-turbo-enable` и `pm-ptd-ranges` («unknown property»), после второго — краш PMP: data abort (ESR 0x96000004,
  FAR 0x30010e50a8, PC 0x101f3fc). В ADT нуба: pm-ptd-ranges = номера PTD 1..14 (+0x28), ptd-range — описания
  (PMP-STATUS, DVFS-STATE, PMPTOOL, PMS-PMGR-PKT…).
- Tunables: `kernel/gen_pmp_tunables.py` генерирует build/t6050-j714c-pmp-tunables.dtsi (152 свойства
  apple,tunable-<имя> из ADT iop-pmp0-nub, без name/phandle/compatible/uuid/region/segment) — только локально
  (значения из ADT этого Mac); DTS делает #include. Перед сборкой DTB запускать генератор.
- smp-pmp3, попытка 8 (tunables из ADT): **PMP полностью работает** — «RTKit: syslog message: io.cpp:54: PMP
  started», краша нет. Не найдены в ADT (необязательные, PMP продолжает): fast-die-ctrl-loop, ane-lnk0/1-af-bw-*,
  ane-af-bw-dvfs-filter, ane-dcs-bw-dvfs-filter, afi-sld-bw-threshold/enable.
  Старт cpu14/cpu1 при работающем PMP — **0 ядер**, статус +0x18 = 3. Вывод: PMP запуск ядер не блокировал.
  Итог работы: в Linux на t6050 впервые поднят PMP (Asahi pmp.rs + патчи RTKit: EP7 CoreAnalytics, cold boot,
  ON-запрос; DT pmp/dart/mbox; tunables из ADT).
- Продолжение SMP (25.10): публичные форки m1n1 (omacom/m1n1 PR #6) — на T8140 вторичные ядра стартуют при
  RVBAR на старом stage1 («RVBAR relay»), T8142/T8152 — «chip-specific paths», по T6050 ничего. Перепроверено:
  RegGroup 8 = (RegMap 0, 0x35000+0x53000 = 0x88000). Новая гипотеза по зависаниям: блоки CPU/ACC требуют 64-битного
  доступа (как CPM). Проба `smp-impl64`: 64-бит дамп cpu-impl +0x80..+0x400 (cpu0/cpu1/cpu14) с разницей и ACC
  кластеров 0/2 (+0..+0x200); полный дамп в /root/impl64.txt.
- smp-impl64: 64-битное чтение cpu-impl с +0x80 тоже вешает шину (дыра с +0x90 от ширины не зависит).
- SPTM: sptm_register_cpu(MPIDR) лишь отображает cpu-impl/acc/cpm-impl в свою VA (per-CPU +0x1648/+0x1650/
  +0x1658); указатель на cpu-impl больше нигде не читается; CPM читается только для своего ядра (64-бит +0x18,
  бит 36 — состояние). SPTM ядра не запускает и их регистры не пишет.
- Итог исследования (25.10): запуск в macOS = AppleARMCPU::startCPU → enable_core → configMiscCores → PMGR
  +0x88000 (+0x4 бит ядра, +0x8+4·кластер бит в кластере). iBoot raw-режима готовит кластеры и RVBAR так же.
  Исключены: m1n1, ADT, IPI/SEV, CoreSight, ACC restore, PMP (полностью поднят), записи регистров ядра.
  Ядра не выходят из сброса (статус cpu-impl +0x18 = 3). Следующий источник данных — трассировка MMIO при загрузке
  macOS (гипервизор m1n1; на t6050 он пока не умеет «CPUSTART») или ответ разработчиков, запустивших M4/M5.

### SMP: трассировка macOS под гипервизором m1n1 — оценка (2026-10-25)

Не делаем, причины:
- Гость получает вторичное ядро только через `hv_start_secondary` → `smp_call4`, то есть ядро
  хозяина m1n1 должно уже работать. На t6050 m1n1 сам ядра не стартует, поэтому macOS под hv
  тоже будет одноядерной. Сквозная запись в CPUSTART ничего не даст: гипервизор работает в том же
  raw-режиме iBoot, где ядра не стартуют и у Linux.
- Значит, трасса покажет ту же последовательность XNU, которую мы уже разобрали по дизассемблеру
  (`enable_core` → `configMiscCores` → `1<<core` в слово кластера). Рабочий путь (обычная загрузка
  iBoot → SPTM/TXM/Exclaves) под hv не наблюдается.
- hv на t6050 не готов: при попытке 1 хозяин упал после `usb_dwc3_shutdown`; в таблице CPUSTART нет
  0x6050. Эмуляция SPTM рассчитана на старые SoC, а macOS 27 на M5 требует Exclaves (cL4/ExclaveOS),
  которые hv не поднимает.
- Нужные образы есть локально: kernelcache и sptm в `work/kc`, TXM в Preboot `restore/Firmware/txm.macosx.release.im4p`.

### SMP: журнал загрузки macOS 27 (2026-10-25)

Отдельная macOS 26 не нужна: на основной macOS 27 SIP выключен, и `/usr/bin/log show --start <время загрузки>
--predicate 'process == "kernel"' --info --debug` отдаёт ядерный журнал с первой секунды (~88 тыс. строк,
локально в `work/info/macos27-boot-kernel.log`, в git не идёт).
- Порядок: `ApplePMGR: Starting AppleT6050PMGR` (+6.73 с) → … → `Started AppleT6050PMGR` (+6.79 с) → сразу
  `cpu_start() cpu: 0..17`, `arm_cpu_init(): cpu N online` через **10–30 мкс** после запроса. PMP (`RTBuddy(PMP0)`)
  стартует позже (+6.83 с) → для старта ядер не нужен (подтверждено). Ядро выходит из сброса мгновенно: никаких
  рукопожатий с прошивкой, только запись в PMGR. Значит, в обычной загрузке ядра к этому моменту уже готовы.
- `AppleSoCIO::start` отображает ACCE 0x210f00000 и ACCP 0x211f00000 (у нас чтение там вешает шину).
- Подробнее через boot-args нельзя: в /chosen `debug-enabled = 0` (production), `allowed-boot-args =
  trace,trace_wake,kperf,-x,-v,trm_enabled,trace_typefilter,nox86exec`. `ApplePMGR::isDebugAllowed` =
  `PE_i_can_has_debugger` → 0, поэтому `pmgr-debug`, `pmgr-trace`, `pmgr-debug-devices` игнорируются.
  `-v` показывает те же строки на экране; `trace` (kdebug) даёт события, но не записи в регистры.

### SMP: что делают iBoot и SPTM с ядрами до XNU (2026-10-25)

- iBoot: передача управления в mBoot-18000 (0x41a00..0x41d50) и iBoot-20457 (0x3fd10..0x3ff50) практически
  одинакова и не зависит от того, SPTM это или свой ядро: пишет 1 в `0x21{0,1,2}e80000`, ставит RVBAR
  (0x18a1e8 / 0x18b470), затем 1 в AON `0x288335200..228` (кроме +0x20c). Строка `state`/`running` — только для
  cpu0, «waiting» берётся из шаблона ADT. Отдельной подготовки ядер для обычной загрузки нет.
- SPTM: `sptm_register_cpu` сохраняет в структуру CPU адреса cpu/acc/cpm-impl-reg (+0x1630..+0x1658). Используется
  только CPM, и только на чтение: +0x8/+0x10/+0x18 (бит 36 — PIO/LLC-ошибка) и +0x48. impl и ACC SPTM не трогает.
  Записей, готовящих ядра, нет.
- Вывод: до XNU обычная загрузка ничего не делает с ядрами иначе, чем raw-режим.
- Не проверено: `cpu-impl +0x100` — регистр состояния ядра (m1n1 ждёт `& 0xff == 0` при остановке, его гипервизор
  прячет этот байт от macOS у незапущенных ядер). smp-impl64 до него не дошёл (завис на +0x90). Опыт `smp-try12`:
  чтение по одному 64-битному слову у cpu1/cpu0/cpu14/cpu17, затем старт cpu1 и повторное чтение.
- **smp-try12 (12:45): ядро просыпается.** `cpu-impl +0x100` (состояние ядра): cpu0 (работает) `0080802aef201102`,
  ждущие cpu1 `118040000000d800`, cpu14 `22804…d800`, cpu17 `55804…d800` (старший байт = № ядра в кластере ×0x11,
  младший 0x00 = остановлено); `+0x108` = 0xd у cpu0 и cpu1. После старта cpu1 последовательностью macOS
  (+0x4 W1C бит 1 → 0x3fffc, +0x8 = 2) состояние cpu1 = **`118080caef20d102`**: младший байт 0x02, как у cpu0,
  средние поля почти как у cpu0. Старт работает, ядро выходит из сброса, но **до заглушки не доходит**
  (0 ядер, +0x18 = 3). Значит, проблема после выхода из сброса: где ядро исполняет код (или на чём падает).
  Опыт `smp-try13`: различия cpu-impl +0x00..+0x8c/+0x100 до и после старта у cpu1/cpu6/cpu12, SEV.
- boot-args macOS `pmgr-debug=… pmgr-trace=1 -v` приняты ядром (`kern.bootargs`), но вывода ApplePMGR не добавили:
  `isDebugAllowed` = 0 на серийном Mac (как и ожидалось).
- smp-try13, попытка 1 (12:55): **зависание** на первом блочном 32-битном чтении cpu-impl cpu1 (+0x00..+0x8c одним
  запросом). 64-битные чтения +0x0 у cpu1/cpu6/cpu12 прошли (RVBAR `0010010004…c001`, `0110…`, `0210…` — старший байт
  = кластер). В smp-impl (до правки m1n1, когда stage2 ещё трогал ядра) те же 32-битные чтения работали. Похоже,
  у ждущих ядер cpu-impl теперь доступен только 64-битно (как CPM). Попытка 2: только одиночные 64-битные чтения.
- Журнал macOS с `pmgr-debug=… -v` (загрузка 12:57) против обычной: сообщения ApplePMGR/AppleT6050PMGR/CLPC/PPM
  одинаковые, новых нет. `-v` выводит на экран тот же буфер сообщений ядра (`dmesg`), что попадает в журнал.
- Сравнение полных журналов ядра (по просьбе пользователя — целиком, а не первые минуты): без флагов загрузки
  11:26 (43 мин) и 12:09 (12 мин), с `pmgr-debug=… pmgr-trace=1 -v` — 12:21 (14 мин), 12:35/12:37, 12:57.
  Шаблоны сообщений (числа/адреса нормализованы): ApplePMGR 2/2, AppleTNCLPC 3/3, ApplePassthroughPPM 17/17,
  AppleARMPlatform 35/35 — **полностью одинаковые**, AppleT6050PMGR не пишет вообще. Различия только у шумных
  источников (AppleSPMIPMU — значения RTC, Sandbox, DCP — внешний дисплей, ANE). Флаги PMGR ничего не включили.
- smp-try13, попытка 2 (13:05, только 64-битные чтения): без зависаний. Стартовали cpu1 (кл. 0), cpu6 (кл. 1),
  cpu12 (кл. 2). Изменился **только** `+0x100`: cpu1 `118040000000d800 → 118080caef20d102`, cpu6 и cpu12
  `008040000000d800 → 0080804aef205102` (cpu0: `0080802aef201102`). `+0x00..+0x88`, `+0x108` (в т.ч. +0x18 = 3)
  не изменились. Заглушку не выполнило ни одно ядро (и после SEV). +0x4: 0x3fffc → 0x3ffbc → 0x3efbc.
  Вывод: старт работает во всех кластерах, ядра в состоянии «работает» (младший байт 0x02, как XNU
  `CPU_PIO_CPU_STS` cpuRunSt), но наш код по RVBAR либо не исполняется, либо его записи в память не видны.
- Ядро: j714c-smp получил `poke OFF VAL` / `peek OFF [N]` для страницы заглушки (коммит 1a5f3ccda в дереве VM).
  Опыт `smp-try14`: разный код по RVBAR без записей в память — cpu1 `b .`, cpu6 `wfi; b .-4`, cpu12 `wfe; b .-4`;
  если состояние ядра зависит от кода, ядра исполняют наш код.
- smp-try14 (13:15): по RVBAR `b .` (cpu1), `wfi; b .-4` (cpu6), `wfe; b .-4` (cpu12) — состояние `+0x100` после
  пробуждения одинаковое для всех вариантов (cpu1 `118080caef20d102`, cpu6/cpu12 `0080804aef205102`), SEV ничего не
  меняет. Либо ядра не исполняют код по RVBAR, либо простой WFI лишь гасит такт (неоднозначно).
- Опыт `smp-try15`: код по RVBAR пишет в MMIO (W1C-маска 0x280688004, бит 17 = cpu17), без DRAM и кешей.
  Если бит 17 погаснет после пробуждения cpu1/cpu6 — ядра исполняют наш код.
- **smp-try15 (13:25): разбуженные ядра код по RVBAR не исполняют.** Код-метка (запись 1<<17 в W1C-маску
  0x280688004) не сработал: маска 0x3fffc после cpu1, 0x3ffbc после cpu6 — бит 17 на месте. Ядра включаются
  (cpuRunSt 0x02), но до вектора сброса не доходят.
- iBoot 0x48428: таблица 0x391fc0 (6 блоков 0x2a0020000, 0x2a8020000, 0x380020000, 0x388020000, 0x416020000,
  0x486020000, шаг кристалла 1<<38) — по флагам пишет 1 в +0x14 и +0x0. К ядрам не относится.
- Опыт `smp-try16`: `cpu-impl +0x18` (3 у ждущих, 0 у cpu0) писали только 32-битно (smp-try6), а ждущие ядра
  принимают только 64-битные обращения. Теперь 64-битная запись 0 до (cpu6) и после (cpu12) пробуждения + метка.
- smp-try16 (13:35): `cpu-impl +0x18` **пишется 64-битно** (3 → 0 у cpu6 и cpu12), но ядра код по RVBAR всё равно не
  исполняют (маска 0x3ffbe / 0x3efbe, бит 17 на месте). +0x18 — не причина.
- XNU: запись 0xc5acce55 в CoreSight +0xfb0 перед стартом — только если `effective-production-status-ap` = 0
  (инженерные образцы). На серийном Mac XNU стартует ядро одной записью в PMGR.
- `+0x100` разбуженных ядер против работающего cpu0: если отбросить биты, зависящие от номера ядра, отличие —
  **биты 14 и 38** (установлены у разбуженных и ждущих ядер, сброшены у cpu0). Похоже на флаг удержания ядра.
- Проба `smp-scan64` (только чтение, возобновляемая): 64-битный скан cpu-impl +0x90..+0x800 у cpu0 и cpu1,
  дыры помечаются автоматически после зависания (повторный запуск продолжает).
- smp-scan64, попытка 1: зависание на +0x98 (тоже дыра), и запись прогресса на диск (`sync`) после
  принудительной перезагрузки не сохраняется (вероятно, теряется кеш NVMe) — возобновление по файлу не работает.
  Сканер переделан: `smp-scan64 [START] [END]`, по умолчанию с +0x100 (+0x90..+0xff пропускаем), находки сразу на экран.
- smp-scan64 (cpu0 + ждущий cpu1, 64 бит): `+0x100` различается (состояние), `+0x108` = 0xd у обоих, `+0x110` = 0,
  `+0x118` = `0425289c86282134` у обоих; **дыры** (зависание): +0x90, +0x98, +0x120, +0x128.
  Безопасно найти дыры заранее нельзя: чтение дыры останавливает единственное работающее ядро, таймаута нет.
  Гипотеза: дыры — неподанные питанием банки ждущего ядра. Режимы сканера: `cpu0` (только работающее ядро),
  `wake` (сначала разбудить cpu1).
- smp-scan64 cpu0 (13:55): у работающего cpu0 **`+0x90` = `0000040028004000`** читается; `+0x98` вешает и cpu0 —
  настоящая дыра. Значит, зависание на `+0x90` раньше давал ждущий cpu1: часть регистров ждущего ядра недоступна.
  В значении cpu0 биты 14 и 42 (бит 14 — тот же, что отличает состояние `+0x100` работающего ядра от ждущих;
  бит 42 iBoot ставит в 0x2100f8100/8108). Следующий шаг: `smp-scan64 0x90 0x98 wake` — читается ли `+0x90` у
  разбуженного cpu1.
- smp-scan64 `0x90 0x98 wake` (14:00): после пробуждения `+0x90` у cpu1 **читается** и равен cpu0
  (`0000040028004000`). Пробуждение подаёт питание на банки регистров ядра — ядро «живое», но код по RVBAR не
  исполняет. Сканер: встроенный список настоящих дыр (+0x98, +0x120, +0x128) и 4-й аргумент для новых.
- smp-scan64 `0x90 800 wake` (14:10, граница 0x320): у разбуженного cpu1 **все** регистры +0x90..+0x118 равны cpu0,
  кроме `+0x100`. Ненулевые: +0x90 `0000040028004000`, +0xa0 `1004000`, +0xa8 `04210c3000240000`, +0xc8 `100010`,
  +0xd0 `167ff9080400a4c0`, +0xe0 `002a000000002008`, +0xe8 `001810101e002000`, +0xf0 `8`, +0x108 `d`,
  +0x118 `0425289c86282134`. Читаются +0xa0..+0xf8, +0x110; дыры: +0x98, +0x140 (+0x120/+0x128 — пропущены).
- Опыт `smp-wakeall`: разбудить все 17 ядер и сравнить безопасные регистры каждого с cpu0.
- smp-wakeall (14:20): разбужены все 17 ядер (маска 0x3fffe → 0). Отличия от cpu0 в безопасных регистрах:
  +0x0 (только байт кластера), **+0x18 = 3** у всех, +0x100 (состояние: кл. 0 `XX80 80ca ef20 d102`, кл. 1/2
  `XX80 804a ef20 5102`), у P-кластера ещё +0xa0 `8000000001004000` и +0xd0 `167ff908040084c0` (тип кластера).
  В регистрах ядра больше различий нет → искать в регистрах кластера (CPM, ACC). Проба `smp-scanreg BASE`.
- smp-scanreg CPM кластера 0 (0x210e40000, 64 бит): +0x20 `0082cfb06701e311`, +0x28 `0069a0434d218818`,
  +0x40 `381c01d4380002b5`, +0x48 `8d48e9f92d20c61c`, +0x50 `8558050381919181`, +0x58 `000e000000000020`,
  +0x60 `1800`; **дыра +0x68**. (Опечатка в базе 0x210e4070 → отказ allow list; скрипт теперь сразу останавливается.)
- Ускорение цикла: `setup-shell` (на ESP) пишет `/etc/profile.d/j714c.sh` — при входе ESP монтируется сам,
  короткие команды `j NAME`, `cpm C [START] [HOLES]`, `acc C ...`, `sr`, `rq`, `r32`, `esprw/espro`, `jhelp`.
  Рекомендовано сделать том с m1n1 загрузочным по умолчанию (после зависания — сразу в Linux).
- CPM кластера 0 (0x210e40000), 64 бит, итог: дыры +0x68, +0x80..+0x98, +0x180..+0x198 (и, вероятно, после +0x3b8).
  Ненулевые: +0x100 `0313026601a60108`, +0x108 `f1300`, +0x110 `8703cfe00041f147`, +0x118 `baa`,
  +0x120 `002e10dfaaa30e2e`, +0x128 `0000ff10073b0e00`, +0x130 `60`, +0x138 `000044b2d1292118`, +0x148 `000500005df00000`,
  +0x1a0 `12ffc`, +0x1b0 `5a99a800`, +0x1b8 `a5665300`, +0x1c8 `0000028af05da346`, +0x1d0 `000018000790000a`, +0x1f8 `1`,
  +0x210 `50000c00001a2885`, +0x218 `1`, +0x220 `8000023508887004`, **+0x228 `0000000284250000` (адрес MMIO рядом с PMP;
  iBoot при передаче управления работает с 0x284240000)**, +0x230 `5`, +0x238 `0000140800020040`, +0x240 `c000003740051461`,
  +0x248..+0x260 счётчики `000014a…`, +0x268 `40`, +0x270 `00000941cc520c20`, +0x278 `00000b5250731460`, +0x280 `10001900000`,
  +0x288 `0313026601a60108` (= +0x100), +0x290 `00b8008f0062003d`, +0x298 `2`, +0x2a8 `ffffc0cf04`, +0x2b0 `9ac90aaa80`,
  +0x2b8/+0x2f8 `2701012d01010301`, +0x2c0/+0x300 `004e02022f030303`, +0x2c8 `398490ac1491590e`, +0x2d8 `0143014301200120`,
  +0x2e0 `0433039904330399`, +0x2e8 `00fb00d700fb00d7`, +0x2f0 `56000fc`, +0x308 `0809000000000003`, +0x310 `1`,
  +0x318 `113000a`, +0x320 `8`, +0x328 `1000000000000077`, +0x340 `c000000a`, +0x348 `dd0000`, +0x350 `03ff0fff3fff0007`,
  +0x358 `001f003f007f00ff`, +0x368 `88543210`, +0x370 `000300030007000f`, +0x378 `0003000300030003`, +0x380 `3e2f9176000`,
  +0x390 `c00000000`, +0x398 `0000c00000000000`, +0x3b8 `1000100`. Явной маски «cpu0 есть, cpu1..5 нет» не видно.
  Следующее: CPM кластера 1 с теми же дырами (сравнить), ACC кластера 0.
- CPM кластера 1 (0x211e40000), весь 0..0x400 без зависаний (дыры 68, 80..98, 180..198 пропущены заранее):
  совпадает с кластером 0 почти везде. Отличия/новое: **+0x8 `202`, +0x10 `1a83000211e403c8`, +0x18 `14000000007`**
  (похоже на журнал ошибки шины: статус / адрес 0x211e403c8 = CPM1+0x3c8 / инфо; у кл. 0 нули),
  +0x78 `00b8008f0062003d`, +0xa0 `0004040014202400`, +0xa8 `8000040000800010`, **+0xb8/+0xc0/+0xc8 = 0x284250000**,
  +0xd0 `773`, +0xd8 `8000fe005df05200`, +0xe8 `40000`, +0xf8 `0008000000000000` (у кластера 0 диапазон +0x70..+0xf8 не читан),
  +0x2d0 `0566056604cd04cd`, +0x2f0 `12000fc` (кл.0 `56000fc`), +0x308 `…02` (кл.0 `…03`), +0x318 `640000`
  (кл.0 `113000a`), +0x348 `2700000` (кл.0 `dd0000`), +0x380 счётчик.
  Следующее: CPM кластера 0 +0x70..+0xf8 (`sr 0x210e40000 0x70 0x100 80,88,90,98`).
- CPM кластера 0 +0x70..+0xf8 (14:50): **полностью равен кластеру 1** (+0x78, +0xa0, +0xa8, 3× 0x284250000, +0xd0 773,
  +0xd8, +0xe8, +0xf8). CPM обоих кластеров одинаковы, кроме журнала ошибки (+0x8..+0x18 у кл.1) и нескольких
  настроек (+0x2f0, +0x308, +0x318, +0x348). **Маски ядер в CPM нет.**
- 0x284250000 по ADT — общий блок: `mcc` reg[3], `pmgr-error-handler` reg[6], `pmp0` reg[3]
  (0x284240000: `mcc` reg[2], `pmgr` reg[7], `ane0` reg[3]). Похоже на путь отчётов об ошибках/событиях, не на
  управление ядрами (PMP в macOS стартует после ядер).
- Ядро в этой загрузке: 7.1.13-ga0f33c8ad51c-dirty (сборка с poke/peek до коммита 1a5f3ccda).
- `acc 0` (15:00): зависание на самом первом чтении — проверочное 64-битное чтение 0x210f00000 (+0x0) в начале
  smp-scanreg, до вывода заголовка. **ACC недоступен и при 64-битном чтении** (как и при 32-битном).

### SMP: итог серии опытов со сканированием (2026-10-25)

- Старт по последовательности macOS работает: ядра всех трёх кластеров просыпаются (cpuRunSt 0x02, банки
  регистров ядра получают питание), но **код по RVBAR не исполняют** (метка в MMIO не срабатывает).
- Все читаемые регистры просмотрены: cpu-impl разбуженных ядер = cpu0, кроме `+0x18` (3; обнуление не помогает)
  и состояния `+0x100` (биты 14 и 38); CPM кластеров 0 и 1 одинаковы, маски ядер нет; ACC и CoreSight закрыты.
- Вывод: то, что держит ядра, вне доступных из Linux регистров (ACC, закрытые блоки) или задаётся до Linux
  (iBoot/SPTM в обычной загрузке — по разбору кода разницы не видно). Дальнейшее сканирование вслепую
  малоэффективно. SMP — на паузу до новых данных (например, публикаций Asahi/m5-azahi по t6050).

### SMP: публичные данные по M5 (2026-10-25, после серии сканов)

- **Asahi, m1n1 PR #610** (Yureka, «Initial support for T6050/T6051», влит 10.07.2026): «Currently, smp secondaries
  startup is not functional: The cores turn on (as can be seen in pmgr), but never start executing our code».
  T6050 = M5 Pro (Sotra), T6051 = M5 Max (Sotra C); ядра M-core (MPIDR 0x80040X0Y) и P-core. Тот же симптом, что у нас.
- **betizzel/omarchy-m5** (M5 Pro, J714s, `docs/smp-t6050-findings.md`): те же измерения, что у нас (маска 0x3fffe,
  `+0x100` `…caef20d102` / `…4aef205102`, RVBAR заблокирован). Дополнительно: **RVBAR_EL2 (sysreg) на boot-ядре =
  0x1fc08c000 — SRAM LLB** (чтение вешает шину); у iBoot есть «secondary-only» окно CTRR_C у верхней границы
  данных ядра с «WFI sled» (12288 × `wfi`); перепись sled, IPI — без результата; сторожевой таймер WD1 после
  release не срабатывает. Вывод автора: вход сброса вторичных ядер — через SRAM/SPTM; в raw-пути (m1n1 `--raw`)
  iBoot не грузит SPTM, и ядра до m1n1 не доходят. Путь вперёд — «XNU-shim»: грузиться по пути kernelcache
  (iBoot грузит SPTM/TXM), шим выдаёт себя за XNU, регистрирует ядра в SPTM (`sptm_register_cpu`) и передаёт
  управление Linux.
- **Asahi m1n1 PR #695 «SPTM, part 1»** (Sven Peter, влит 11.10.2026): эмуляция IMPDEF-регистров, чтобы SPTM мог
  работать под гипервизором m1n1 (M4+). Работа по SPTM у Asahi идёт.
- Вывод: мы ничего не упустили — это общий барьер M5 (у Asahi тоже не решён). Решение лежит через SPTM.

### SMP: разведка C (2026-10-25)

- Ядро: j714c-smp `sysreg` (чтение RVBAR_EL2, CTRR/CTXR EL1/EL2/EL12/ACC по одному; коммит 8d5eff1a4) и ctl
  `fill PA LEN` / `rphys PA N` (NOP-дорожка + MMIO-метка в резервной области; коммит 46a2e7001). boot.bin обновлён.
- **SPTM, вход вторичного ядра (статический разбор):** Mach-O entry = `0x…bc388` (`__start`, холодный старт
  boot-ядра, аргумент x0 от iBoot). iBoot ставит RVBAR = `entry & 0x3fffffff800` = `0x…bc000`, а там одна
  инструкция `b 0x…bf408` — вход вторичного ядра (`mov x27, xzr`; `0x…bf400` — второй вход `mov x27, x0`, на него
  ведёт `0x…b42c4`). Дальше: MPIDR & 0xffff → поиск в таблице ядер (флаг +0, phys id +0x1620 — их заполняет
  `sptm_register_cpu`), иначе переход на ошибку. **Вывод: в macOS вторичное ядро тоже стартует с RVBAR+0**
  (механизм как на M1–M4); отличие — RVBAR лежит внутри кода SPTM, закрытого окнами CTRR/CTXR.
- Гипотеза: на M5 вторичное ядро исполняет только внутри окон CTRR_C/CTXR (у M4 CTXR нет → там SMP работает);
  в raw-пути iBoot кладёт в окно WFI-дорожку, а RVBAR (база m1n1) вне окна → ядро не может выполнить и первую
  инструкцию. Проверки: `smp-sysregs` (значения окон), `smp-try17` (окно CTRR_C → NOP-дорожка + метка, пробуждение).
- **smp-sysregs (17:40):** RVBAR_EL2 = `0x1fc08c000` (SRAM, как у omarchy). CTRR_A [0x1000000c000, 0x1000030b000) locked;
  CTRR_C (EL1/EL2) [0x100052cc000, 0x100052d7000), CTRR_C_CTL_EL1 = 0 на boot-ядре; CTXR_A [0x100052cc000, 0x100052cf000),
  CTXR_B [0x100052d0000, 0x100052d3000), CTXR_C [0x100052d4000, 0x100052d7000), **CTXR_D [0x10004688000, 0x100047a3000)**,
  CTXR_*_CTL_EL1 = 0 (у boot-ядра окна выключены). ACC-копии (кластерные; в таблице сдвинуты на один регистр
  относительно имён m1n1): CTRR_C locked+enabled, CTXR A..D те же окна, CTL `c0000000aa02aa` (A..C) и
  `c0000000aa0199` (D) — locked + enabled. Все 50 регистров читаются (без TRAPPED).
- **RVBAR (cpu-impl) = 0x100047a4000 — ровно на страницу выше конца CTXR_D.** Вывод: вторичное ядро получает при
  сбросе окна исполнения из ACC и не может исполнить код по RVBAR (вне окон) — объясняет все наблюдения.
- smp-try17 (17:45): окно CTRR_C (до заливки — случайные данные, не WFI) залито NOP-дорожкой + меткой; cpu1, cpu6
  разбужены — метка не сработала (ожидаемо: ядро стартует с RVBAR вне окна и до окна не доходит).
- Следующее: `smp-dump18` — выгрузка окон CTXR_D (1.1 МиБ, «iBoot runtime») и CTRR_C на ESP для разбора.
- **smp-dump18 (18:00, дамп на флешке, локально `work/kc/smp/`, в git не идёт — там ADT с серийниками):**
  в этой загрузке RVBAR 0x10004bbc000, CTXR_D [0x10004aa0000, 0x10004bbb000), CTRR_C [0x100056e4000, 0x100056ef000).
  Содержимое: CTXR_D = **ADT** (0x10004aa0000..~0x10004b582d1) + с 0x10004b5c000 структурированные данные
  с 24-байтными записями (похоже на trust cache); CTRR_C = 44 КиБ случайных данных (энтропия 7.97) — не WFI-дорожка
  и не код. **Кода в окнах нет** → окна CTXR/CTRR_C на t6050 защищают данные (ADT, trust cache, ключевой материал),
  а не задают, где вторичное ядро может исполнять. Гипотеза «исполнение только в окнах» **опровергнута**;
  RVBAR сразу за CTXR_D — следствие раскладки (ADT → trust cache → образ m1n1).
- Итог разведки C: вход вторичного ядра — RVBAR+0 (и в macOS), окна — не причина. Что именно не даёт
  ядру исполнять код в raw-пути, из Linux не видно; остаётся путь через SPTM (kernelcache-путь) или ждать Asahi.

### SPTM probe (Codex-образ) — попытка установки (2026-10-26)

- `kmutil configure-boot -c m1n1-t6050-sptm-smp-probe.bootkc.macho -v "/Volumes/TEST MACOS"` (без --raw) в 1TR:
  **отклонён до установки**: `Fileset Error: Invalid Mach-O boot properties. Failed to find __PRELINK_INFO segment`.
  Система цела, stage1 не тронут (восстановление не требовалось, просто reboot). Рабочий stage1 забэкаплен в
  `work/boot-backup/m1n1-stage1-cfg.bin` (= build/ и TEST MACOS - Data, sha256 4e7aede9…).
- Вывод: ручная упаковка BootKC (`pack_bootkc.py`) не проходит проверку kmutil — нет `__PRELINK_INFO` (и, вероятно,
  prelink-словаря). Это первый из нескольких барьеров (далее — приём iBoot, потом угаданный ABI SPTM).
- Правка упаковки: исходного m1n1-fileset (вход pack_bootkc.py) локально нет, поэтому `__PRELINK_INFO` допиши в
  готовый образ скриптом `work/sptm-probe/add_prelink_info.py` (сегмент + секция __info с минимальным XML-plist:
  KMBuildVersion, ManagerVersion=1, OSPrelinkInfoContainsUUIDs=false, _PrelinkInfoDictionary=[]). Результат
  `work/sptm-probe/probe-v2.macho` (otool разбирает, plist парсится, entry в __TEXT_BOOT_EXEC, fileset
  com.apple.kernel на месте). Выложен на TEST MACOS - Data как `m1n1-t6050-sptm-smp-probe-v2.macho`.
  Это снимает только первую проверку kmutil (отсутствие __PRELINK_INFO); следующая ошибка, если будет, покажет
  недостающее свойство. kmutil мы запустить сами не можем — проверка только в 1TR.
- probe-v2 (с __PRELINK_INFO) в 1TR: **первую проверку прошёл**, новая ошибка kmutil:
  `Arithmetic Error: arithmetic overflow detected subtracting FilesetOffset(98304=0x18000) from
  FilesetOffset(65536=0x10000)` — это fileoff `__TEXT_EXEC` и `__TEXT_BOOT_EXEC`.
- Причина (сверка с настоящим kernelcache): у настоящего ядра `__TEXT_BOOT_EXEC` **выше** `__TEXT_EXEC`
  (vm 0x…c460000 > 0x…8b28000, fileoff 88457216 > 28459008); kmutil считает boot−text, ожидая >0. У нас
  наоборот: boot ниже (vm 0x7014000, fo 0x10000), text выше (0x701c000, 0x18000) → переполнение.
  m1n1 линкует стартовый код/векторы в НИЗ области кода, поэтому pack_bootkc отрезает первую страницу как
  boot-exec и она оказывается ниже. **Post-processing не поможет** (код слинкован под свои адреса).
- Спецификация исправления (для сборочной сессии): (1) добавить `__PRELINK_INFO` (см. add_prelink_info.py);
  (2) пересобрать m1n1 так, чтобы boot-exec-сегмент (reset vectors/entry) линковался ВЫШЕ `__TEXT_EXEC`
  (правка linker-скрипта m1n1), и переразложить fileset соответственно. Дальше ещё барьеры: приём iBoot,
  угаданный ABI SPTM (0,0xf / 0,0x12).

### SMP: проверка гипотезы «изоляции» (2026-10-28)

- Присланная сводка (Isolation Clamp, бит 14, «SPTM снимает изоляцию рукопожатием») — гипотеза, не факт.
  Проверено нами: ядро просыпается (+0x100 → 0x02), банки регистров питаются, код по RVBAR не исполняется
  (MMIO-метка), отличия от cpu0 — +0x18 = 3 и биты 14/38 в +0x100. Не подтверждено: смысл бита 14. Неверно:
  PR #610 — Yureka (влил Sven Peter), не Гектор Мартин. Логическая проблема: в macOS вторичное ядро сразу
  исполняет код SPTM по RVBAR (`b 0x…bf408`), значит, «рукопожатием» со стороны самого ядра его отпустить не
  могут — разница между raw и обычной загрузкой в состоянии, заданном ДО пуска ядра.
- Опыт `smp-try19`: журнал ошибок шины CPM (+0x8/+0x10/+0x18) до и после пробуждения cpu1/cpu6. Адрес RVBAR в
  журнале → ядро пыталось исполнить по RVBAR и получило отказ; другой адрес → ядро идёт не туда; без
  изменений → ядро на шину не выходит.
- **Задержка 87 с при загрузке (фото 28.10):** `CPU1..17: failed to come online / failed in unknown state : 0x0`,
  по 5 с на ядро. Причина — boot.bin, поставленный на ESP сессией Gemini 28.10 10:40 (копия проекта
  `Documents/Gemini/Macos fix`): в DTS добавлены 17 узлов CPU (spin-table), а в её m1n1 (`kboot.c`) убрано
  удаление незапущенных ядер из дерева (`FDT: CPU N is not alive, disabling`). Плюс её m1n1: ассемблерный
  обработчик вторичного ядра в `start.S`, трамплин по RVBAR, ACC restore (CPM+0x40f8) для кластеров 1–2, запись
  +0x4 и +0x0 блока пуска. Результат тот же: ядра код не исполняют (трамплин по RVBAR не срабатывает) — новых
  данных нет, только задержка. Её boot.bin сохранён в `work/boot-backup/boot-gemini-20261028.bin`; наш
  (`kernel/build/m1n1-j714c.bin`, DTB с одним ядром, m1n1 с удалением ядер) возвращает загрузку без задержки.
- Не проверено: утверждение Gemini, что «настоящий» MMIO-блок ACC CTRR/CTXR — `0x21Xf80000` (скрипт
  smp-test19-acc в её копии).
- **smp-try19 (28.10):** журнал ошибок шины CPM0/CPM1 (+0x8/+0x10/+0x18) — нули до и после пробуждения cpu1/cpu6
  (и через 4 с). cpu6 state `0080804aefa05102` (раньше `…aef205102` — меняется поле в середине, похоже на счётчик).
  Вывод ограниченный: ошибок шины ядро не вызывает, но отказ защитного окна — это синхронное исключение внутри
  ядра, а не ошибка шины, в CPM он бы не попал. «Не выходит на шину» и «отказ на первой инструкции» снаружи не
  различить. Загрузка шла с boot.bin от Gemini (задержка ~87 с сохраняется).
- **Трасса запуска ядра в macOS (DTrace):** `kernel/macos/trace-cpustart.sh` — fbt по функциям ApplePMGR/
  AppleT6050PMGR + `cpuctl offline/online N`. Первый запуск: `cpuctl: processor_exit(1) failed` — XNU запрещает
  выключать ядра из userspace без boot-arg **`processor_exit=1`** (TUNABLE `enable_processor_exit`, строка есть в
  ядре 27.2). Записались только смены частот (124 тыс.: ACC +0xe20020 по кластерам, PMGR map 8 +0x10f80..0x10fa0,
  +0x113a8..b8, map 15/2c/37 +0x20) — это шум, в новой версии скрипта отфильтрован; dtrace сам завершается
  через 10 с.
- **Трасса 2 (boot-arg processor_exit=1):** `cpuctl offline/online 1` всё равно отказ. По исходникам XNU
  (`sched_processor_exit_user`): кроме `enable_processor_exit` (boot-arg `processor_exit`) отказ, если ядро в
  `pcs_required_online_system` (строится из платформенной `ml_cpu_can_exit`) или его держит PMGR
  (`pcs_required_online_pmgr`, `sched_enable_acc_rail`). На T6050 ручной перезапуск ядра из userspace недоступен.
- Поймано: `ApplePMC::_enableClusterRail(on, 0x25f, 0)` — macOS сама включает/выключает питание кластера каждые
  1–3 с (5 вызовов за 10 с). Рядом нет ни `enableCPUCore`/`configMiscCores`, ни записей в регистры PMGR. Если
  fbt-пробы на эти функции действительно подключились, ядра возвращаются после питания кластера без видимой
  XNU-последовательности пуска — то есть ниже XNU (SPTM/железо). Проверить: `dtrace -l` по этим функциям.

### SMP: macOS 27.3 (2026-11-09)

- В заметках к macOS 27.3 (mBoot): «Fixed: Only a single core is available when you boot Linux or other third-party
  operating systems from a custom raw boot object on Mac computers with M5 Pro, M5 Max, and M5 Ultra» (182898702).
- TEST MACOS (26.7.1) удалён; macOS 27.3 (26C5035r) поставлена на новый том «macos 27 beta 3 for linux»
  (VG 8FE563E4-…, контейнер disk5), stage 1 m1n1 (`stage1-cfg.bin` на ESP) поставлен на него
  (`kernel/INSTALL_NEW_VOLUME_SMP.md`). Раздел Linux и ESP не изменились; в Linux теперь корень `nvme0n1p5`,
  ESP `nvme0n1p6` → автомонтаж в setup-shell по PARTUUID.
- Первая загрузка зависла: `boot.bin` на ESP был сборкой другой сессии (18 ядер в DT, spin-table + trampoline),
  сохранён как `boot-1028.bin`; возвращена одноядерная `boot-prev-1cpu.bin`.
- smp-try15: RVBAR = 0x10006130000 — новый iBoot кладёт stage 1 выше; вне резерва 0x10004000000..0x10006000000.
  Резерв `j714c-rvbar` расширен до 64 МиБ (0x10004000000..0x10008000000), DTB пересобран, boot.bin `f1ed165e`.
- smp-try15 с резервом 64 МиБ (RVBAR 0x10005ee8000): метка **не сработала** (0x3fffc / 0x3ffbc), хотя m1n1 показывает
  OS FW и System FW = mBoot-20457.60.65.0.1 (исправление 27.3 на месте). Двойной экран m1n1 — stage 1 + stage 2, норма.
- Опыт: stage 2 m1n1 снова сам стартует ядра на t6050 (`payload.c`), с линейной нумерацией бита в +0x4 (`smp.c`:
  `1 << cpu-id` на t605x). DT Linux — по-прежнему 1 ядро. boot.bin `b79bd580`; прежний — `boot-1cpu-64m.bin`.
  Смотреть на экране m1n1: «Starting CPU N … Started» или «Failed!».
- **Ядра стартуют (2026-11-09):** с mBoot 27.3 и линейным битом +0x4 m1n1 (stage 2) печатает «Starting CPU 1..5 (0:0:N)…
  Started.» (раньше — Failed!). `lscpu` в Linux = 1, т.к. в DT было одно ядро. smp-sysregs при новом iBoot:
  ACC_CTXR_*_CTL = `c000000000000000` (раньше `c0000000aa02aa` / `…aa0199`) — права окон сняты; окна сдвинулись
  (CTRR_C 0x10006c80000.., CTXR_D 0x10006000000..0x1000612f000).
- DT: 18 ядер (`cpu_m0..m11` @0x40000+, `cpu_p0..p5` @0x10200+, spin-table). m1n1 `kboot.c`: на t605x при несовпадении
  MPIDR в DT с тем, что сообщило ядро, reg исправляется (с выводом на экран), а не обрыв загрузки.
  boot.bin `bdf9ff3e`; прежние: `boot-m1n1smp-1cpu.bin` (m1n1 стартует ядра, DT 1 ядро), `boot-1cpu-64m.bin`.
- **Linux увидел 18 ядер (18 пингвинов)**, затем Oops: NULL-разыменование в `try_check_zero` (SRCU, kworker rcu_gp) —
  похоже на порчу регистров. `idle=nop` в ядре есть, а `arm64.nowfxt` (передаёт m1n1) — нет: `__delay()` спит в
  WFIT/WFET, а на M4+ WFI/WFIT теряют регистры. Патч `no_wfxt_delay.py` (коммит b148f67dd в VM): с `arm64.nowfxt`
  задержки без WFxT. boot.bin `79e900d3`; прежние: `boot-18cpu-wfxt.bin` (18 ядер, без фикса), `boot-m1n1smp-1cpu.bin`.
- **SMP РАБОТАЕТ (2026-11-09):** с boot.bin `79e900d3` — `lscpu`: CPU(s) 18, On-line 0-17; dmesg: «smp: Brought up 1 node,
  18 CPUs», «SMP: Total of 18 processors activated», без Oops. Условия: второй этап загрузчика из macOS 27.3
  (mBoot-20457.60.65), m1n1 stage 2 стартует ядра с линейным битом +0x4, DT с 18 ядрами (spin-table),
  `idle=nop` + `arm64.nowfxt` (патч ядра `no_wfxt_delay.py`).
- **Периферия (2026-11-09), boot.bin `c4a5c97f` (прошлый рабочий = `boot-smp18.bin`):**
  трекпад — reset-линии ADT function-afe-reset / stm-reset = SMC low GPIO 0x1c / 0x1d (предположение по
  байтам функции), прошивка из Preboot `restore/Firmware/J714c_Multitouch.im4p` → `kernel/tools/mtfw2hidf.py` →
  `work/fw/apple/tpmtfw-j714c.bin` (локально, на ESP `j714c/fw/`). Подсветка: ADT pwm0 = 0x505040000,
  PS-цепочка FPWM0 0x2809002a8 ← SIO …290 ← FAB8_SOC …288 ← FAB0_PIOGW 0x2806001d8 (`work/tools/pmgr_dev.py`).
  Проверка: `periph-check`, `periph-check tp`, `periph-check kbd 200`.
- **Wi-Fi:** apcie0 (`apcie,t6050`), под bridge0 узлы `centauri-control/alpha/beta` — это не Broadcom,
  драйвера в Linux нет. pcie-apple знает только t8103/t6020. Пока сеть — USB-адаптер (USB2 работает).
- **GPU:** `sgx` `gpu,t6050`, `gfx-asc` (iop,ascwrap-v6, RTKit). Драйвер asahi в дереве — до t602x (M2).
  Базовый шаг возможен: запуск gfx-asc RTKit (как PMP/MTP); рендеринг — нет.
- **Нагрев с 18 ядрами (2026-11-10):** причина — `idle=nop` (ядра в простое крутятся). На M4+ режим WFI в CYC_OVRD
  заблокирован, WFI теряет регистры. Патч `kernel/patches/wfi_save_idle.py` добавляет `idle=wfisave` (сохранить FP +
  регистры, WFI, восстановить — как `_deep_wfi_helper` в m1n1); m1n1 на t605x передаёт `idle=wfisave arm64.nowfxt`.
  boot.bin `9f8b2bc3`; прошлый (idle=nop, трекпад) = `boot-trackpad-nop.bin` `f51479a4`. Проверка: `idle-check`.
- **idle=wfisave работает (2026-11-10):** простой 4.8 Вт от батареи, 18×20 расчётов совпали, ошибок нет.
  Трекпад: magicmouse привязался, прошивка уходит, но сброс `0x40` → `err 0xe00002c2`, затем start timed out;
  MTP не запрашивал GPIO. boot.bin с параметром `mt_reset_mode` (patches/dchid_mt_reset_mode.py) + `tp-try`;
  прошлый = `boot-wfisave.bin` `9f8b2bc3`.
- **GPU (разведка этапа 1, 2026-11-28):** по ADT разобраны узлы G17 (`gpu,t6050`):
  - `sgx` (`0x2300000000` + `0x2300d00000`), **два** ASC (`gfx-asc` `0x2302600000` `GFX` и `gfx1-asc` `0x2302e00000` `GFX1`,
    оба `pre-loaded = 1`, `iop,ascwrap-v6`, `mapper-gfx-asc` + `sapt` `0x108d2e2c000`), kext `com.apple.AGXG17X` `362.5.1`.
  - PMGR: `0x266`/`0x267`/`0x268`/`0x291` — виртуальные домены (`flags=0x10`), реальные PS-регистры в группе 3 (`pmgr reg[51]`
    `0x2300e80000`): `0x16a GFX` (`+0x110`) → родители `0x168 AFR` (`+0x100`) и `0x167 GPX` (`+0x0`).
  - `m1n1-t6050/src/kboot_gpu.c` доходит только до `T6022` (t602x) и на `t6050` пропускает настройку GPU;
    новых полей много (`gfx1-data-*`, `ttbat-phys-addr-base`, 4 таблицы частот, `agx-address-space-mgmt-mode = 1`),
    а ABI прошивки G17 неизвестен без трассы macOS под HV.
  - Сводка и план: [`docs/t6050/gpu.md`](../docs/t6050/gpu.md). Подготовлены пробы только на чтение:
    `kernel/t6050_gpu_probe.py` (с ПК через proxy m1n1: `./kernel/pc_gpu_probe.sh`) и автономный скрипт для Linux на
    самом MacBook `kernel/rootfs/bin/gpu-probe` (через `/dev/mem` read-only, скопирован на ESP как `/mnt/esp/j714c/gpu-probe`:
    `sudo /mnt/esp/j714c/gpu-probe`). В выводе ждём подтверждение адресов/carveout из ADT, состояние доменов
    `0x16a`/`0x168`/`0x167` при загрузке и (если они включены) биты `CPU_CONTROL`/`CPU_STATUS`/mailbox обоих ASC и ID-регистры `sgx`.
- **CPU DVFS (разведка ADT и проба, 2026-12-03):** по `arm-io/pmgr` разобраны 3 кластера на t6050:
  - `M0` (cpu 0–5): база DVFS `0x210e20000` (`+0x12e8`), `voltage-states22-sram` — 15 состояний, 1344–4380 МГц.
  - `M1` (cpu 6–11): база DVFS `0x211e20000` (`+0x12e8`), `voltage-states23-sram` — 15 состояний, 1344–4380 МГц.
  - `P0` (cpu 12–17): база DVFS `0x212e20000` (`+0x12e8`), `voltage-states5-sram` — 20 состояний, 1308–4608 МГц.
  - В таблицах `*-sram` частоты хранятся в кГц (значения > 4.29 ГГц не помещаются в `u32` Гц).
  - Подготовлена read-only 64-битная проба `kernel/rootfs/bin/cpufreq-probe` (скопирована на ESP `/Volumes/J714CESP/j714c/cpufreq-probe` → в Linux `/mnt/esp/j714c/cpufreq-probe`).
- **Первая проба `j pr` на реальном железе (2026-12-03):**
  - `0x210e20000..0x210e20040` прочитались чисто через 64-битный `/sys/kernel/debug/j714c/mmio`; `0x210e20020 = 0x0000000000400106` (`DESIRED1=6`, bit 22 `UNK_M2=1`, bit 23 `APSC_DIS_M2=0`, bit 8=1).
  - `0x210e20048` вешает шину (нереализованная дыра в адресном пространстве t6050).
  - `cpufreq-probe` по умолчанию ограничен чтением `+0x20` (`j pr` запускает `cf` + `gp`), проверка `+0x50` вынесена в `j cf50`; логи сохраняются в `/root/` (запись на ESP с Linux заблокирована окном записи `nvme_apple_write_window.py`).
- **Результаты `j pr` (IMG_2832, 2026-12-03):**
  - **CPU (`CLUSTER_PSTATE` `+0x20` на всех 3 кластерах):**
    - `M0` (`0x210e20020`) = `0x0000000000400106` (`DESIRED1=6` / 2964 МГц, `APSC_DIS_M1=1`, `APSC_DIS_M2=0`, `BIT8=1`)
    - `M1` (`0x211e20020`) = `0x0000000000400102` (`DESIRED1=2` / 1644 МГц)
    - `P0` (`0x212e20020`) = `0x0000000000400102` (`DESIRED1=2` / 1620 МГц)
  - **GPU (PMGR группа 3):** `0x167 GPX` (`0x2300e80000`) = `0x1f0003ff` (`desired=0xf`, `actual=0xf`, ON); `0x168 AFR` (`0x2300e80100`) = `0x0f040300` (OFF, `reset=0`); `0x16a GFX` (`0x2300e80110`) = `0x0f040300` (OFF, `reset=0`).
  - Подготовлены следующие тесты: `kernel/rootfs/bin/cpufreq-test` (`j cftest` — живое переключение P-state 1/6/10 с замером скорости и мощности в простое) и `kernel/rootfs/bin/gpu-power-probe` (`j gp-on` — включение `0x168 AFR` → `0x16a GFX`, чтение регистров `gfx-asc`/`gfx1-asc` и обратное выключение).
- **Итоги `j cftest`, `j gp-on` и `j cf50` (IMG_2834/2835/2836, 2026-12-03):**
  - **DVFS 18 ядер (`j cftest`, 2,299,916 итераций):** живое переключение частот работает на всех 3 кластерах:
    - `M0` (`cpu0`): PS 1 = 1748.3 мс, PS 6 = 197.8 мс (8.84×), PS 10 = 141.0 мс (12.40×).
    - `M1` (`cpu6`): PS 1 = 1751.0 мс, PS 6 = 193.8 мс (9.03×), PS 10 = 141.0 мс (12.41×).
    - `P0` (`cpu12`): PS 1 = 1367.1 мс, PS 6 = 156.9 мс (8.71×), PS 10 = 109.1 мс (12.53×).
    - `PS 1` (~300 МГц) — байпас/минимум, а индексы ADT `voltage-states*-sram` начинаются с `opp-level = 2`.
  - **`DVFS_STATUS +0x50` (`j cf50`):** читается без зависания (`M0=0xc6`, `M1=0x42`, `P0=0x42`), формат совпадает с `apple,t8112-cluster-cpufreq`.
  - **GPU (`j gp-on`):** `0x168 AFR` → `0x16a GFX` чисто включаются (`0x0f0403ff`) и выключаются (`0x0f040300`); оба ASC (`gfx-asc`, `gfx1-asc`) читаются по `ascwrap-v6`: `CPU_CONTROL=0`, `CPU_STATUS=0x6a`, `INBOX_CTRL/OUTBOX_CTRL` по `+0x8000` = `0x00020001`.
  - **Подготовлено в DT и `m1n1-t6050`:** в `kernel/t6050-j714c.dts` добавлены `cpu-map`, `capacity-dmips-mhz`, `operating-points-v2` (16/16/21 уровней), `cpufreq_m0/m1/p0` (`apple,t8112-cluster-cpufreq`) и `pmgr3` (`ps_gpx`, `ps_afr`, `ps_gfx`); в `m1n1-t6050/src/kboot_gpu.c` добавлена функция `dt_set_gpu_t6050()` для резервирования сегментов `gfx-asc`/`gfx1-asc`, UAT carveout и SAPT. На ESP выложен `j cfcheck`.
  - **Сборка на macOS 26.6.1 и выкладка (2026-12-03):** в `$HOME/Documents/BacktoMacos/tools/` собраны `dtc` 1.8.1 и развёрнут `LLVM 22.1.8` (`clang`, `ld.lld`, `llvm-objcopy`), пересобраны `kernel/build/t6050-j714c.dtb` (проверен diff против прежнего DTB), `m1n1-t6050/build/m1n1.bin` и `kernel/build/m1n1-j714c.bin` (`24150016` байт, sha256 `b88764b5`). На ESP: `boot.bin` = `b88764b5`, прошлый рабочий = `boot-before-cpufreq.bin` (`3298944b`).
  - **Первый тест `j cfcheck` (`b88764b5`, 2026-12-03):** новый DTB + `m1n1.bin` загрузились чисто; потребление в простое от батареи без `cpufreq` = `6.60–6.73 Вт`; `apple-soc-cpufreq` не стартовал, так как был `=m` (отсутствовал в `/lib/modules`).
  - **Включение `CONFIG_ARM_APPLE_SOC_CPUFREQ=y` + `readq_relaxed` на `+0x50` (2026-12-03):** в `kbuild` добавлен патч `kernel/patches/cpufreq_status_readq.py` (64-битный `readq_relaxed` для `APPLE_DVFS_STATUS`), пересобран `Image.gz` (`16737173` байт, встроен `apple,t8112-cluster-cpufreq`) и обновлён `m1n1-j714c.bin` / ESP `boot.bin` (`24150016` байт, sha256 `fad534a5`, откат — `boot-before-cpufreq.bin` `3298944b`). Проверка: `j cfcheck`.
- **18-ядерный DVFS (`cpufreq`) работает (IMG_2839, `fad534a5`, 2026-12-03):** по выводу `j cfcheck` под встроенным драйвером `apple-cpufreq` и говернором `schedutil` поднялись все 3 кластера:
  - `policy0` (`cpu 0–5`): `300000`–`4380000` кГц (`16` OPP, `300–4380 МГц`).
  - `policy6` (`cpu 6–11`): `300000`–`4380000` кГц (`16` OPP, `300–4380 МГц`).
  - `policy12` (`cpu 12–17`): `300000`–`4608000` кГц (`21` OPP, `300–4608 МГц`).
  - Простой от батареи = `6.49–6.62 Вт` (при `idle=wfisave` все 18 ядер уже уходят в глубокий WFI, остальное — подсветка экрана и always-on шины).
- **GPU Этап 3 — фикс SAPT `u64` и пробы RTKit / SGX (2026-12-03):**
  - В `m1n1-t6050/src/kboot_gpu.c` исправлен тип `n-entries` для `/arm-io/sapt` с `u32` на `u64` (в ADT это 8-байтное поле `0x240000`, поэтому резервирование `0x108d2e2c000+0x90000` раньше пропускалось). Пересобран `m1n1.bin` и `m1n1-j714c.bin` / ESP `boot.bin` (`24150016` байт, sha256 `c16c15ee`).
  - Подготовлены и выложены на ESP пробы: `kernel/rootfs/bin/gpu-rtkit-probe` (`j gp-rtk` — включение `AFR → GFX`, чтение `IORVBAR`, запуск `gfx-asc` и `gfx1-asc`, handshake `HELLO` + `EPMAP` и чистая остановка/выключение) и `j gp-sgx` (чтение ID-регистров `sgx`).
- **Результаты `j gp-rtk` и `j gp-sgx` (IMG_2841 / IMG_2842, `c16c15ee`, 2026-12-03):**
  - **RTKit на обоих GPU ASC (`j gp-rtk`):**
    - `gfx-asc` (`0x2302600000`, `IORVBAR` `0x2302050000 = 0x0000010001100001`): холодный старт в **RTKit v12** (`min_ver=12 max_ver=12`), `EPMAP` выдал endpoints `[0, 1, 32, 33]` (`MGMT`, `CRASHLOG`, `0x20`, `0x21`), `CPU_STATUS = 0x6e`, чистый останов и выключение.
    - `gfx1-asc` (`0x2302e00000`, `IORVBAR` `0x2302850000 = 0x00000100011d0001`): идентичный старт в **RTKit v12** и те же endpoints `[0, 1, 32, 33]`, `CPU_STATUS = 0x6e`.
  - **Регистры `sgx` (`j gp-sgx`):** все прочитаны чисто без зависаний:
    - `ID_VERSION @ 0x2300d04000 = 0x0b041100`, `ID_UNK08 = 0x000b0a00`, `ID_COUNTS_1 = 0x0011040a`, `ID_COUNTS_2 = 0x00040404`, `ID_UNK18 = 0x01320311`, `ID_CLUSTERS = 0x400c1809`.
    - Маски ядер G13/G14G (`0x2300d01500/14`) = `0x0`; смещения G14X (`0x2300e01500..08`) = `0xfdef6fdb, 0x000000f6, 0x00000000` (26 + 6 = **32 активных ядра GPU** — точное совпадение с 32-ядерным M5 Max).
  - **Подготовлены пробы Этапа 4a (2026-12-03):** `kernel/rootfs/bin/gpu-uat-probe` (`j gp-uat` — read-only дамп `gfx-handoff`, `gfx-shared-l2-region`, `gpu-region` TTBAT, `gfx-shared-region` и `sapt`) и расширен `gpu-rtkit-probe --start-eps` (`j gp-ep` — запуск endpoints `[1, 32, 33]` + `IOP_PWR_STATE(ON)` на `gfx-asc`/`gfx1-asc`).
- **Результаты `j gp-ep` (Этап 4a, IMG_2845/2846/2847, 2026-12-03):**
  - Первый холодный прогон (`IMG_2845`): на обоих `gfx-asc` и `gfx1-asc` после `HELLO v12` и `EPMAP [0, 1, 32, 33]` команда `START_EP(1)` (`CRASHLOG`) получила предвыделенные 32 КБ (`pages_4k=8`, `btype=1`) буферы по IOVA `0x1000286c000` (`gfx-asc`) и `0x10002928000` (`gfx1-asc`); после подтверждения `ep=1` оба ASC сами прислали `IOP_PWR_STATE_ACK (pwr=0x20)`, подтвердили `AP_PWR_STATE(0x20)` и приняли `START_EP(32)` + `START_EP(33)` (`end CPU_STS = 0x6e`, по 6 сообщений).
  - Повторный запуск без перезагрузки (`IMG_2846/2847`): простая запись `CPU_CONTROL = 0` и снятие питания `0x16a GFX` / `0x168 AFR` без RTKit-выключения и `PMGR_RESET` не сбрасывает ядра ASC (`init CPU_STS = 0x6e`, после `0x10` → `end CPU_STS = 0x6c`, `msgs=0`).
- **Подготовлены пробы Этапа 4b (2026-12-03):**
  - `kernel/rootfs/bin/gpu-uat-probe` (`j gp-uat`): компактный вывод на 1 экран в консоль (с декодированием valid-слотов TTBAT: `pa`/`asid`) и полный лог в `/root/gpu-uat-probe.log`.
  - `kernel/rootfs/bin/gpu-rtkit-probe` + `gp-ep` + новый `gp-rst` (`j gp-rst`): добавлены `AP_PWR_STATE(0x10)` + `IOP_PWR_STATE(0x0)` (`--clean-stop`), двухшаговая остановка `halt_asc` (`~0x10`, `~0x20`), `PMGR_RESET` (`--pmgr-reset`) по `0x16a GFX` перед снятием питания и режим `--twice` (2 цикла подряд) для проверки чистого перезапуска ASC.
- **Результаты `j gp-uat` и `j gp-rst` (Этап 4b, IMG_2849..2856, 2026-12-03):**
  - **UAT / SAPT carveout (`j gp-uat`, IMG_2849):** все 5 областей (`gfx-handoff` `0x108fff20000`, `gfx-shared-l2-region` `0x108fff24000`, `gpu-region` TTBAT `0x108fffa8000`, `gfx-shared-region` `0x108fff28000`, `sapt` `0x108d2e2c000`) прочитались без ошибок и при загрузке Linux полностью заполнены нулями (`0` ненулевых слов).
  - **Чистое выключение и сброс (`j gp-rst` после перезагрузки, IMG_2852..2856):**
    - Цикл 1: на обоих `gfx-asc` и `gfx1-asc` после `START_EP(1, 32, 33)` и `AP_PWR_STATE(0x20)` отработал `--clean-stop` — подтверждён `AP_PWR_STATE(0x10)` и получен `IOP_PWR_STATE_ACK (pwr=0x0)` (`end CPU_STS = 0x6e`, по 8 сообщений); затем `PMGR_RESET` по `0x16a GFX` обнулил `WAS_PWRGATED`/`WAS_CLKGATED` (`0x0f0400ff`), питание `GFX -> AFR` снято без ошибок.
    - Цикл 2: после повторной подачи питания `init CPU_STS = 0x6e`, `msgs=0`, `end CPU_STS = 0x6e` — `PMGR_RESET` по `0x16a GFX` не делает холодный сброс ядер ASC (они остаются в состоянии RTKit `OFF` / сна).
- **Подготовлены пробы Этапа 4c (2026-12-03):**
  - `kernel/rootfs/bin/gpu-mmu-probe` (`j gp-mmu`): read-only чтение UAT MMIO (`0x2300d08000..30`), SAPT error (`0x2300d24044..54`), MMU fault (`0x230000d8c0/c8`) при включённых `AFR -> GFX`, плюс дамп буферов `CRASHLOG` (`0x1000286c000` / `0x10002928000`) и заголовков `__TEXT` (`0x10001014000` / `0x10001060000`).
  - `kernel/rootfs/bin/gpu-rtkit-probe --wake-if-sleeping` + `gp-wake` (`j gp-wake`): тест пробуждения спящих ASC (`CPU_STS = 0x6e`) во 2-м цикле через `IOP_PWR_STATE(0x20)` + `AP_PWR_STATE(0x20)` без `PMGR_RESET`.
- **Результаты `j gp-mmu` и `j gp-wake` (Этап 4c, IMG_2858..2866, 2026-12-03):**
  - **UAT / SAPT / MMU MMIO (`j gp-mmu`, IMG_2858):**
    - Блок UAT (`0x2300d08000..30`) прочитался чисто и **уже настроен iBoot**: `UAT_EN = 0x1`, `+0x04 = 0x3ff`, `+0x08 = 0x1`, `TCR0/TCR1 = 0x003680d8`, `TTBAT_PFN = 0x0423ffea` (`pa = 0x108fffa8000`, точный адрес `gpu-region`).
    - SAPT (`0x2300d24044..54`): `0x0000010d`, `0x036b671c`, `0x3f7f7ac7`, `0x0000037a` (ошибок нет, бит 31 = 0); `MMU_FSTS/FADR` = `0`.
    - Буферы `CRASHLOG` (`0x1000286c000` / `0x10002928000`) заполнены нулями (`0/4096`), оба `__TEXT` (`0x10001014000` и `0x10001060000`) читаются.
  - **Тест пробуждения (`j gp-wake`, IMG_2860..2866):** в Цикле 1 оба ASC чисто прошли старт и `--clean-stop` (`IOP_PWR_STATE_ACK 0x0`), а в Цикле 2 на `init CPU_STS = 0x6e` посылка `IOP_PWR_STATE(0x20)` + `AP_PWR_STATE(0x20)` ответов не дала (`msgs=0`). То есть `IOP_PWR_STATE(0x0)` — необратимое выключение без отдельного аппаратного сброса ASC; в Linux-драйвере оба ASC достаточно поднимать один раз на загрузку (как при холодном старте Цикла 1).

- **Подготовлена проба Этапа 4d (`j gp-init`, 2026-12-03):**
  - Созданы `kernel/rootfs/bin/gpu-init-probe` и обёртка `gp-init`: заполнение slot 0 в `gpu-region` (`0x108fffa8000`) + 3-уровневых 16 КБ таблиц UAT в `gfx-shared-region` (`0x108fff28000`) с минимальными страницами `InitData` по `0xfffffc2000000000` / `0xfffffc2000004000`, одновременный холодный запуск обоих ASC (`gfx-asc` и `gfx1-asc`) до `START_EP(1, 32, 33)`, отправка `INIT` (`0x81 << 48 | fwva`) на `ep 0x20` обоих ASC и съём ответов mailbox / `MMU_FSTS` / `SAPT_ERR` / буферов `CRASHLOG` (`0x1000286c000`, `0x10002928000`). Выложено на `/Volumes/J714CESP/j714c/`.

- **Результаты `j gp-init` v1 (Этап 4d, IMG_2868, 2026-12-03):**
  - В первый запуск (`IMG_2867`) `ctypes.memset` упал с `SIGBUS` (`DC ZVA` на `O_SYNC` `/dev/mem`); заменено на выровненные 64-битные записи (`uint64_t`).
  - После исправления (`IMG_2868`): оба ASC (`gfx-asc` и `gfx1-asc`) успешно прошли старт, `HANDOFF + 0x8` получил от прошивки `MAGIC_FW = 0x4b1d000000000003` (G17 v3), прошивка сама обновила страницу `0x108fff38000` в `gfx-shared-region` (L3 PTE `+0x400 = 0x4200108fff404cb`, `+0x700 = 0x200108fff3c4cb`).
  - Отправка `ep 0x20 INIT` (`0x00810c2000000000` / `0x00810c2000004000`) вызвала активную обработку без `MMU_FSTS` и без ошибок SAPT (бит 31 = 0); оба ASC (`GFX` и `GFX1`) записали полные `CLHE` crashlog (`RTKit_armv8_lightning_Oz_fito_pac-3514.60.8.release`, `3979/4096` слов) в `0x1000286c000` и `0x10002928000`.
  - Причины краша в v1: UAT/InitData записывались в `0x108fff28000..0x108fff38000` **до** старта ASC (прошивка перетёрла `0x108fff38000` своими PTE), не был выставлен `MAGIC_AP` в `HANDOFF`, и у PTE не стоял бит `OS = 1`.
- **Обновлён `gpu-init-probe` v2 (Этап 4e, 2026-12-03):**
  - Порядок исправлен по модели `m1n1`: сначала включение `AFR -> GFX` и холодный запуск `GFX`/`GFX1` до `START_EP(1, 32, 33)`, затем инспекция созданных прошивкой таблиц в `HANDOFF`/`TTBAT`/`gfx-shared-l2-region`/`gfx-shared-region`, далее рукопожатие `HANDOFF` (`MAGIC_AP = 0x4b1d000000000003`, блокировка Деккера), размещение `TTB1_L2/L3` и `InitData` в нетронутых верхних страницах (`0x108fff90000..0x108fffa0000`) с `OS=1` (`PTE_FW_RW = 0x00c000000000074b`), отправка `ep 0x20 INIT` и встроенный парсер `CLHE` (`Cver`/`Cstr`/`Crg8`/`Ccst`/`CasC`). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v2 (Этап 4e, IMG_2870/2872, 2026-12-03):**
  - Дамп `gfx-shared-region` сразу после холодного старта обоих ASC (до любых записей хоста) раскрыл точную архитектуру памяти G17 для двух ASC — регион (512 КБ = 32 страницы по 16 КБ) поделён строго **16 + 16**:
    - `pg00..pg15` (`0x108fff28000..0x108fff64000`) принадлежат `gfx-asc` (`GFX`): `pg00` — L1 `GFX` (`nz=3`: `+0x0=0x108fff2c403`, `+0x8=0x200108fff384cb`, ...), `pg01..pg14` — его собственные L2/L3/служебные страницы;
    - `pg16..pg31` (`0x108fff68000..0x108fffa4000`) зеркально принадлежат `gfx1-asc` (`GFX1`): `pg16` — L1 `GFX1` (`nz=3`: `+0x0=0x108fff6c403`, `+0x8=0x200108fff784cb`, ...), `pg17..pg30` — его собственные таблицы;
    - `gfx-shared-l2-region` (`0x108fff24000`) и `gpu-region` (`0x108fffa8000`) после старта ASC полностью нулевые (`nz=0`), в `gfx-handoff + 0x8` прошивка пишет `MAGIC_FW = 0x4b1d000000000003`, а буферы crashlog (`0x1000286c000`, `0x10002928000`) при старте заполняются байтом `0xef`.
  - Так как `pg26..pg30` были заняты `GFX1`, предохранитель в v2 корректно пропустил `INIT` без затирания таблиц `GFX1`.
- **Обновлён `gpu-init-probe` v3 (Этап 4f, 2026-12-03):**
  - `gfx-shared-region` больше не используется для размещения наших страниц; добавлен класс `LockedRamPages` (4 страницы по 16 КБ через `mmap` + `mlock` + физические адреса из `/proc/self/pagemap`: `TTB1_L3`, `INIT_GFX`, `INIT_GFX1`, `TTB0_L1`).
  - Инспектируются и полностью печатаются записи `pg00` (`GFX L1`) и `pg16` (`GFX1 L1`); через `gfx-shared-l2-region` (`0x108fff24000`) подключается `TTB1_L3` (`L2[0]`), далее `HANDOFF` v3 (`MAGIC_AP = MAGIC_FW`, Dekker lock), `TTBAT[0]`, TLB invalidation, отправка `ep 0x20 INIT` и одноэкранный разбор `CLHE` (плюс распознавание пустого `0xef`-заполнения). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v3 (Этап 4f, IMG_2873/2874, 2026-12-03):**
  - В обеих таблицах L1 (`pg00` GFX и `pg16` GFX1) прошивка сама прописала `L1[2] = 0x00200108fff244cb` — автоматическую связь на `gfx-shared-l2-region` (`0x108fff24000`, адрес `0xfffffc2000000000`).
  - Залоченные через `mlock` + `/proc/self/pagemap` страницы RAM Linux, отображённые через `gfx-shared-l2-region` с `OS=1` (`0x00c000000000074b`) после рукопожатия `HANDOFF` v3 и `TTBAT[0]`, транслируются через UAT **без единого сбоя `MMU_FSTS` (`0`) и `SAPT_ERR`**.
  - Оба ASC (`GFX` и `GFX1`) прочитали `InitData` по `0xfffffc2000000000` / `0xfffffc2000004000`, прошли проверку заголовка (`+0x00`/`+0x28`) и остановились на Data Abort (`ESR = 0x96000004`, `FAR = 0x0`, `x0 = 0x0`) из-за незаполненных вложенных указателей (`+0x08`, `+0x18`, `+0x20`, `+0xa8`).
- **Обновлён `gpu-init-probe` v4 (Этап 4g, 2026-12-03):**
  - Выделяются 45 страниц RAM (720 КБ) через `LockedRamPages(45)` с охранными неотображёнными страницами: `TTB1_L3`, `TTB0_L1`, `INIT_GFX`, `INIT_GFX1`, `regionA` (16 КБ), `regionB` по 128 КБ на каждый ASC, общий `regionC` (256 КБ) и `fw_status` по 64 КБ на каждый ASC, плюс 104-байтный блок 42-битной геометрии UAT по `+0x30..+0x97`.
  - Консольный вывод шагов загрузки ASC сжат до одной строки на ASC для умещения на одном экране; парсер `CLHE` дополнен снятием ведущих нулей в `Cver` и печатью `x0..x7`, а также отчётом об изменениях во всех вложенных буферах. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v4 (Этап 4g, IMG_2876, 2026-12-03):**
  - Обе прошивки (`GFX` и `GFX1`) успешно прошли прежний Data Abort `FAR=0x0` (`GFX`: `PC 0x21850 → 0x21860`, `GFX1`: `PC 0x26d70 → 0x26d78`) при нулевых `MMU_FSTS` и `SAPT_ERR` и вышли на следующий уровень — разыменование нулевого вложенного указателя внутри `regionB` по смещению `FAR = 0xfb0` (`ESR = 0x96000004`, `x4 = 0x1`, `x6 = 0x810c2000000000`/`0x810c2000004000`).
  - На шаге 8 поймана ошибка Python `TypeError: keywords must be strings` из-за `dict(exp_base, **{int: ...})`.
- **Обновлён `gpu-init-probe` v5 (Этап 4h, 2026-12-03):**
  - Исправлен `TypeError` на шаге 8 (`{**exp_base, ...}` вместо `dict(..., **{...})`).
  - Выделяются **79** закреплённых 16 КБ страниц RAM (`1.26 МиБ`) с охранными страницами: в `InitData` дополнительно заполнены `+0xb0` (GFX), `+0xb8`/`+0xc0` (GFX1), а внутри `regionB` обоих ASC заполнены вложенные FWVA-указатели (`+0x000`, `+0x008`, `+0x010`, `+0x200`, `+0x254..+0x274`, `+0x2d0..+0x2f0`), в том числе буферы размером ≥64 КБ для `HWDATA_0..2` (смещение `+0xfb0`!). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v5 (Этап 4h, IMG_2879, 2026-12-03):**
  - Впервые зафиксирована **живая двусторонняя запись прошивки в RAM Linux через UAT**: `GFX1` записала в `FWSTS_GFX1` `+0x0 = 0x100000000`, `+0x10 = 0x1` (`chg=2`, `MMU_FSTS=0`, `SAPT_ERR` бит 31 = 0).
  - `GFX` прошла вглубь инициализации (`LR=0x21f94`, `PC=0x3388`) и упёрлась в охранную страницу после `EXTRA_B0_GFX` по адресу `FAR = 0xfffffc200011c908` (`EXTRA_B0_GFX + 0xc908`, `ESR = 0x96000007`) — буферу `+0xb0` требуется > 50 КБ.
  - `GFX1` ушла в следующую функцию (`PC = 0x21060`) и остановилась на `FAR = 0x10` (`ESR = 0x96000004`).
- **Обновлён `gpu-init-probe` v6 (Этап 4i, 2026-12-03):**
  - Выделены **302** закреплённые страницы RAM (`4.72 МиБ`, `max_l3=380 < 2048`) с автоматическим назначением слотов и `>= 2` охранных слотов: `EXTRA_B0_GFX`/`EXTRA_B8_GFX1`/`EXTRA_C0_GFX1` расширены до 256 КБ (16 стр.) каждый, подключены `HWDATA_0` (`+0xfa0`/`+0xfa8`, `HWD_FA8 +0x80`) и полные таблицы `ChannelInfo` (`state` + `ringbuffer`) в `SUB200_GFX`/`SUB200_GFX1` (слоты `0..23` + `+0x180`/`+0x190`).
  - Добавлен пропуск нулевых страниц в diff и вывод ASCII-строк при появлении записей в кольцах каналов (`FWLog`). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v6 (Этап 4i, IMG_2881, 2026-12-03):**
  - Расширение `EXTRA_B0_GFX` до 256 КБ полностью сняло прежний краш `GFX` (`FAR=0xfffffc200011c908`).
  - Теперь **оба ASC** (`GFX` и `GFX1`) успешно записали в RAM Linux (`FWSTS_GFX` и `FWSTS_GFX1`: `+0x0 = 0x100000000`, `+0x10 = 0x1` при нулевых `MMU_FSTS` и `SAPT_ERR`) и оба сошлись на `FAR = 0x10` (`ESR = 0x96000004`, `PC = 0x1f8ec` у `GFX`, `PC = 0x21060` у `GFX1`), так как таблица каналов (`ChannelInfo`) в G17 находится прямо внутри `regionB` по `+0x020..+0x1ff` (а не в `SUB200`).
- **Обновлён `gpu-init-probe` v7 (Этап 4j, 2026-12-03):**
  - Выделены **470** закреплённых страниц RAM (`7.34 МиБ`, `max_l3=580 < 2048`): все пары `ChannelInfo` (`state` + `ringbuffer`) перенесены прямо внутрь `REG_B_GFX` и `REG_B_GFX1` по `+0x020..+0x19f` (`24` слота) и `+0x1a0..+0x1ff` (`6` отдельных слотов с кольцами 256–512 КБ), сохраняя ASCII-дамп `FWLog` из колец. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v7 (Этап 4j, IMG_2886, 2026-12-03):**
  - Заполнение таблиц каналов `ChannelInfo` прямо в `regionB +0x020..+0x1ff` не изменило место падения: оба ASC после записи `FWSTS_GFX` и `FWSTS_GFX1` (`+0x0 = 0x100000000`, `+0x10 = 0x1`) вышли ровно на тот же `FAR = 0x10` (`ESR = 0x96000004`, `PC = 0x1f8ec` / `0x21068`), что исключило каналы `regionB` и указало на следующую незаполненную таблицу — 60-элементные `io_mappings` (шаг `0x28`) внутри `HWDATA_0` (`+0x638..+0xf97`) или контекст в `x1`.
- **Обновлён `gpu-init-probe` v8 (Этап 4k, 2026-12-03):**
  - Выделены **530** закреплённых страниц RAM (`8.28 МиБ`, `max_l3=642 < 2048`): все 60 записей `io_mappings` в `HWDATA_0` (`+0x638..+0xf97`) заполнены безопасными страницами RAM (`IOMAP_DUMMY`, без касания реального MMIO).
  - Добавлена функция `peek_text_string` (выровненное 64-битное чтение из проверенного `__TEXT` carveout `0x10001014000` / `0x10001060000`), чтобы в `Crg8` сразу печатать ASCII-строку по `x1`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v8 (Этап 4k, IMG_2888, 2026-12-03):**
  - Прорыв по `FAR`: у обоих ASC (`GFX` `PC = 0x1f8ec`, `GFX1` `PC = 0x21068`) адрес Data Abort сместился с `0x10` на **`0x400000004010`** (`(0x4000 << 32) | 0x4000 + 0x10`, `ESR = 0x96000004`, `MMU_FSTS = 0`, `SAPT_ERR` бит 31 = 0). Это однозначно доказало, что таблица 60 записей `io_mappings` (шаг `0x28`) в G17 `HWDATA_0` начинается со смещения **`+0x640..+0xf9f`** (а не `+0x638`): при старте от `+0x638` наше поле `(size << 32) | range_size` (`0x400000004000`) попадало ровно на `+0x648` (`virt_addr` записи `0`), и обе прошивки читали `*virt_addr + 0x10`.
  - В `x1_str` напечатались сырые hex-слова (`40b9620d...`), потому что `0xfffffc0000000000` транслируется через приватный `TTBR1` каждого ASC (`pg00` для `GFX`, `pg16` для `GFX1`), а не линейно от базы `__TEXT` в ADT.
- **Обновлён `gpu-init-probe` v9 (Этап 4l, 2026-12-03):**
  - Выделены **534** закреплённые страницы RAM (`8.34 МиБ`, `max_l3=648 < 2048`): добавлен регион `HWD_28` (4 стр.), `io_mappings[0..59]` перенесены на точное смещение **`HWDATA_0 + 0x640..+0xf9f`** (вплотную к `+0xfa0` `HWD_FA0`), заполнены `HWDATA_0 + 0x28`/`+0x30` (`HWD_28` VA/PA) и перекрёстные указатели синхронизации между ASC (`EXTRA_B0_GFX + 0xe71c/+0xe720` ↔ `EXTRA_B8_GFX1 + 0x784/+0x788`).
  - `IOMAP_DUMMY` теперь печатает записи с указанием `slot<N>+<off>` для точной идентификации обращений к регистрам, а `peek_fw_string` выполняет 3-уровневый обход приватного `TTBR1` (`pg00`/`pg16`) перед чтением `Crg8.x1`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v9 (Этап 4l, IMG_2890, 2026-12-03 — ПРОРЫВ!):**
  - **`GFX` впервые прошёл `ep 0x20 INIT` без краша!** Прошивка ответила `ep=32 (type=0x9): msg0=0x0009000000000000 msg1=0x00000020`, перешла в нормальное состояние (`CPU_STS = 0x6e`, `clog` нетронут `0xef`), обновила `FWSTS_GFX` (`+0x0 = 0x100000000`, `+0x10 = 0x100000001`), а также записала в `EXTRA_B0_GFX` (`+0xc910 = 0x600000000`, `+0xc920 = 0x100000000`), `HWDATA_2` (`+0x0 = 0x1`) и в MMIO-заглушки `IOMAP_DUMMY` (`chg=6`: `slot21+0x3a8 = 0x7f`, `slot25+0x1020 = 0xffffffff`, `slot25+0x1028 = 0x7fffffffff`, `slot25+0x1120 = 0x4000000000000000`).
  - **`GFX1` тоже уже отправила `ep=32 type=0x9`** (`msg0=0x0009000000000000 msg1=0x00000020`), записала `FWSTS_GFX1 +0x10 = 0x100000001` при нулевых `MMU_FSTS` и `SAPT_ERR` и остановилась ровно на одном недостающем указателе (`PC = 0x2751c`, `FAR = 0x828c`, `x0 = 0x5504`) — невыровненном `u64` указателе в `REG_B_GFX1 + 0x481`.
- **Обновлён `gpu-init-probe` v10 (Этап 4m, 2026-12-03):**
  - Выделены **550** закреплённых страниц RAM (`8.59 МиБ`, `max_l3=668 < 2048`): добавлены регионы `HWD_GFX1_481` (12 стр. = 192 КБ, подключён к `REG_B_GFX1 + 0x481`) и `HWD_481_SUB` (4 стр. = 64 КБ, подключён к `HWD_GFX1_481 + 0x8284`).
  - Консольный вывод `IOMAP_DUMMY` расширен с 4 до 8 записей, чтобы видеть все обращения прошивки к слотам за один запуск. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v10 (Этап 4m, IMG_2891, 2026-12-03):**
  - `GFX` стабильно завершает `ep 0x20 INIT` без единого краша (`ep=32 type=0x9`, `CPU_STS = 0x6e`, пустой `0xef` crashlog).
  - `GFX1` полностью прошла прежний сбой `FAR = 0x828c` (`HWD_GFX1_481` + `HWD_481_SUB`), записала **117** 64-битных слов в регистры-заглушки `IOMAP_DUMMY` (слоты `10`, `11`, `18`, `20`, `21`, `25`...) при нулевых `MMU_FSTS`/`SAPT_ERR` и вышла за правую границу 60 подряд идущих 16-КБ страниц `IOMAP_DUMMY`, попав в нашу охранную страницу (L3 слот `666`, `FAR = 0xfffffc2000a68010`, `ESR = 0x96000007`, `x1_str: stk_fail`). Это подтвердило, что части слотов `io_mappings` нужны окна больше 16 КБ.
- **Обновлён `gpu-init-probe` v11 (Этап 4n, 2026-12-03):**
  - Выделены **640** закреплённых страниц RAM (`10.00 МиБ`): не-IOMAP регионы остаются в `L2[0]` (`490` стр., `max_l3=606`), а для 60 слотов `io_mappings` добавлены 30 таблиц L3 в `L2[1..30]` (`0xfffffc2002000000..0xfffffc203dffffff`). Каждому слоту выделено изолированное виртуальное окно **16 МиБ** (`0x1000000`: 1 индивидуальная страница 0 + 1 индивидуальная sink-страница для хвоста окна, `size=16 МиБ`, `range_size=16 КБ`).
  - В Step 8 добавлена диагностика как `IOMAP_DUMMY` (`slot<N>+<off>`) так и `IOMAP_SINK` (`slot<N>+hi+<off>`). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v11 (Этап 4n, IMG_2893, 2026-12-04 — ИСТОРИЧЕСКИЙ ПРОРЫВ!):**
  - **ОБА сопроцессора GPU (`GFX` и `GFX1`) впервые одновременно завершили Фазу 1 `ep 0x20 INIT` с НУЛЁМ крашей (`crash=[]`)!**
  - Оба ASC прислали барьерное уведомление `ep=32 (type=0x9): msg0=0x0009000000000000` (`rx=2`) и штатно перешли в ожидание (`CPU_STS = 0x6e`), буферы crashlog обоих ASC не тронуты (`unwritten (0xef fill)`), `MMU_FSTS = 0`, `SAPT_ERR` бит 31 = 0.
  - Оба обновили статусы (`FWSTS_GFX` и `FWSTS_GFX1`: `+0x0 = 0x100000000`, `+0x10 = 0x100000001`), а также записали в `EXTRA_B0_GFX` (`+0xc910 = 0x600000000`, `+0xc920 = 0x100000000`), `HWDATA_2` (`+0x0 = 0x1`), **`IOMAP_DUMMY`** (`chg=89`, слоты `0`, `11`, `20`, `31`...) и **`IOMAP_SINK`** (`chg=11`, слоты `17`, `20`). Этап 4 полностью закрыт!
- **Обновлён `gpu-init-probe` v12 (Этап 5a — снятие dual-ASC барьера `ep 0x21`, 2026-12-04):**
  - В `Step 5` добавлено ожидание сообщений `ep=32 type=0x9` от обоих ASC (`GFX` и `GFX1`): как только оба доходят до барьера без крашей, хост отправляет им на `ep 0x21` сообщение синхронизации **`BARRIER_ACK_MSG0 = 0x0089000000000000` (`0x89 << 48`)** (отключаемо флагом `--no-barrier-ack`) для пробуждения во 2-ю фазу `INIT`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v12 (Этап 5a, IMG_2897, 2026-12-04):**
  - Оба сопроцессора (`GFX` и `GFX1`) приняли `0x0089000000000000 (BARRIER_ACK)` на `ep 0x21` с **НУЛЁМ крашей (`crash=[]`)**, нулевыми `MMU_FSTS`/`SAPT_ERR` и нетронутыми буферами crashlog (`0xef`).
  - `GFX1` дополнительно проснулась и записала `HWD_GFX1_481 + 0x10 = 0x4` (`unchanged subregions: 53/60`), оба штатно вернулись в ожидание (`CPU_STS = 0x6e`). Почтовых ответов кроме двух `ep=32 type=0x9` не было (`rx=2`) — прошивка ждёт первой команды в кольце `DevCtrl`.
- **Обновлён `gpu-init-probe` v13 (Этап 5b — отправка `DC_Init` в `CH1A0` `DevCtrl`, 2026-12-04):**
  - Через `0.3` с после `BARRIER_ACK` в кольца `CH1A0_RING_GFX`/`CH1A0_RING_GFX1` записываются 64-байтные сообщения **`DC_Init`** (`0x15` для `GFX`, `0x2a` для `GFX1`), в `CH1A0_STATE_*` ставится `WRITE_PTR (+0x20) = 1`, и на `ep 0x21` обоих ASC отправляется дверной звонок **`DEVCTRL_DOORBELL_MSG0 = 0x0084000000000011`** (`--no-dc-init` для отключения).
  - В Step 6 добавлен вывод `DevCtrl CH1A0: GFX(r=..., w=...) GFX1(r=..., w=...)` для мгновенной проверки продвижения `READ_PTR (+0x00)`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v13 (Этап 5b, IMG_2899, 2026-12-04):**
  - Обе прошивки (`GFX` и `GFX1`) приняли `DC_Init` звонок `0x0084000000000011` на `ep 0x21` с **НУЛЁМ крашей (`crash=[]`)**, нулевыми `MMU_FSTS`/`SAPT_ERR` и вернулись в `CPU_STS = 0x6e`, при этом `DevCtrl CH1A0` остался в `GFX(r=0, w=1) GFX1(r=0, w=1)`.
  - Причина: в G17 `regionB` исходящие (TX) каналы и `DevCtrl` используют **32-байтный (4-указательный)** дескриптор `(state+0x00, state+0x10, state+0x20, ring)`: `+0x020..+0x19f` — `12` TX-очередей, `+0x1a0..+0x1bf` — `DevCtrl` (`+0x1a0 = state+0x00`, `+0x1a8 = state+0x10`, `+0x1b0 = state+0x20`, `+0x1b8 = ring`), и только `+0x1c0..+0x1ff` остаются `4 × 16`-байтными RX `(state, ring)` парами. В v13 старая 16-байтная запись положила на место `WRITE_PTR` (`+0x1b0`) и кольца (`+0x1b8`) указатели от `CH1B0`, поэтому оба ASC увидели пустую очередь `0 == 0`.
- **Обновлён `gpu-init-probe` v14 (Этап 5c — 4-указательные дескрипторы G17 в `regionB`, 2026-12-04):**
  - `populate_reg_b_ptrs()` переведён на 32-байтный формат из 4 указателей для 12 TX-каналов (`+0x020..+0x19f`) и `DevCtrl` (`+0x1a0..+0x1bf`), сохраняя 4 × 16-байтных RX-канала в `+0x1c0..+0x1ff`.
  - В Step 6 добавлен вывод `m` (`+0x10`): `DevCtrl CH1A0: GFX(r=..., m=..., w=...) GFX1(r=..., m=..., w=...)`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v14 (Этап 5c, IMG_2901, 2026-12-04 — ПЕРВАЯ ЖИВАЯ КОМАНДА В КОЛЬЦЕ `GFX`!):**
  - **`GFX` впервые принял и выполнил живую команду `DC_Init` (`0x15`) через ringbuffer `CH1A0`:** `DevCtrl CH1A0: GFX(r=1, m=1, w=1) GFX1(r=0, m=0, w=1)`, `CH1A0_STATE_GFX (1p): chg=2 | +0x0=0x1, +0x10=0x1`.
  - Полностью чистое выполнение: `rx=2 crash=[]`, оба ASC в `CPU_STS = 0x6e`, `MMU_FSTS = 0`, `SAPT_ERR` без ошибок, буферы crashlog обоих ASC нетронуты (`0xef fill`), `unchanged subregions: 52/60`.
  - Причина, почему `GFX1` остался в `(r=0, m=0, w=1)`: для `GFX1`-сообщений `DevCtrl` (`0x2a`) протокол G17 сначала дожидается обработки `DC_Init` (`0x15`) на `GFX` (`r == 1`), а после записи `0x2a` в `GFX1` отправляет doorbell `0x0084000000000011` на `ep 0x21` сначала `GFX1`, а сразу следом — ещё и `GFX`.
- **Обновлён `gpu-init-probe` v15 (Этап 5d — последовательный `DC_Init` + двойной doorbell + `FWLog` в `REG_C`, 2026-12-04):**
  - Отправка `DC_Init` разбита на 2 шага: сначала `0x15` на `GFX` + ожидание `gfx_r >= 1` (до `0.5` с), затем `0x2a` в `CH1A0_RING_GFX1` с двойным doorbell `0x0084000000000011` на `ep 0x21` (`GFX1`, затем сразу `GFX`).
  - В `REG_C` задан уровень логирования прошивки `+0x6a = 3` (невыровненный `u32`, опционально `--ktrace` включает `+0x00 = 7`), а в Step 6 при наличии ненулевых указателей печатается строка `RX states:` по каналам `CH1C0..CH1F0`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe`.
- **Результаты `j gp-init` v15 (Этап 5d, IMG_2902, 2026-12-04):**
  - `GFX` стабильно обработал `DC_Init` (`0x15`) до отправки на `GFX1` (`gfx_r=1`), `DevCtrl CH1A0: GFX(r=1, m=1, w=1) GFX1(r=0, m=0, w=1)`, `rx=2 crash=[]`, оба ASC в `CPU_STS = 0x6e`, `MMU_FSTS = 0`, `SAPT_ERR` без ошибок, буферы crashlog нетронуты (`0xef fill`), `HWD_GFX1_481 +0x10=0x4`, `RX states` все `0` (`52/60` без изменений).
  - Причина тишины в `FWLog` (`CH1D0`): структуры управления `FWLog` на каждый ASC (`SUB200_GFX` и `SUB200_GFX1`, `regionB + 0x200`) оставались нулевыми (`+0x00` маска 11 подсистем `0x7ff`, `+0x04` enable = `1`).
  - Предупреждение macOS на `J714CESP` (`disk0s7`): `diskutil verifyVolume disk0s7` (`fsck_msdos -n`) завершился с кодом `0` (ошибок нет, `196` файлов целы, переформатирование не требуется); выполнено `diskutil repairVolume` и перемонтирование rw без флага `read-only`.
- **Обновлён `gpu-init-probe` v16 (Этап 5e — включение `FWLog` в `SUB200_GFX` / `SUB200_GFX1`, 2026-12-04):**
  - Перед `INIT` в `SUB200_GFX` и `SUB200_GFX1` записываются `+0x00 = 0x7ff` (все 11 категорий логов) и `+0x04 = 1` (`fwlog_enable`, отключаемо флагом `--no-fwlog`), увеличен лимит ASCII-дампа колец `CH1D0_RING_*` (240 симв. в консоль, 4096 в файл), чтобы увидеть живые логи `GFX` и `GFX1` и понять, почему `GFX1` не забирает `CH1A0`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (перемонтирован rw, проверено `cmp -s` и `sync`).
- **Результаты `j gp-init` v16 (Этап 5e, IMG_2905, 2026-12-04):**
  - `SUB200_GFX`/`SUB200_GFX1` приняты без единого краша (`rx=2 crash=[]`, оба `CPU_STS=0x6e`, `MMU_FSTS=0`, `SAPT_ERR` чистый, crashlog-и нетронуты `0xef`); `GFX` исполнил `DC_Init` (`r=1, m=1, w=1`), `GFX1` остался на `r=0, m=0, w=1`, RX-каналы тихие. `J714CESP` остался смонтирован rw чисто.
  - Зафиксированы реальные физические окна ключевых слотов `io_mappings` на `t6050`: `slot 17` = `0x2300000000` (`0x21500`), `slot 31` = `0x2300d04000` (`0x8000`), `slot 50` = `0x2300d24000` (`SAPT`, `0x100`).
- **Обновлён `gpu-init-probe` v17 (Этап 5f — `KTrace` по умолчанию + парное `0x3c` для `GFX`, 2026-12-04):**
  - По умолчанию включён `KTrace` (`REG_C + 0x00 = 7`, отключение — `--no-ktrace`) для отслеживания активности через `CH1E0`.
  - Если через `0.3` с после `0x2a` на `GFX1` остаётся `gfx1_r == 0`, в слот 1 кольца `GFX` (`CH1A0_RING_GFX + 0x40`) отправляется парное сообщение `DevCtrl` **`0x3c`** (`WRITE_PTR = 2`, doorbell на `GFX`), чтобы проверить многослотовую обработку `GFX` и запуск дренирования `GFX1`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` и `sync`).
- **Результаты `j gp-init` v17 (Этап 5f, IMG_2906, 2026-12-04 — ПРОРЫВ `r=2` и `+0xe718=0x1`!):**
  - **`GFX` чисто забрал и исполнил ОБЕ команды `DevCtrl` (`0x15` и парную `0x3c` в слоте 1):** `DevCtrl CH1A0: GFX(r=2, m=2, w=2) GFX1(r=0, m=0, w=1)`, `CH1A0_STATE_GFX (1p): chg=2 | +0x0=0x2, +0x10=0x2`.
  - **В ответ на `0x3c` прошивка `GFX` записала `EXTRA_B0_GFX + 0xe718 = 0x1`** — прямо в поле перед межпроцессорным блоком синхронизации (`+0xe71c/+0xe720`).
  - Полностью чистое выполнение: `rx=2 crash=[]`, оба `CPU_STS = 0x6e`, `MMU_FSTS = 0`, `SAPT_ERR` чистый, crashlog-и нетронуты (`0xef`), `J714CESP` остался смонтирован rw.
- **Обновлён `gpu-init-probe` v18 (Этап 5g — doorbell `GFX1` после `0x3c` + kick `0x87` + полные `slots={...}`, 2026-12-04):**
  - После завершения `0x3c` на `GFX` (`gfx_r >= 2` / `+0xe718 = 1`) повторно отправляется doorbell `0x0084000000000011` на `GFX1`, а если `gfx1_r` всё ещё остаётся `0`, через `0.3` с проверяется kick **`KICK_FW_GFX1_MSG0 = 0x0087000000000010`** на `ep 0x21`.
  - Для `IOMAP_DUMMY` и `IOMAP_SINK` добавлена полная сводка `slots={...}` по всем 60 слотам (чтобы видеть все затронутые слоты >31 на одном экране и до 64 записей в лог-файле). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` и `sync`).
- **Результаты `j gp-init` v18 (Этап 5g, IMG_2907, 2026-12-04 — ПОЛНАЯ КАРТА MMIO-СЛОТОВ!):**
  - Повторный doorbell `GFX1` (`post-0x3c ring`) и kick `0x0087000000000010` прошли с нулём крашей (`rx=2 crash=[]`, оба `CPU_STS = 0x6e`, `MMU_FSTS = 0`, `SAPT_ERR` чистый, crashlog-и нетронуты `0xef`); `GFX(r=2, m=2, w=2)`, `GFX1(r=0, m=0, w=1)`, `J714CESP` смонтирован rw.
  - **Впервые раскрыта полная карта всех 11 затронутых слотов `io_mappings`:**
    - `IOMAP_DUMMY (60p): chg=89 slots={0:1, 11:2, 20:2, 31:3, 36:33, 40:1, 46:24, 58:23}`
    - `IOMAP_SINK (60p): chg=11 slots={17:7, 20:2, 23:1, 24:1}`
    - Из них 4 слота подтверждены как окна `sgx`: `slot 17` (`0x2300000000`), `slot 31` (`0x2300d04000` ID+UAT), `slot 36` (`0x2300d40000`) и `slot 40` (`0x2300e00000` маска 32 ядер GPU).
- **Обновлён `gpu-init-probe` v19 (Этап 5h — RAM-тень `sgx` ID/маски ядер + `KTrace` `0xffffffff` + семпл на каждый слот, 2026-12-04):**
  - В `IOMAP_DUMMY` слоты `31` (`sgx` ID `0x2300d04000`) и `40` (маска 32 ядер `0x2300e01500..08`) по умолчанию безопасно предзаполняются живыми значениями с железа (а опциональный флаг `--real-mmio` пробрасывает их напрямую через `PTE_FW_MMIO = 0x00c0000000000747`).
  - В `REG_C + 0x00` задаётся `0xffffffff` (`KTRACE_ENABLE_ALL`, как в `m1n1`), в Step 8 `exp_pages` передаётся и в `IOMAP_DUMMY`/`IOMAP_SINK`, а консоль печатает первый смещение/значение **из каждого** затронутого слота (`s0+..., s11+..., ..., s58+...`), чтобы увидеть записи в слотах `36`, `40`, `46`, `58`, `23`, `24`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` и `sync`).
- **Результаты `j gp-init` v19 (Этап 5h, IMG_2909 и IMG_2910, 2026-12-04 — РЕАКЦИЯ НА РЕАЛЬНУЮ МАСКУ ЯДЕР!):**
  - **`IMG_2909` (`j gp-init`, RAM-тень `31`/`40`):** после подстановки реальных `sgx` ID и 32-ядерной маски **`IOMAP_DUMMY` вырос с `89` до `90` записей (`slot 36`: `33` → `34`)** — прошивка реально прочитала живые регистры и сделала дополнительную запись в `slot 36` (`0x2300d40000`)!
  - Получены конкретные смещения и значения во всех 11 слотах: `s0+0x630=0x800000`, `s11+0x250=0x20000000000000`, `s20+0x0=0x1010100000000`, `s31+0x2020=0x1000000001`, `s36+0x0=0x100000000`, `s40+0x1780=0xfe60`, `s46+0x80=0x1f001f`, `s58+0x80=0x1f001f`; `IOMAP_SINK`: `s17+hi+0xa0=0x30000000e60054`, `s20+hi+0x0=0x1010100000000`, `s23+hi+0x0=0x1`, `s24+hi+0x0=0x1`. Крашей `0`, `GFX(r=2, m=2, w=2)`, `GFX1(r=0, m=0, w=1)`, `EXTRA_B0_GFX +0xe718=0x1`.
  - **`IMG_2910` (`--real-mmio` без перезагрузки после `j gp-init`):** поймал `EPMAP failed/timeout (init_STS=0x6e, msgs=0)` — оба ASC на `t6050` стартуют на холодную только один раз за загрузку Linux; тест `--real-mmio` на холодном старте ещё впереди.
- **Обновлён `gpu-init-probe` v20 и добавлен `gp-mmio` (`j gp-mmio`, 2026-12-04):**
  - В Step 2 добавлен ранний выход при «тёплом» состоянии обоих ASC (`NOTE: ASCs already booted (warm); reboot Linux before re-running.`), в Step 4 добавлена метка `mmio=REAL(31,40)` / `shadow(31,40)`, добавлен короткий враппер `kernel/rootfs/bin/gp-mmio` (`j gp-mmio` → `--real-mmio --out /root/gpu-init-mmio.log`). Оба файла выложены на `/Volumes/J714CESP/j714c/` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v20 (Этап 5i, IMG_2911, 2026-12-04 — ПЕРВОЕ РЕАЛЬНОЕ ЖЕЛЕЗО `sgx` MMIO ЧЕРЕЗ UAT!):**
  - **Холодный старт `j gp-mmio` (`mmio=REAL(31,40)`): ZERO крашей (`rx=2 crash=[]`), `CPU_STS = 0x6e` на обоих ASC, `MMU_FSTS = 0`, `MMU_FADR = 0`, `SAPT_ERR = 0x0000010d` (без нарушений), crashlog-и нетронуты (`0xef fill`).**
  - Слоты `31` (`0x2300d04000`, `sgx` ID + UAT, 2 стр.) и `40` (`0x2300e00000`, маска 32 ядер GPU, 1 стр.) впервые проброшены в живое железо через `PTE_FW_MMIO = 0x00c0000000000747`: число записей в `IOMAP_DUMMY` штатно снизилось с `90` (`IMG_2909`) до `86` (`slots={0:1, 11:2, 20:2, 36:34, 46:24, 58:23}` — записи `31:3` и `40:1` ушли прямо в реальные регистры, а `slot 36` остался на `34` вместо `33`), `IOMAP_SINK` прежний (`11`, `17:7, 20:2, 23:1, 24:1`), `DevCtrl CH1A0: GFX(r=2, m=2, w=2) GFX1(r=0, m=0, w=1)`, `EXTRA_B0_GFX +0xe718=0x1`, `HWD_GFX1_481 +0x10=0x4`.
- **Обновлён `gpu-init-probe` v21 (Этап 5j — все 4 активных слота `sgx` MMIO `17, 31, 36, 40` + `--mmio-slots`, 2026-12-04):**
  - В `REAL_MMIO_SLOTS` добавлены все известные окна `sgx`/`sapt`; по умолчанию `--real-mmio` (`j gp-mmio`) теперь пробрасывает сразу 4 активных слота **`17, 31, 36, 40`**: `17` (`0x2300000000`, `0x21500` = 9 стр. основного MMIO), `31` (`0x2300d04000`, 2 стр.), `36` (`0x2300d40000`, 1 стр. — 34 обращения!) и `40` (`0x2300e00000`, 1 стр.), с оставлением хвоста 16-МиБ окон в `IOMAP_SINK`.
  - Добавлен `--mmio-slots <список|none>` (перекрывает `--real-mmio`, позволяет быстро бисектить слоты, например `j gp-mmio --mmio-slots 31,40,36`). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v21 (Этап 5j, IMG_2914, 2026-12-04 — ВСЕ 4 АКТИВНЫХ ОКНА `sgx` MMIO ЧИСТЫ!):**
  - **Холодный старт `j gp-mmio` (`mmio=REAL(17,31,36,40)`): ZERO крашей (`rx=2 crash=[]`), `CPU_STS = 0x6e` на обоих ASC, `MMU_FSTS = 0`, `MMU_FADR = 0`, `SAPT_ERR = 0x0000010d` (без нарушений), crashlog-и нетронуты (`0xef fill`).**
  - `IOMAP_DUMMY` снизился с `86` до **`52`** (`86 - 34 = 52`, `slots={0:1, 11:2, 20:2, 46:24, 58:23}` — все 34 записи в `slot 36` `0x2300d40000` ушли в реальный кремний), а `IOMAP_SINK` снизился с `11` до **`4`** (`11 - 7 = 4`, `slots={20:2, 23:1, 24:1}` — все 7 записей в основной `slot 17` `0x2300000000` ушли в реальное железо без выходов за пределы 9 страниц). `DevCtrl CH1A0: GFX(r=2, m=2, w=2) GFX1(r=0, m=0, w=1)`, `EXTRA_B0_GFX +0xe718=0x1`, `HWD_GFX1_481 +0x10=0x4`.
- **Обновлён `gpu-init-probe` v22 (Этап 5k — все 13 статических окон `sgx`/`sapt` + реальные G17 коды `0x86`/`0x83` на `ep 0x21`, 2026-12-04):**
  - `--real-mmio` (`j gp-mmio`) теперь по умолчанию пробрасывает все **13** статических слотов `sgx`/`sapt` (`17, 31, 33, 34, 36, 37, 38, 39, 40, 42, 48, 50, 53` = `32` реальных страницы железа, с поддержкой смещения `pa_off = 0x3d00` для `slot 53` `0x2300023d00`).
  - Неиспользуемый kick `0x0087000000000010` для `GFX1` заменён на реальные G17 сообщения `ep 0x21`: `KICK_FW_MSG0 = 0x0086000000000000` и `DOORBELL83_DEVCTRL_MSG0 = 0x0083000000000011`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v22 (Этап 5k, IMG_2915/IMG_2916, 2026-12-04 — ВСЕ 13 СТАТИЧЕСКИХ ОКОН `sgx`/`sapt` ЧИСТЫ + `GFX1` ПРОСНУЛАСЬ НА `0x86`!):**
  - Все **13 статических окон `sgx`/`sapt`** (`32` реальные страницы железа) чисто прошли `INIT`, `BARRIER_ACK`, `DC_Init` (`0x15`/`0x2a`/`0x3c`) и `post-0x3c ring`: `MMU_FSTS = 0`, `MMU_FADR = 0`, `SAPT_ERR = 0x0000010d`, `GFX` без единого краша (`CPU_STS = 0x6e`, `DevCtrl CH1A0: GFX(r=2, m=2, w=2)`, `EXTRA_B0_GFX +0xe718=0x1`, crashlog нетронут `0xef`), `IOMAP_DUMMY = 52` (`slots={0:1, 11:2, 20:2, 46:24, 58:23}`), `IOMAP_SINK = 4` (`slots={20:2, 23:1, 24:1}`).
  - На сообщении `ep 0x21 0x0086000000000000` **`GFX1` впервые проснулась и приняла команду в диспетчере**, поймав `CLHE v771` Data Abort в `task=2` (`PC = 0xfffffc000002b29c`, `ESR = 0xfffffc0096000004`, **`FAR = 0x4ad0`**, `x0 = 0x0`, `x1 = 0x86000000000000`): сообщение `0x86` кодирует **44-битный FWVA** в младших битах `[43:0]` (как `0x81 INIT`), и из-за нулевого указателя `GFX1` упала на `[0x0 + 0x4ad0]` ещё до отправки `0x0083000000000011`.
- **Обновлён `gpu-init-probe` v23 (Этап 5l — `BUF_86` 256 КБ + порядок `0x83` → `0x86(BUF_86)` → `post-0x86`, 2026-12-04):**
  - Выделено **656** страниц RAM (`10.25 МиБ`, `L2_0_RAM_PAGES = 506`, `MAX_L3_SLOT = 624`): добавлен нулевой буфер `BUF_86` (`16` стр. = `256 КБ`) в `L2[0]`.
  - В Step 5 сначала отправляется `0x0083000000000011` на `GFX1`, затем `(0x86 << 48) | (BUF_86_FWVA & ((1 << 44) - 1))` и контрольный `post-0x86` doorbell `0x0084000000000011` (с опцией `--no-kick-86`). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v23 (Этап 5l, IMG_2917/IMG_2918, 2026-12-04 — источник `x0=0` найден: `INIT_GFX1 + 0xb0` = NULL!):**
  - Все 13 статических слотов `sgx`/`sapt` вновь отработали чисто (`MMU_FSTS = 0`, `MMU_FADR = 0`, `SAPT_ERR = 0x0000010d`, `GFX` без крашей `DevCtrl CH1A0: GFX(r=2, m=2, w=2)`, `IOMAP_DUMMY = 52`, `IOMAP_SINK = 4`, `53/61` без изменений).
  - `GFX1` приняла `0x0083000000000011` без крашей (`gfx1_r = 0`), а на `0x00860c2000978000` (`BUF_86` в битах `[43:0]`) поймала ровно тот же `CLHE v771` (`PC = 0xfffffc000002b29c`, `ESR = 0xfffffc0096000004`, `FAR = 0x4ad0`, `x0 = 0x0`, `BUF_86` нетронут) — подтверждено, что `x0 = 0` приходит из `INIT_GFX1 + 0xb0` (которое равно `NULL` на `GFX1`, в отличие от заполненного `INIT_GFX + 0xb0 = EXTRA_B0_GFX`).
- **Обновлён `gpu-init-probe` v24 (Этап 6a — первая отправка живой Compute-очереди `TX CL_0` + `0x86(BUF_86)` на `GFX`, 2026-12-04):**
  - Убраны зонды `0x83`/`0x86` с `GFX1` (оба ASC остаются чистыми на 13 окнах `sgx`/`sapt`). Выделено **664** страницы (`10.38 МиБ`, `L2_0_RAM_PAGES = 514`, `MAX_L3_SLOT = 634`): добавлен регион `CMDQ_CL` (`8` стр. = `128 КБ`) с `CommandQueueInfo`, указателями и буферами.
  - В Step 5 на `GFX` отправляется `RunCmdQueueMsg` (`queue_type=2` Compute) в очередь `CL_0` (`CH_RING_GFX` слот 2) с дверным звонком `0x0083000000000002`, а затем `0x86(BUF_86)` уже на `GFX` (где `+0xb0` указывает на `EXTRA_B0_GFX`); в Step 6 добавлен вывод `CL0(r, m, w)`, добавлены опции `--no-tx-cl` и `--no-kick-86`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v24 (Этап 6a, IMG_2921/IMG_2922, 2026-12-04 — ДВОЙНОЙ ПРОРЫВ: `GFX1(r=1)` И `CL0(r=1)` С НУЛЁМ КРАШЕЙ!):**
  - **ZERO крашей (`rx=2 crash=[]`), оба `CPU_STS = 0x6e`, `MMU_FSTS = 0`, `MMU_FADR = 0`, `SAPT_ERR = 0x0000010d`, оба crashlog-а нетронуты (`0xef fill`), все 13 статических окон `sgx`/`sapt` чисты.**
  - **`DevCtrl CH1A0: GFX(r=2, m=2, w=2) GFX1(r=1, m=1, w=1) CL0(r=1, m=1, w=1)`:**
    - `GFX` приняла первую Compute-очередь `CL_0` (`CH_STATE_GFX +0x400=0x1, +0x410=0x1`) и записала `REG_B_GFX +0x328=0x100000000, +0x340=0xabcdabcd00000000` (`+0x344=0xabcdabcd`).
    - `GFX1` впервые проснулась и выполнила свой `DC_Init` (`0x2a`), завершила межархитектурную синхронизацию (`EXTRA_B0_GFX +0xe718=0x100000001`, т.е. `+0xe71c=1`), обновила `HWD_GFX1_481 +0x30=0x1, +0x78=0x1, +0x122e0=0x1` и добавила `+1` обращение в `slot 20` (`IOMAP_DUMMY = 53`, `IOMAP_SINK = 5`, `51/62` без изменений).
- **Обновлён `gpu-init-probe` v25 (Этап 6b — порядок `0x86` → `TX CL_0` и первая реальная Compute-команда `WorkCommandCP`, 2026-12-04):**
  - `GFX 0x86(BUF_86)` теперь отправляется ДО `TX CL_0`, а перед `TX CL_0` логируются `(gfx1_r, e71c, rb344)` — так видно, кто именно разбудил `GFX1`, и Compute-очередь уходит уже после полной инициализации обоих ASC.
  - В `CMDQ_CL` заполнены страницы `CommandQueuePointers` (`cpu_wptr=1, rb_size=0x100`), `rb[0]`, `GPUContextData`, `EventControl`, `WorkCommandCP` (G14X+) и минимальная 20-байтная микропоследовательность (`Write32Cmd(CMDQ_CL + 0x1C800, 0x1337C0DE)` + `EndCmd`) с отправкой `head=1` в `CL_0`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v25 (Этап 6b, IMG_2923/IMG_2924, 2026-12-04 — ДОКАЗАНО, ЧТО `GFX1` БУДИТ ИМЕННО `TX CL_0`):**
  - Строка перед `TX CL_0` зафиксировала **`gfx1_r=0, e71c=0, rb344=0x0`** после `GFX 0x86 BUF_86` — то есть `0x86` на `GFX` ничего не меняла.
  - Пробуждение `GFX1` (`GFX1(r=1, m=1, w=1)`), запись `EXTRA_B0_GFX +0xe71c=1`, `REG_B_GFX +0x32c=1 / +0x344=0xabcdabcd`, `HWD_GFX1_481 +0x30/+0x78/+0x122e0=1` и `CL0(r=1, m=1, w=1)` вызвала именно **`TX CL_0` (`0x0083000000000002`)** с нулём крашей (`rx=2 crash=[]`, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, `IOMAP_DUMMY=53`, `IOMAP_SINK=5`, `51/62` без изменений, `CMDQ_CL` не затронут).
- **Обновлён `gpu-init-probe` v26 (Этап 6c — 4-слотовый зонд `TX CL_0` для `CMDQ_CL`, 2026-12-04):**
  - `GFX 0x86` переведена в опциональный режим (`--kick-86`).
  - `TX CL_0` (`0x0083000000000002`) последовательно проверяет до 4 слотов кольца за один холодный старт (`s0` packed `t=2` → `s1` повтор после пробуждения `GFX1` → `s2` выровненный 8Б `t=2` → `s3` выровненный 8Б `t=0`) и сразу останавливается при первом изменении в `CMDQ_CL`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v26 (Этап 6c, IMG_2925/IMG_2926, 2026-12-04 — ВХОД В ДИСПЕТЧЕР ВЫЧИСЛЕНИЙ `GFX`!):**
  - `s0` (`+0x00`) разбудил `GFX1` (`cl0_r=1, gfx1_r=1`), `s1` (`+0x40`, packed `addr@+0x04`) штатно вычитан без захода в `CMDQ_CL` (`cl0_r=2`), а **`s2` (`+0x80`, выровненный 8Б `cmdqueue_addr` по `+0x08`) впервые запустил реальный планировщик Compute в `GFX`**: `CL0(r=2, m=3, w=3)`, `FWSTS_GFX +0x8 = 0x100000000`, `MMU_FSTS = 0`, `SAPT_ERR = 0x0000010d`, `GFX1` без крашей (`0xef`).
  - `GFX` поймала `CLHE v771` Data Abort в планировщике (`task=2`, `PC = 0xfffffc0000013b30`, `ESR = 0x96000004`, **`FAR = 0x0`**, стек `0x13b30 <- 0x271d4 <- 0x29c14 <- 0x24e30 <- 0x2be88`): в G17 поля `CommandQueueInfo` сдвинуты на `-8` байт (`+0x30` маска приоритета вместо `+0x38`, `+0x98` `gpu_context_addr` вместо `+0xa0`, где у нас был `0`).
- **Обновлён `gpu-init-probe` v27 (Этап 6d — G17 сдвиг `-8` байт в `CommandQueueInfo` + 3 слота `TX CL_0`, 2026-12-04):**
  - В `init_cmdq_cl()` поля `CommandQueueInfo` перенесены на точные смещения G17 (`+0x24 = -1`, `+0x30 = 0xffffffffffff0000`, `+0x38 = 1`, `+0x40 = 1`, `+0x44 = -1`, `+0x48 = 1`, `+0x4c = -1`, **`+0x98 = gpu_context_addr`** + fallback `+0xa0/+0xa8`).
  - `TX CL_0` сокращён до 3 слотов (`s0 wake t=2`, `s1 align8 t=2`, `s2 align8 t=0`), а в `parse_clhe_crashlog()` добавлен вывод `x8..x11`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v27 (Этап 6d, IMG_2927/IMG_2928, 2026-12-04 — ТОЧНЫЙ ШАГ TX-КОЛЬЦА `0x18` = 24 БАЙТА!):**
  - Дамп `x8..x11` в `IMG_2928` (`x8 = CH_STATE_GFX[CL_0]`, `x9 = REG_B_GFX`, **`x10 = CH_RING_GFX[CL_0] + 0x30`**, `x11 = 2`, `x5 = 2`) и смена `x3: 0x9c → 0x0` однозначно доказали, что шаг записи в TX-кольце `CL_0` равен **`0x18` (24 байта)**, а не `0x40` (64 байта): по `+0x00` лежит 64-битный адрес `CMDQ_CL` (`x0`), по `+0x08` — параметры (`x1`), по `+0x10` — `queue_type = 2` (`x5`), по `+0x16` — 16-битное поле `x3`. Из-за прежнего шага `0x40` в слоте `2` по `+0x30` лежали нули (`x0 = 0`, `FAR = 0`).
- **Обновлён `gpu-init-probe` v28 (Этап 6e — точные 24-байтные записи `TX CL_0`, 2026-12-04):**
  - Введён `TX_RING_STRIDE = 0x18`: `enqueue_tx_cl0_slot()` теперь пишет ровно 24-байтный `RunCmdQueueMsg` (`CMDQ_CL` по `+0x00`, `head=1` по `+0x08`, `ev=0` по `+0x0c`, `type=2` по `+0x10`, `new=1` по `+0x14`) прямо в слот 0 (`+0x00`) и слот 1 (`+0x18`). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v28 (Этап 6e, IMG_2929/IMG_2930, 2026-12-04 — РАСКРЫТ ТОЧНЫЙ ФОРМАТ 24-БАЙТНОЙ ЗАПИСИ `TX CL_0`: УКАЗАТЕЛЬ ПО `+0x08`, ТИП ПО `+0x10`):**
  - `GFX` сразу зашла в диспетчер на нулевом слоте (`TX CL_0 s0 24B t=2`, `x10 = CH_RING_GFX[CL_0] + 0x00`, `x11 = 0x2`, `CL0(r=0, m=1, w=1)`), а `GFX1` штатно отработала без крашей (`GFX1(r=1, m=1, w=1)`, `HWD_GFX1_481 chg=3`, `EXTRA_B0_GFX +0xe718=0x100000001`, `REG_B_GFX +0x340=0xabcdabcd00000000`, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`).
  - Краш `GFX` в `Crg8` (`PC = 0xfffffc0000013b30`, `ESR = 0x96000004`, **`FAR = 0x1`**, `x0 = 0x1`, `x1 = 0x1`, `x3 = 0x0`, `x5 = 0x2`) однозначно доказал точную раскладку 24-байтной записи `TX` на G17: по **`+0x08` (`u64`)** лежит указатель очереди `CMDQ_CL` (загружается в `x0` и сразу разыменовывается по `PC=0x13b30` — поэтому при `head=1` по `+0x08` получили `FAR=0x1`), по **`+0x10` (`u32`)** лежит тип очереди `2` (`x5=2`), по `+0x14` (`u16`) флаг/счётчик `1`, по `+0x16` (`u16`) поле `x3`, а `+0x00..+0x07` занимает заголовок/метаданные (`u32, u32`).
- **Обновлён `gpu-init-probe` v29 (Этап 6f — указатель `CMDQ_CL` по `+0x08` + сводка `CMDQ_CL`, 2026-12-04):**
  - В `cl0_steps` (`struct.pack("<IIQIHH", ...)`) адрес `va["CMDQ_CL"]` перенесён на **`+0x08`** при сохранении `type=2` по `+0x10`, `1` по `+0x14`, `0` по `+0x16` (3 слота: `s0`, `s1`, `s2` с `not crash_seen` и остановкой при `cmdq_chg > 0`).
  - В Step 6 добавлена компактная строка `CMDQ_CL: chg=... magic@+0x1c800=...` (если `CMDQ_CL` изменился или записано magic-значение `0x1337c0de`). Проверено `py_compile` и `FakeRam` (`SELF_TEST_V29_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v29 (Этап 6f, IMG_2931/IMG_2932, 2026-12-04 — ПРОШИВКА ВОШЛА В `CMDQ_CL` И ОБРАТИЛАСЬ К ОКНУ `+32 ГБ`!):**
  - `GFX` прошла точку краша `PC = 0xfffffc0000013b30` и **впервые прочитала `CMDQ_CL` (стр. 0 `CommandQueueInfo`)**, дойдя по `0x13b30..0x13b88` (`LR = 0x13b8c`) до функции обслуживания кэша **`PC = 0xfffffc0000048370`** (`x4 = 0x40`, `x0 = x9 = 0xfffffc28009c6100`, `x1 = 0x1f00`, `x8 = 0xfffffc28009c8000`) и поймав `ESR = 0x96000146` (`CM=1`, L2 Translation Fault) по **`FAR = 0xfffffc28009c6100`**. `GFX1` без крашей (`0xef`), `MMU_FSTS = 0`, `SAPT_ERR = 0x0000010d`, все 13 окон `sgx`/`sapt` чисты.
  - Адрес `0xfffffc28_009c6100 = (CMDQ_CL | (1 << 35)) + 0x6100` (`L1=2, L2=1024, L3=625, off=0x2100`) доказал сразу два факта: (1) прошивка G17 работает с буферами очередей через стандартный для UAT **alias `+32 ГБ` (`SHARED_L2[1024..2047]`)**, который ещё не был заполнен; (2) `CommandQueueInfo` использует область длиной **32 КБ (`+0x0000..+0x7fff`, 2 страницы)** и запрашивает кэш на `+0x6100..+0x7fff`.
- **Обновлён `gpu-init-probe` v30 (Этап 6g — зеркало `SHARED_L2[1024..1054]` `+32 ГБ` + 32 КБ `CommandQueueInfo`, 2026-12-04):**
  - Добавлено `SHARED_L2_ALIAS_OFFSET = 1024`: в `setup_handoff_uat_and_initdata()` записи `SHARED_L2[0..30]` зеркалятся в `SHARED_L2[1024..1054]`, а в `cleanup_uat()` обе половины симметрично обнуляются.
  - `CMDQ_CL` расширен с `8` до **`9` страниц** (`144 КБ`, всего `665` страниц RAM): страницы `0..1` (`+0x0000..+0x7fff`) целиком выделены под 32 КБ `CommandQueueInfo` (стр. `1` чистая), а `CommandQueuePointers`..`MicroSequence` (с целью `magic@+0x20800 = 0x1337c0de`) сдвинуты на `Pages 2..8`. Проверено `py_compile` и `FakeRam`/`FakeDevMem` (`SELF_TEST_V30_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v30 (Этап 6g, IMG_2933/IMG_2934, 2026-12-04 — ПЕРВЫЕ ЗАПИСИ ПРОШИВКИ В `CMDQ_CL` И ВХОД В `WorkCommandCP`!):**
  - Зеркало `SHARED_L2[1024..1054]` полностью убрало L2-ошибку кэша (`SHARED_L2 nz=62 chg=62`): **`GFX` впервые записала данные в `CMDQ_CL` (`chg=2 | +0x18=0x1009d4000, +0x8030=0x1` — установила `CommandQueueInfo +0x1c=1` и `CommandQueuePointers +0x30=1`), забрала `rb[0]` и вошла в обработчик `WorkCommandCP`** (`Ccst[task=2]: 0x48370 <- 0x12ad4 <- 0x13c10 <- 0x271d4 <- 0x29c14 <- 0x24e30`), `GFX1` без крашей (`0xef`), `MMU_FSTS = 0`, `SAPT_ERR = 0x0000010d`, все 13 окон `sgx`/`sapt` чисты.
  - Точный дамп `Crg8` (`PC = 0xfffffc0000048370`, `LR = 0x12ad8`, `ESR = 0x96000144`, **`FAR = 0x9d900000000000`**, `x0 = 0x9d900000000000`, **`x1 = 0xc8`**) однозначно доказал два отличия G17: (1) в `CommandQueueInfo` по `+0x18/+0x1c` лежат 32-битные поля (`u32`, без 4-го указателя); (2) в **`WorkCommandCP`** выровненный 64-битный адрес `event_control_addr` (размером `0xc8` байт) лежит по **`+0x010`**, а не `+0x014` (`0x009d9000_00000000` возникло из-за чтения со смещения `+0x010` при записи адреса на `+0x014`).
- **Обновлён `gpu-init-probe` v31 (Этап 6h — точный `WorkCommandCP +0x010` и очистка `CommandQueueInfo +0x18`, 2026-12-04):**
  - В `init_cmdq_cl()` убрана запись `CommandQueueInfo +0x18`, а на стр. `7` (`WorkCommandCP`) записаны `u32(1)` по `+0x004` и `cmdq_va + 0x19000` по **`+0x010`** (`event_control_addr`). Проверено `py_compile` и `FakeRam` (`SELF_TEST_V31_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v31 (Этап 6h, IMG_2935/IMG_2936, 2026-12-04 — ПРОЙДЕНА `WorkCommandCP +0x010`, ПЕРЕХОД К СПИСКУ `Page 4`!):**
  - Исправление `WorkCommandCP +0x010` полностью сняло ошибку кэша `Notifier` (`0x12ad4 -> 0x48370`): `GFX` чисто записала в `CMDQ_CL` `+0x18=0x100000000` (`+0x1c=1`) и `+0x8030=0x1`, а затем перешла в `0x12c10 -> 0x193ac` с аргументами `x0=0x2` (Compute), `x1=0xfffffc20009d0000` (стр. `4` `NotifierList`/`JobList` из `CommandQueueInfo +0x10`), `x2=0xfffffc20009d9000` (`Notifier`), `x3=0x0`, где поймала чтение пустого (`0, 0`) узла списка (`x8=0x0`, **`FAR = 0x8`**, `ESR = 0x96000004`). `GFX1` без крашей (`0xef`), `MMU_FSTS = 0`, `SAPT_ERR = 0x0000010d`, все 13 окон `sgx`/`sapt` чисты.
- **Обновлён `gpu-init-probe` v32 (Этап 6i — кольцевой пустой `ListHead` на стр. 4 `+0x10000`, 2026-12-04):**
  - На стр. `4` (`CMDQ_CL + 0x10000`) записан пустой самозамкнутый `ListHead` (`+0x00 = +0x08 = cmdq_va + 0x10000`), стр. `4` добавлена в `exp_pages["CMDQ_CL"]`, а консольный семпл `CMDQ_CL` расширен до `5` смещений. Проверено `py_compile` и `FakeRam` (`SELF_TEST_V32_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v32 (Этап 6i, IMG_2937/IMG_2938, 2026-12-04 — ПРОДВИЖЕНИЕ ДО `PC=0x193d0`):**
  - Заполнение `+0x00/+0x08` на стр. `4` продвинуло `GFX` с `PC = 0x193ac` на `+0x24` байта до **`PC = 0xfffffc00000193d0`** (`LR = 0x12c14`, `ESR = 0x96000004`, `FAR = 0x8`, `x8 = 0x0`, `x9 = 0x0`, **`x10 = 0xff630000`**, `x11 = 0x1`), `CMDQ_CL` чисто (`+0x18=0x100000000`, `+0x8030=0x1`), `GFX1` без крашей (`0xef`), `MMU_FSTS = 0`, `SAPT_ERR = 0x0000010d`, все 13 окон `sgx`/`sapt` чисты.
  - Значение `x10 = 0xff630000 = (0 - 0x009d0000) & 0xffffffff` доказало, что `Page 4 +0x00` разыменовывается как указатель на подструктуру (где по `+0x08` читается 32-битный счётчик), а поля `+0x10/+0x18` на `Page 4` всё ещё были нулями (`x8=x9=0`).
- **Обновлён `gpu-init-probe` v33 (Этап 6j — 4 подструктуры на `Page 4` `+0x10100..+0x10400`, 2026-12-04):**
  - В `Page 4` по `+0x00/+0x08/+0x10/+0x18` записаны четыре отдельных указателя на чистые нулевые области внутри `Page 4` (`+0x10100..+0x10400`). Проверено `py_compile` и `FakeRam` (`SELF_TEST_V33_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v33 (Этап 6j, IMG_2939/IMG_2940, 2026-12-04 — РАСКРЫТА ДВОЙНАЯ ЦЕПОЧКА УКАЗАТЕЛЕЙ `0x193ac -> 0x193b0 -> 0x193d0`!):**
  - `GFX` прошла `PC = 0x193ac` и остановилась ровно на 1 инструкцию дальше по **`PC = 0xfffffc00000193b0`** (`FAR = 0x0`, `x8 = 0x0`, `x9 = 0xfffffc20009d9100`, `x10 = 0x1`), `CMDQ_CL` чисто (`+0x18=0x100000000`, `+0x8030=0x1`), `GFX1` без крашей (`0xef`), `MMU_FSTS = 0`, `SAPT_ERR = 0x0000010d`, все 13 окон `sgx`/`sapt` чисты.
  - Сравнение `v31` (`0x193ac, FAR=0x8`), `v33` (`0x193b0, FAR=0x0`) и `v32` (`0x193d0, FAR=0x8, x10=0xff630000`) полностью восстановило цепочку: **`Page 4 +0x00 -> pA` (`0x193ac` читает `pA +0x08`), `pA +0x08 -> pB` (`0x193b0` читает `*(u32*)(pB +0x00)`), после чего при `pB` на нулях продолжается проход в `0x193d0`**.
- **Обновлён `gpu-init-probe` v34 (Этап 6k — двухуровневая связка `pA +0x08 -> pB` на `Page 4`, 2026-12-04):**
  - На `Page 4` проложена полная связка `Page 4 +0x00 -> pA (+0x10100)`, **`pA +0x08 (+0x108) -> pB (+0x10200, чистое нулевое u32)`**, плюс чистые нулевые цели для `pA +0x10/+0x18` и `Page 4 +0x08/+0x10/+0x18` (`+0x10300..+0x10700`). Проверено `py_compile` и `FakeRam` (`SELF_TEST_V34_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v34 (Этап 6k, IMG_2941/IMG_2942, 2026-12-04 — ЦЕПОЧКА ИДЁТ ЧЕРЕЗ `Page 4 +0x08` (`pC`), А НЕ `+0x00`!):**
  - При заполненном `pA +0x08` краш повторился ровно на `PC = 0xfffffc00000193b0` (`FAR = 0x0`, `x8 = 0x0`, `CMDQ_CL +0x18=0x100000000, +0x8030=0x1`, `GFX1`/`MMU_FSTS`/`SAPT_ERR`/13 окон `sgx`/`sapt` чисты), тогда как в `v32` (при ненулевом `Page 4 +0x08`) точка `0x193b0` была пройдена до `0x193d0`.
  - Это математически доказало, что `0x193a8` загружает **`Page 4 +0x08` (`pC`)**, затем `0x193ac` берёт **`pC +0x08` (`pB_clean`)**, а `0x193b0` читает `*(u32*)(pB_clean +0x00)`.
- **Обновлён `gpu-init-probe` v35 (Этап 6l — связка `pC +0x08 -> pB_clean` на `Page 4`, 2026-12-04):**
  - На `Page 4` проложена связка **`pC (+0x10300) +0x08 (+0x308) -> pB_clean (+0x10800, нулевое u32)`** и чистые нулевые цели `pC +0x10/+0x18 -> +0x10900/+0x10a00`. Проверено `py_compile` и `FakeRam` (`SELF_TEST_V35_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v35 (Этап 6l, IMG_2943/IMG_2944, 2026-12-04 — НУЛЕВОЙ КРАШ НА ПОЛНОЙ ОТПРАВКЕ `CL_0` И `gpu_rptr = 1`!):**
  - **ZERO крашей (`rx=2 crash=[]`), оба `CPU_STS = 0x6e`, оба crashlog-а нетронуты (`unwritten 0xef`), `MMU_FSTS = 0`, `SAPT_ERR = 0x0000010d`, все 13 окон `sgx`/`sapt` чисты (`50/62` без изменений).**
  - **`DevCtrl CH1A0: GFX(r=2, m=2, w=2) GFX1(r=1, m=1, w=1) CL0(r=1, m=1, w=1)`**, **`CMDQ_CL: chg=8`**: прошивка записала `CommandQueueInfo +0x1c=1`, сдвинула **`CommandQueuePointers.gpu_rptr = 1` (`+0x8000=0x1`)** и `+0x8030=0x1`, привязала `Notifier` (`+0x10000=0xfffffc20009d9000`) и `pA +0xa0 = Notifier +0x98` (`+0x101a0=0xfffffc20009d9098`). Однако `magic@+0x20800` остался `0x00000000` (остальные 3 записи в `CMDQ_CL` не поместились в консольный лимит 5, а `MicroSequence` ещё не запустилась).
- **Обновлён `gpu-init-probe` v36 (Этап 6m — полный дамп изменений `CMDQ_CL` до 16 + тест `s1`/`s2` (`tag=2`), 2026-12-04):**
  - Лимит консольного вывода для `CMDQ_CL` увеличен до `16` смещений; добавлены `get_cmdq_cl_changes()` и `append_cmdq_cl_rb1_tag2()`.
  - После `s0` печатается строка `after s0: chg=... magic=... | ...` со всеми изменениями `CMDQ_CL`; если `magic@+0x20800` всё ещё `0`, далее проверяются `s1` (`h=1` пинок) и `s2` (`rb[1]` с `tag=2` на `+0x1D000`). Проверено `py_compile` и `FakeRam` (`SELF_TEST_V36_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результаты `j gp-mmio` v36 (Этап 6m, IMG_2945–IMG_2950, 2026-12-04 — РАСКРЫТЫ ВСЕ 8 ЗАПИСЕЙ `tag=3` И ПРОВЕРЕН `tag=2` БЕЗ КРАШЕЙ):**
  - Все 3 слота (`CL0(r=3, m=3, w=3)`) отработали с **ZERO крашей (`rx=2 crash=[]`, оба crashlog-а нетронуты `0xef`, `MMU_FSTS = 0`, `SAPT_ERR = 0x0000010d`)**.
  - Видны все 8 записей `s0` (`tag=3`): `+0x18=0x100000000`, `+0x8000=0x1`, `+0x8030=0x1`, `+0x10000=Notifier`, `+0x101a0=Notifier+0x98`, **`+0x19090=0x100000000` (`Notifier +0x94=1`), `+0x19098=pA`, `+0x190a0=Page 4`**. То есть `tag=3` привязывает `Notifier` к `Page 4` без запуска `MicroSequence`, `s1` (`h=1` пинок) не дала новых записей, а `s2` (`tag=2`) чисто обновила `+0x1c=2`, `gpu_rptr=2` (`+0x8000=0x2`) и `+0x8030=2` (`magic@+0x20800=0`).
- **Обновлён `gpu-init-probe` v37 (Этап 6n — перебор `CL_PROBE_TAGS = (0, 1, 4, 5, 6, 7)` на `CL_0`, 2026-12-04):**
  - `write_work_cmd_slot()` последовательно подаёт `tag = 0, 1, 4, 5, 6, 7` (с переносом длинного списка `CMDQ_CL` на 4 элемента на строку и компактной строкой `after tag=...` после каждого шага), чтобы найти тег реального запуска `WorkCommandCP` / `MicroSequence`. Проверено `py_compile` и `FakeRam` (`SELF_TEST_V37_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`). Готово к запуску `j gp-mmio`.
- **Результаты `j gp-mmio` v37 (Этап 6n, 2026-12-04 — `tag=0` чисто, `tag=1` уронил `GFX` в новом обработчике `0x12b78`):**
  - `s0` (`tag=0`, слот `+0x1C000`): без краша, `cl0_r=1`, `rptr=1/0/1`, `chg=8` — те же 8 записей, что дал `tag=3` в v36 (`+0x18`, `+0x8000`, `+0x8030`, `+0x10000=Notifier`, `+0x101a0`, `+0x19090/98/a0`), `magic=0`. То есть эти 8 записей — общая обработка очереди, а не работа конкретного тега.
  - `s1` (`tag=1`, слот `+0x1C800`): **краш `GFX`** (`rx=3 crash=['GFX']`, `CPU_STS=0x6c`), `GFX1` без крашей (`0xef`, `CPU_STS=0x6e`), `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, `CL0(r=1, m=2, w=2)` — команда `tag=1` взята, но не завершена. Теги `4, 5, 6, 7` не проверены (перебор встал на краше).
  - `Crg8`: `PC=0xfffffc0000048370` (тот же хелпер обслуживания кэша, что в v30), **`LR=0xfffffc0000012b7c`** (новое место вызова, в v30 было `0x12ad8`), `ESR=0x96000144`, `FAR=0x0`, **`x0=0x0`, `x1=0xc8`** (тот же размер `0xc8`, что у `EventControl` в v30), **`x19=0xfffffc20009dc800` = адрес `WorkCommand` слота 1**, `x20=CMDQ_CL` (`CommandQueueInfo`), `x21=2` (Compute), `x22=wc+0x8ce`. `Ccst`: `0x48370 <- 0x12b78 <- 0x13c10 <- 0x271d4 <- 0x29c14 <- 0x24e30 <- 0x2be88`.
  - Вывод: `tag` по `+0x000` реально различается прошивкой; для `tag=1` обработчик читает из `WorkCommand` другой указатель на объект размером `0xc8` (не `+0x010`), он у нас `0`. `x22=wc+0x8ce` — структура `tag=1` длиннее `0x800`, то есть шаг слотов `0x800` для неё мал.
- **Обновлён `gpu-init-probe` v38 (Этап 6o — дамп кода прошивки `GFX` + теги `0, 4, 5, 6, 7`, затем `1`, 2026-12-04):**
  - Новый `dump_fw_image()`: сразу после шага 3 (до `INIT`) образ прошивки `GFX` по VA `0xfffffc0000000000..+2 МиБ` переводится через её приватный `TTBR1` (`pg00`, `walk_asc_ttbr1`) и пишется в **`/root/gfx-fw.bin`** (дыры — нули, `fsync`); в лог — число страниц, `sha256` и физические отрезки. По `pg02` код начинается с PA `0x10001180000` (= `IORVBAR`), а не с `0x10001014000` из таблицы `ASCS`. Флаги: `--fw-dump PATH`, `--no-fw-dump`.
  - `CL_PROBE_TAGS = (0, 4, 5, 6, 7, 1)`: падающий `tag=1` последним.
  - Проверено `py_compile` и фейковым `/dev/mem` с 3-уровневой таблицей, дыркой и двумя отрезками PA (`SELF_TEST_V38_OK`); конвейер разбора на macOS проверен (`llvm-objcopy -I binary` → `llvm-objdump --adjust-vma=0xfffffc0000000000`). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
  - После запуска снять оба файла: лог как обычно и `sudo python3 work/tools/read-linux-log.py --src /root/gfx-fw.bin --out work/fw/gfx-fw.bin` (`work/fw/` в `.gitignore`). По дампу дизассемблировать `0x12a00..0x12c00` и `0x13b00..0x13c20`, чтобы прочитать точные смещения полей `WorkCommand` для каждого тега вместо подбора по крашам.
- **Прогон v38 (2026-12-04): дамп прошивки `GFX` получен (`work/fw/gfx-fw.bin`, 70 стр., sha256 `0d5f052093dfd444`), лог v38 ещё не снят** (в `results/` пока лог v37).
  - Статический разбор (подробно — `docs/t6050/gpu.md`, раздел «G17 firmware command dispatch»): тег — `u32 wc+0x000`, `switch` `0x126e0` с таблицей в `0x13aa0` (теги `0..0x12`). Размеры команд и смещение указателя на `Notifier` (`0xc8`): тег 0 → `0x9a0`/`+0x10`, **тег 1 → `0x2240`/`+0x20`** (причина краша v37), тег 2 → `0x9e0`/`+0x10`, тег 3 → `0x1040`/`+0x10`, тег 7 → `0x60`/`+0x0c`, тег 9 → `0x88`/`+0x0c`. Тег 4 — барьер (`0x48`, указатель на stamp по невыровненному `+0x04`, ожидание `+0x18`); теги 6, 8, 10, 11, 13, 17 — ошибка.
  - Для тегов 0/1/2/3/7/9 этот проход **только вставляет `Notifier` в отсортированный список ожидания `cqi+0x10`** (`0x19338`) — это и есть те 8 записей v35–v37; сама команда здесь не выполняется.
  - Выполнение compute (`0xc22c`, хвост команды `+0xf50..+0x101d`, указатель `+0xfac` и счётчик `+0xff9`) запускается из `0xebcc` по кольцу, число записей в котором берётся из **аппаратного регистра** `sgx+0x21168+8*i`. Кто заполняет это кольцо — пока не найдено.
  - Прогноз для v38: тег 4 читает `u64 wc+0x04` как указатель, а у нас там `u32 1` → ожидается краш с `FAR=0x1` (проверить по логу).
- **Результаты `j gp-mmio` v38 (Этап 6o, 2026-12-04 — прогноз по дампу подтверждён):**
  - `FW dump GFX: 70 pages (0x118000 B, holes=0) sha256=0d5f052093dfd444`; отрезки: `VA+0x0..+0x50000 = PA 0x10001180000` (код), `VA+0x50000..+0x118000 = PA 0x100027ac000` (данные).
  - `tag=0`: как в v37, чисто (`chg=8`, `magic=0`). `tag=4`: **краш `GFX` ровно как предсказано** — `PC=0xfffffc0000012968` (`ldr w9, [x9]` в обработчике барьера), `LR=0x12960`, `FAR=0x1`, `x9=1` (`u64 wc+0x04` = наш `u32 1`), `x1=0x48` (размер команды), `x19=wc` слота 1. `GFX1`, `MMU_FSTS`, `SAPT_ERR` чистые. Таблица тегов из дампа верна.
  - В дампе до `INIT` все нужные глобальные переменные (`0x1096c8`, `0x108888`, `0x109410`, `0x109e1c`) равны `0` — прошивка заполняет их при `INIT`.
- **Обновлён `gpu-init-probe` v39 (Этап 6p — дамп прошивки после `INIT` + команд, 2026-12-04):**
  - `CL_PROBE_TAGS = (3,)`: только чистая compute-команда (как `s0` v36), чтобы снять состояние без краша.
  - На шаге 8 образ `GFX` снимается повторно в **`/root/gfx-fw-post.bin`** (флаги `--fw-dump-post PATH` / `--no-fw-dump-post`), и в лог печатаются `G[...]`: `0x1096c8` (база счётчиков `+0x21168` исполнительного кольца), `0x108888`, `0x108d10`, `0x109410`, `0x1092a4`, `0x109e1c`, `0x109d88`, `0x108a50`, `0x109a38`. Цель — понять, где лежит кольцо, из которого `0xebcc` запускает `0xc22c` (наша память `InitData` или окно `sgx`), и кто его наполняет.
  - Проверено `py_compile` и фейковым `/dev/mem` (`SELF_TEST_V39_OK`), выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
  - После запуска снять лог и второй дамп: `sudo python3 work/tools/read-linux-log.py --src /root/gfx-fw-post.bin --out work/fw/gfx-fw-post.bin`.
- **Результаты `j gp-mmio` v39 (Этап 6p, 2026-12-04 — чистый прогон, но глобальные переменные из DRAM не читаются):**
  - `tag=3`: без крашей (`rx=2 crash=[]`, оба `CPU_STS=0x6e`, crashlog-и `0xef`, `MMU_FSTS=0`, `SAPT_ERR=0x10d`), `CL0(r=1,m=1,w=1)`, те же 8 записей `CMDQ_CL`, `magic=0`.
  - `FW dump GFX post` (`/root/gfx-fw-post.bin` → `work/fw/gfx-fw-post.bin`, sha `39c63bf0a8f68127`): код без изменений, страницы данных `0x50000..0x58000`, `0x74000`, `0x90000`, `0xb4000`, `0xfc000..0x10c000` изменились, но **вся страница глобальных переменных `0x108000..0x10bfff` нулевая и до, и после**, все `G[...] = 0`. Вывод: «горячие» глобальные переменные живут в некогерентном кэше ASC и в DRAM не выталкиваются (после остановки и выключения домена теряются). Читать их через `/dev/mem` бесполезно.
  - Статически: `[0x1096c8]` — база **аппаратного окна AGX** (`sgx` слот 17, `0x2300000000`, `0x21500`); прошивка пишет и читает через неё регистры `+0x10398`, `+0x14008`, `+0x1a800`, `+0x1c860/870/878` (пишется `(id<<8)|1`), `+0x21140`, `+0x21168+8*i` (счётчики кольца событий), `+0x21230`, `+0xc020/c078/c0f0/c0f8/c120`.
  - Кольцо, которое обрабатывает `0xebcc` → `0xc22c`, — это **кольцо событий от железа GPU** (число записей берётся из `sgx+0x21168+8*i`), а `0x153f8` (из `0x27a98`) берёт указатель на текущую compute-команду (размер `0x1040`) прямо из регистра `sgx+0xc0f0`. Значит, compute-команду исполняет аппаратная очередь GPU, а не прошивка; MicroSequence в старом понимании Asahi тут, видимо, нет.
  - Объект аппаратной задачи для команды вершин (тег 0) готовит `0x25c04`: колбэк `0x16a7c` (или `0x17cd4`, если `[cfg+0x283e]==3`) — он вызывает «пинки» `0x201fc`/`0x1ffa0`/`0x1fddc`.
  - Следующий шаг — статический: найти, кто и при каком условии пишет адрес команды в аппаратную очередь (`sgx+0xc0xx` / `+0x1c8xx`) для compute, и какие поля команды `0x1040` для этого нужны. Новый прогон на железе до этого не нужен.
- **Статический разбор очереди compute (2026-12-04, без запуска на железе; подробно — `docs/t6050/gpu.md`, «Submission model»):**
  - INIT-обработчик `0x21750`: проверяет magic и копирует `0xc8` байт InitData в `0x108890` → `G[0x108888] = InitData+0x18 = REG_B`; `u32 InitData+0x2c` должен быть ненулевым.
  - Главный цикл `0x29a8c` раздаёт биты событий из `0x1089e8` по таблице `0x782e8`: `0x2000000/0x1000000/0x800000` → `0x267c4` (дверные звонки хоста, наш TX-путь), `0x200000` → `0x25c04` (прерывание GPU), `0x80000000` → `0x27a98` (ошибки).
  - **Аппаратные слоты очередей** (таблица `0xb94d0`, до `0x80` слотов) управляются командами в той же очереди: **тег 15** (`0x88` B) регистрирует слот (`slot=u16 +0x18`, `addr=u64 +0x08`, `a=u32 +0x04`, `b'=u32 +0x1e`, `pipe=u32 +0x22 < 3`, `u32 +0x1a != 0`) и при `G[0x109e1c]==0` пишет `sgx+0x103a8=slot`, `sgx+0x21008 = (addr & 0x7ffffffffe0) | a<<48 | (3*(4-b')-2)<<54 | (1+pipe)<<60`; **тег 14** (`0x18` B: `slot=u16 +0x04`, `n=u16 +0x06`) — звонок `sgx+0x21018=n`; **тег 16** освобождает слот.
  - **Кольца событий GPU → прошивка**: 4 дескриптора по `0x20` B в **`HWDATA_0 + 0x2740`** (`+0x00` активен, `+0x08` VA кольца, `+0x10` число записей, `+0x14` шаг, `+0x18` индекс аппаратного кольца `i`, `+0x1c` индекс чтения); счётчик записи `sgx+0x21168+8*i`, база `sgx+0x21148+8*i = (addr & mask) | count<<48 | 1`. **У нас эта область нулевая — прошивка события железа не принимает.**
  - Итог: теги 0–3 (вершины/фрагменты/compute) — это записи о работе, привязанные к уведомлениям; саму работу исполняет аппаратная очередь, которую регистрирует тег 15 и «звонит» тег 14, а о прогрессе прошивка узнаёт из колец событий в `HWDATA_0+0x2740`.
- **Обновлён `gpu-init-probe` v40 (Этап 7a — кольца событий GPU + регистрация аппаратного слота тегом 15, 2026-12-04):**
  - Новые регионы в конце карты (старые VA не сдвинулись, `CMDQ_CL` по-прежнему `0xfffffc20009c0000`, всего `670` страниц): `EVRING` (4 стр., `0xfffffc20009ec000`, по кольцу на страницу) и `HWQ` (1 стр., `0xfffffc2000a04000`).
  - `HWDATA_0 + 0x2740`: 4 дескриптора колец событий (`+0x00` = `+0x08` = VA кольца, `+0x10 = 64` записей, `+0x14 = 0x40` шаг, `+0x18 = i` (0..3), `+0x1c = 0`).
  - `CL_PROBE_TAGS = (15,)`: вместо compute в `CL_0` уходит команда с тегом 15 (`0x88` B): `+0x04 a=6` (догадка), `+0x08 = HWQ`, `+0x10 = CMDQ_CL` (догадка), `+0x18 slot=0`, `+0x1a = 1`, `+0x1e b'=1` (догадка), `+0x22 pipe=2` (compute), `+0x26 = 0`. Звонка (тег 14) пока нет.
  - Снимок AGX-регистров, которые читает сама прошивка (`sgx+0x21000..0x21240`, `+0xc020/c120/c128`; `0xc0f0/0xc0f8` исключены — `0xc0f8` читается с выталкиванием): `AGX before` после загрузки ASC и `AGX after` на шаге 6 (в консоль — только изменившиеся). Отключается `--no-agx-peek` (если чтение регистров вдруг повесит систему).
  - Ожидания: при `G[0x109e1c]==0` прошивка запишет дескриптор слота в `sgx+0x21008` и маски `+0x21068..0x21080` — проверяем по `AGX after` (`+0x21038/+0x21040`, `+0x210e8..`); `CL0 r` и `rptr` покажут, принята ли команда; возможна реакция на кольца событий (`EVRING` в шаге 8).
  - Проверено `py_compile` и самотестом на фейковых RAM и `/dev/mem` с настоящими `setup_handoff_uat_and_initdata()` и `init_cmdq_cl()` (`SELF_TEST_V40_OK`). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результат v40 (2026-12-04):** регистрация аппаратного слота сработала. После тега 15 в AGX: `sgx+0x21008 = 0x31c6042000a04001` (адрес `HWQ`, `a=6`, `b=7`, `pipe+1=3`), маска `+0x21038 = 1`, `+0x21100 = 0x4000000000000000`, `+0x211c0 = 0x11`, базы колец событий `+0x21148..0x21160 = 0x400420009ec001 / …9f0001 / …9f4001 / …9f8001` (VA, `64<<48`, бит 1). Значит, `G[0x109e1c] == 0` (режим аппаратных очередей), а дескрипторы в `HWDATA_0+0x2740` приняты. Ещё изменились `+0x21010` (→0), `+0x21020` (→`0xffffffffff`), `+0x21028` (→`0x7fffffffff`), `+0x211c8/+0x211d0` (1→0), `+0x211e0` (→`0x3fffffffffffff`). Потом GFX упала: сброс кэша `0x2c8f8` с `x0=0`, `x1=0x88` (`PC=0x48370`, `LR=0x135e4`), GFX1 чистая, `MMU_FSTS=0`, `EVRING`/`HWQ` не тронуты.
  - Причина (статически, `work/tools/fwlib.py` над `work/fw/gfx-fw.dis`): после записи в регистры тег 15 идёт в `0x135a0` и при `u64 +0x3e != -1` привязывает контекст: индекс `u32 +0x46` в таблице `0x5f7a0` (по `0xf0`), сравнение `+0x3e` с `+0x08` записи, затем сброс кэша и чтение объекта `0x88` по указателю `+0x36` (его `+0x08`, `+0x10`, `+0x7c`). У нас было `+0x3e = 0` и `+0x36 = NULL`. Остальной хвост тега 15: `u32 +0x32` (индекс, ещё бит в `sgx+0xd8f0`), `ptr +0x6e` → объект `0x90` (`+0x76`, `+0x7e`, `+0x82`), `u32 +0x62/+0x66` → `sgx+0xd800=0x100` и бит в `sgx+0xd8f0`, `u32 +0x6a` → флаг в таблице `0x5c428`, `u32 +0x52` → блок `0x12f74`. При нулях эти шаги пропускаются, команда возвращает 1.
- **Обновлён `gpu-init-probe` v41 (Этап 7b — исправленный тег 15 + звонок тегом 14, 2026-12-04):**
  - В команде тега 15 `u64 +0x3e = -1` (без привязки контекста); `+0x36`, `+0x52`, `+0x62`, `+0x6a`, `+0x6e` остаются нулями.
  - `CL_PROBE_TAGS = (15, 14)`: после того как тег 15 принят, вторая запись в `CL_0` (слот `+0x800` на странице 7) с тегом 14 (`0x18` B, `0x12ae8`): `u16 +0x04 = 0` (слот), `u16 +0x06 = n` → `sgx+0x103a8 = slot`, `sgx+0x21018 = n`. `n` задаётся `--hwq-kick` (по умолчанию 1; `--hwq-kick 0` — звонок без записей). Кольцо `HWQ` пока нулевое: смотрим, что GPU сделает с нулевой записью (событие в `EVRING`, `MMU_FSTS`, `+0x21168..` счётчики записи, `AGX after`).
  - Новый вспомогательный модуль `work/tools/fwlib.py` (разбор `gfx-fw.dis`: `show`, `fstart`, `callers`, `branches_to`; кэш `gfx-fw.dis.pkl` рядом с дизассемблером, в `work/fw`, вне git).
  - Проверено `py_compile` и самотестом байтов команд и раскладки слотов (тег 15 в `+0x0000`, тег 14 в `+0x0800`, `cpu_wptr=2`). Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результат v41 (2026-12-04):** краша нет. Тег 15 с `+0x3e = -1` прошёл до конца, тег 14 (`slot 0`, `n = 1`) тоже принят (`CL0 r=2`, обе ASC живы, `CPU_STS=0x6e`, `MMU_FSTS=0`). Запись в `HWQ` была нулевой: событий нет (`+0x21168..0x21180 = 0`, `EVRING` пуст). Новое в регистрах: `+0x21208: 7 → 4` (сброшены биты 0..1; бит 2 этого регистра проверяют проверки простоя прошивки `0xf4a4`/`0x6888`) и `+0x21010 = 1<<49`.
- **Драйвер macOS (`work/kc/kexts/com.apple.AGXG17X`, с символами; дизассемблер `work/kc/dis/AGXG17X.txt`, вне git):** аппаратные очереди называются **KSM kick queues** (`AGXKSMKickQueue`, 0x80 штук), кольца событий — **`KSMCompletionQueue0..3`**. Тег 15 = `KSMKickQueueConfigUpdate` (`AGXCommandDescriptor::initKSMKickQueueConfigUpdateCommand`), тег 14 = `KSMKickQueueAddKicks` (`KSMKickQueue::addKicks`), есть ещё `KSMKickQueueEntrySignal`. Как драйвер заполняет тег 15 и формат записи очереди (`0x200` B, NOP = тип 2, `ts`, `qid`, приоритет, маска событий, зависимости, payload) — в `docs/t6050/gpu.md`. Главное расхождение с v41: `+0x04 = 0` (у нас было 6), `+0x10` = то же кольцо в адресах прошивки (у нас был `CMDQ_CL`), `+0x46 = -1`, `+0x76/+0x7e = -1`.
- **Обновлён `gpu-init-probe` v42 (Этап 7c — команда NOP в очереди KSM, 2026-12-04):**
  - Тег 15 заполняется как у драйвера: `a=0`, `+0x10 = HWQ`, `+0x46 = -1`, `+0x76 = -1`, `+0x7e = -1` (`+0x3e = -1` с v41).
  - `HWQ` вырос до 8 страниц (256 записей по `0x200`; VA прежний `0xfffffc2000a04000`, всего 677 страниц).
  - Перед тегом 14 в запись 0 кладётся NOP: `w0 = 2 | ts<<2 | qid<<42 | prio<<59 = 0x0800000000000002` (`ts=0`, без зависимостей и флагов событий); лог печатает `HWQ entry 0`. `--hwq-entry zero` возвращает поведение v41, `--hwq-kick N` как раньше.
  - Ждём: событие завершения в `EVRING` (и `+0x1c` индекс чтения в `HWDATA_0+0x2740..`), рост счётчиков `+0x21168..`, изменения в записи `HWQ`.
  - Проверено `py_compile` и самотестом байтов тега 15 и записи NOP. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результат v42 (2026-12-04):** то же, что v41. Тег 15 как у драйвера (`sgx+0x21008 = 0x31c0042000a04001`, `a=0`), NOP (`w0=0x0800000000000002`) и тег 14 (`n=1`) приняты, краша нет, но событий нет (`EVRING` пуст, `+0x21168..=0`), запись NOP не тронута, `+0x21208: 7→4`, `+0x21010 = 1<<49`, `+0x21020 = 0xffffffffff` (похоже на «последний завершённый ts = -1»), `+0x21028 = 0x7fffffffff`. Очередь настроена и «позвонена», но не исполняется.
  - Регистры KSM по драйверу: на очередь `0x21008..0x21028` (выбор очереди через `sgx+0x103a8`), маска включённых `0x21038/40`, включить `0x21068/70`, выключить `0x21078/80`, флаги событий set `0x21108..0x21120` / clear `0x21128..0x21140`. Подробно в `docs/t6050/gpu.md`.
  - Рабочая гипотеза: блок KSM ждёт включения питания GPU, которое делает прошивка по данным питания и частот (в ADT у `sgx` есть `perf-states*`, `cs-perf-states`, 13 состояний), а мы их не передаём; к тому же часть записей прошивки в окна ввода-вывода (слоты `0`, `11`, `20`, `23`, `24`, `46`, `58`) уходит в RAM-заглушку. Статическая PIO-таблица драйвера (20 записей) совпадает с нашими 13 слотами `sgx`, плюс динамические `20/21/18/19/24/23/59/50` (адреса вычисляются при запуске).
  - Новый скрипт `work/tools/kfn.sh` печатает функцию из дизассемблера кекста по подстроке символа.
- **Обновлён `gpu-init-probe` v43 (Этап 7d — регистры KSM во времени, 2026-12-04):** всё как в v42, плюс снимки AGX (с `+0x21018`, `+0x211e8`, `+0x211f0`, всего 37 регистров) после тега 15, через 20 мс после звонка тегом 14 и при проверке тега 14 (~0.25 с), каждый — разница с предыдущим. Цель — отделить изменения от настройки и от звонка и увидеть, меняется ли состояние со временем. Проверено `py_compile` и самотестом печати. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результат v43 (2026-12-04): очередь приняла работу и встала.**
  - Тег 15 сбрасывает очередь: `+0x21010 → 0`, `+0x21020 = 0xffffffffff`, `+0x21028 = 0x7fffffffff`.
  - Через 20 мс после звонка тегом 14: `+0x21010 = 1<<49`, `+0x21208: 7→4` (занято). Дальше, на ~0.25 с и в конце, ничего не меняется.
  - Событий нет, NOP не тронут, краша нет, `MMU_FSTS = 0`.
  - Вывод: KSM зарегистрировал работу, но не выполняет её. Вероятно, ядро GPU не включено или не тактируется: записи прошивки в окна питания/DVFM в v43 уходили в RAM-пустышки.
- **Слоты io_mappings прошивки = таблица регионов кекста** (`acc+0x768`, 60 записей по `0x438`: `+0` флаги, `+4` число, `+8` PA, `+0x208` размер, `+0x430` имя; `AGXAccelerator::configureDevice` и `AGX·PI_300·X·A0·Accelerator(X)::configureDevice`). Слоты, в которые прошивка писала в v43:
  - 0 `AICSWIntRegs` (`0x280414000`): программное прерывание на AP;
  - 11 `PushTelemetryDashboardConfigRegs` (`0x284258000`);
  - 20 `AFRRegs` (`sgx+0x3000000` + i×`0x200000`, по `0x40000`);
  - 23 `AFR DVFM Regs` (`sgx+0xf00000`, `0x10000`);
  - 24 `MGPU DVFM Regs` (`sgx+0xec0000` + k×`0x10000`);
  - 46 `ThrottleStatisticCounterRegs` (`sgx+0xe33800`, `0x49c`);
  - 58 `ThrottleStateCountersCS` (адрес не найден).
  - Полная таблица в `docs/t6050/gpu.md`.
- **Обновлён `gpu-init-probe` v44 (Этап 7e — настоящие регистры питания/DVFM, 2026-12-04):**
  - `--real-mmio` (то есть `j gp-mmio`) теперь отображает и слоты 20, 23, 24, 46 на настоящие адреса выше, сплошным окном от базы.
  - Слоты 0 и 11 остаются пустышками.
  - `--no-power-mmio` даёт поведение v43; `--power-peek` после прогона читает из Linux регистры AFR/DVFM, которые трогает прошивка.
  - Ждём: `+0x21208` обратно в 7, событие в `EVRING`, или сбой прошивки в окне питания.
  - Проверено `py_compile` и `--help`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результат v44 (2026-12-04): GFX1 упал с SError в `AFRRegs`.**
  - Сразу после подтверждения барьера (до DC_Init) GFX1 записал crashlog: `ESR=0xbe000000` (SError), `FAR = l2c_adr = 0x2303050010` = `AFRRegs+0x50010`. Это между экземплярами AFR 0 (`+0..+0x40000`) и 1 (`+0x200000`) по кексту.
  - Значит, раскладка экземпляров AFR у прошивки не такая, как в сплошном окне. Вероятно, шаг она берёт из записи io_mappings.
  - Записи в слоты 23 и 46 дошли до настоящих регистров без видимого сбоя. Слот 24 по-прежнему пишет `1` за пределами своих `0x40000`.
  - GFX жив, `MMU_FSTS=0`. KSM не трогали: до команд дело не дошло.
- **Обновлён `gpu-init-probe` v45 (Этап 7f — где именно прошивка пишет за первым экземпляром, 2026-12-04):**
  - Слот 20 — только экземпляр AFR 0 (`0x40000`) настоящий.
  - Страницы окна 16..47 у слотов 20 и 24 (`+0x40000..+0xbffff`) — каждая на своей странице RAM (`IOMAP_HI`, 64 страницы, всего 741). В логе видно точное смещение каждой записи прошивки за настоящей частью.
  - Проверено `py_compile`, `--help` и самотестом отчёта `IOMAP_HI`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результат v45 (2026-12-04): краша нет, но очередь стоит как прежде.**
  - Обе ASC живы (`crash=[]`). Теги 15 и 14 — как в v43: `+0x21208: 7→4`, `+0x21010 = 1<<49`, событий нет. Настоящие окна AFR0, AFR DVFM и счётчиков KSM не разблокировали.
  - Слот 20 (AFRRegs): прошивка пишет `+0x0 = 0x0001010100000000`, `+0x10 = 1`, `+0x118 = 0x10` каждые `0x10000` (`+0x40000 … +0xb0000` и дальше, в sink). Записи в `+0x0..+0x30000` (настоящие регистры) прошли без сбоя.
  - Слот 24 (MGPU DVFM): `1` в `+0x4000` каждые `0x40000` (`+0x44000`, `+0x84000` и дальше).
  - То есть прошивка перебирает много подблоков со своим шагом, и окно должно повторять её раскладку, а не сплошные физические адреса.
- **Обновлён `gpu-init-probe` v46 (Этап 7g — счёт экземпляров AFR и MGPU DVFM, 2026-12-04):**
  - Своя страница RAM на каждую из 256 страниц окна: слот 20 — `+0x40000..+0x43ffff`, слот 24 — `+0x10000..+0x40ffff`. Настоящая часть слота 24 сокращена до `0x10000`. Всего 1189 страниц.
  - Цель — узнать число экземпляров и сопоставить их со списком физических адресов из кекста.
  - Проверено `py_compile`, `--help` и самотестом отчёта. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результат v46 (2026-12-04): экземпляры посчитаны, шаг = поле размера в io_mappings.**
  - Краша нет, KSM как раньше (`7→4`, событий нет).
  - Слот 20: ровно 16 блоков по `0x10000` (`+0x0..+0xf0000`), в sink пусто. При поле размера `0x40000` это 4 экземпляра AFR по 4 подблока — как в кексте (4 AFR по `0x40000` с шагом `0x200000`).
  - Слот 24: записи в `+0x4000/+0x14000/+0x24000/+0x34000` — 4 экземпляра с шагом `0x10000`. В v44/v45 при поле `0x40000` те же записи шли каждые `0x40000`.
  - Значит, шаг экземпляров прошивка берёт из поля размера `+0x10` в записи io_mappings. В v44 экземпляр 1 MGPU DVFM попадал в AFR DVFM (`sgx+0xf04000`).
- **Обновлён `gpu-init-probe` v47 (Этап 7h — раскладка AFR и MGPU DVFM как у прошивки, 2026-12-04):**
  - Слот 20: 4 экземпляра AFR подряд (окно `i×0x40000` → `sgx+0x3000000 + i×0x200000`), поле размера `0x40000`.
  - Слот 24: `sgx+0xec0000..+0x40000`, поле размера `0x10000`.
  - `IOMAP_HI` сдвинут за них: слот 20 с `+0x100000`, слот 24 с `+0x40000`; всего 805 страниц.
  - Если какого-то экземпляра AFR нет, будет SError, как в v44.
  - Проверено `py_compile` и `--help`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результат v47 (2026-12-04): все записи прошивки в регионы питания/DVFM идут в настоящее железо, KSM по-прежнему стоит.**
  - Все 4 экземпляра AFR существуют: SError нет, обе ASC живы, в `IOMAP_HI` и sink пусто.
  - В пустышках остались только слоты 0 (программное прерывание AIC), 11 (телеметрия) и 58 (маски `ThrottleStateCountersCS`).
  - KSM точно как в v43: `+0x21208: 7→4`, `+0x21010 = 1<<49`, событий нет, NOP не тронут, `MMU_FSTS=0`. Инициализация AFR/DVFM не была причиной.
  - Зацепки для следующего шага (статически):
    - `AGXAccelerator::createKSMKickQueues` выделяет общий буфер **`fKSMKickQueueSharedState`** на `0x2000` байт (acc+`0x13ba0`: ресурс, CPU VA, GPU VA; заполнен нулями). Куда он передаётся прошивке или KSM, пока не найдено; у нас такого буфера нет.
    - В описании конфигурации GPU есть флаг **`SKSMInGPUCorePowerDomain`**: KSM в домене питания ядер GPU. Его регистры читаются, то есть домен хотя бы частично включён.
    - macOS заполняет только часть слотов io_mappings. Например, слот 35 `KSM FE Regs` адреса не получает. У нас каждый слот — окно RAM, поэтому *чтения* прошивки из незаполненных слотов возвращают 0 и в логе не видны.
- **Разбор кекста (2026-12-04): на macOS очередями KSM и питанием ядер GPU управляет драйвер на CPU.**
  - **Настройка и пинки.** `AGX·PI_300·X·A0·KSMKickQueue::configureHardware` и `::addKicks` пишут регистры очереди KSM прямо с CPU, через окно косвенного доступа. Слово адреса — `0x0020080000021000+рег | qid<<44`: конфиг `+0x1008`, пинки `+0x1018`. Включение и выключение — маски `0x21068/0x21078`.
  - **Гейтинг Fender вокруг каждого доступа.** Каждый такой доступ обёрнут в `G17::AGXArmFenderChinook::disableDynamicFenderGating` (`sgx+0xd06030 |= 4`) и `enableDynamicFenderGating` (`&= ~6`). Регион Fender — `sgx+0xd00000`.
  - **Проверка питания ядер.** `AGXArmFirmware::isGPUCorePowerEnabled` смотрит состояние GPC `sgx+0xe01000 & 0xf`.
  - **Прочее у Fender.** Есть `isPoweredOffWaitingForKicks`, `isPoweredOffWaitingOnHost`, `didGPUWakeUp` и команды config RAM. `ensurePoweredHardware` вызывает `AGXArmFirmware::changePowerStateTo(1)`.
  - **Общий буфер.** `fKSMKickQueueSharedState` — по `0x40` байт на очередь, битовая карта на 256 записей. `AGXChannel::encodeNops` снимает бит каждого NOP. Как его GPU-адрес попадает в прошивку или KSM, пока не найдено.
- **Обновлён `gpu-init-probe` v48 (Этап 7i — Fender, 2026-12-04):**
  - В снимки AGX добавлены регистры Fender: `+0xd06030`, `+0xe01000`, `+0xe01010`, `+0xe01014` (u32).
  - Перед звонком тегом 14 пробник, как драйвер, ставит бит 2 в `sgx+0xd06030` и не снимает его. В лог пишется строка `FENDER hold`.
  - `--no-fender-hold` даёт поведение v47.
  - Проверено `py_compile`, `--help` и самотестом. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).

- **Результат v48 (2026-12-05): удержание Fender ничего не дало, ядра GPU без питания.**
  - `sgx+0xd06030 = 0x6` уже в первом снимке, до звонков (значение после сброса). Поэтому `FENDER hold` записал `0x6 → 0x6`, то есть ничего не изменил.
  - Состояние GPC `+0xe01000 = 0`, `+0xe01010 = +0xe01014 = 0` во всех снимках. По `isGPUCorePowerEnabled` это значит, что ядра GPU не включены.
  - Остальное как в v43–v47: тег 15 настроил очередь, через 20 мс после тега 14 `+0x21010 = 1<<49` и `+0x21208: 7→4`, дальше ничего. Событий нет, краша нет, `MMU_FSTS = 0`.
- **Кекст: Fender включается при инициализации драйвера** (таблица методов `G17::AGXArmFenderChinook`, `0xfffffe0007f3ffd0`).
  - `G17::AGXFenderCommon::init` ставит флаг «питание Fender включено» (`+0x8 = 1`) и вызывает метод `+0x50` = `enableDynamicFenderGating`: `sgx+0xd06030 &= ~6`. Так что в рабочем состоянии драйвера регистр равен 0, а `0x6` — это значение после сброса, при котором Fender, видимо, не переключает питание ядер.
  - `setFenderPowerEnabled(true/false)` вызывает `enableDynamicFenderGating` / `disableDynamicFenderGating` (методы `+0x50` / `+0x58`).
  - `getGPCPerformanceState` читает `sgx+0xe01000 & 0xf`, если ядра доступны (метод `+0xd8` = `isFenderPowerEnabled`).
  - `AGXFirmware::isFenderPowerManagementEnabled` всегда возвращает 1.
  - Методы базового `AGXFender` (`enableGPCPerfStateOverride`, `didGPUWakeUp`, `isPoweredOff*`, config RAM) у Chinook не переопределены: это заглушки с паникой.
- **Обновлён `gpu-init-probe` v49 (Этап 7j — динамический гейтинг Fender, 2026-12-05):**
  - Сразу после включения AFR и GFX в PMGR пробник делает то же, что `AGXFenderCommon::init`: `sgx+0xd06030 &= ~6`. В лог пишется строка `FENDER gating on` (до/после и `+0xe01000`).
  - Перед тегом 14 в лог пишется строка `FENDER before tag 14` со значениями `+0xd06030` и `+0xe01000`. Так видно, не вернула ли загрузка ASC значение `0x6`.
  - Ключ `--fender gate|hold|off`: `gate` по умолчанию, `hold` = v48, `off` = v47. Ключ `--no-fender-hold` убран.
  - Ждём: `+0xe01000` станет ненулевым после тега 14, запись NOP будет выполнена, появится событие в `EVRING`.
  - Проверено разбором синтаксиса и `--help`. Выложено на `/Volumes/J714CESP/j714c/gpu-init-probe` (`cmp -s` + `sync`).
- **Результат v49 (2026-12-05): Fender не виноват.**
  - `FENDER gating on: +0xd06030 0x6->0x0`. Регистр остаётся 0 во всех снимках, в том числе после загрузки обоих ASC и перед тегом 14.
  - Состояние GPC `+0xe01000` по-прежнему 0 от начала до конца. Ядра GPU так и не включаются.
  - KSM ведёт себя как в v43–v48: `+0x21010 = 1<<49`, `+0x21208: 7→4`, событий нет, NOP не тронут. Краша нет, `MMU_FSTS = 0`, записи прошивки в RAM-заглушки те же (слоты 0, 11, 58).
  - Вывод: динамический гейтинг Fender нужен для рабочего состояния, но питание ядер включает не он. Ядра включает прошивка, когда переходит в ненулевое состояние производительности, а для этого ей нужны данные питания.
- **Кекст: таблицы питания и частот для прошивки** (следующий шаг).
  - `AGXAccelerator::start` дважды вызывает `populatePerfStateInfo<16,2>`: домен 1 пишется в `acc+0x1e1d8`, домен 2 — в `acc+0x1e320` (до 16 состояний). Источник — `perf-states*` в ADT.
  - Эти данные переносит в данные прошивки `AGXArmFirmware::initPowerAndPerformanceData`: большая функция (~3900 строк, ~880 записей), пишет в буфер `[fw+0x2e8]`. Она сначала вызывает базовую `AGXFirmware::initPowerAndPerformanceData`, использует `populateLinearPowerTransferTable` и `getAONPTDFrom*`.
  - Мы этих данных прошивке не передаём. Гипотеза: состояние 0 в таблице — «выключено», и без заполненной таблицы прошивка не поднимает GPU выше него.
  - Нужно сопоставить буферы `AGXFirmware::allocFirmwareData` (`[fw+0x2e8]` и соседние) с нашими регионами InitData (`HWDATA_0..2` и др.) и разобрать, по каким смещениям пишутся таблица состояний, напряжения и пороги. Сами значения из ADT (калибровка машины) в git не идут: пробник будет читать их из ADT на устройстве.
- **Повтор v49 (2026-12-05):** тот же результат: `+0xd06030 0x6→0x0`, `+0xe01000 = 0`, KSM `7→4`. Воспроизводится.
- **Кекст: общие буферы прошивки и таблицы питания (разбор для v50).**
  - `AGXFirmware::allocFirmwareData` выделяет 8 общих буферов. Указатели CPU лежат в `fw+0x2c8..0x300`, адреса GPU — в `fw+0x310..0x348`. Размеры: `0x2850`, `0xc18`, `0x1048`, `0xe10`, **`0x12728`**, `0x68`, `0x800`, `0x88`.
  - `AGXArmFirmware::initFirmwareSharedData` раскладывает адреса GPU по структурам ASC (`[fw+0xa80]` для GFX, `[fw+0xbb0]` для GFX1):
    - `+0x0` — буфер 0 (`0x2850`): это наш `HWDATA_0` (io_mappings на `+0x640`, кольца событий на `+0x2740`);
    - `+0x8` — буфер 7 (`0x88`), `+0x10` — `[fw+0x350]`;
    - у GFX `+0x254..+0x274` — буферы 1, 2, 3, 5, 6;
    - **у GFX1 `+0x481` — буфер 4 (`0x12728`), данные питания.** Это наш `HWD_GFX1_481`; у нас он 12 страниц по 16 КБ (`0x30000`), то есть места хватает, но он почти пуст, хотя прошивка пишет в него даже по `+0x122e0`.
  - `populatePerfStateInfo<16,2>`: домен 1 = ADT `cs-perf-states` → `acc+0x1e1d8`, домен 2 = `afr-perf-states` → `acc+0x1e320`.
    - Формат ADT: `u64 число_шин, u64 число_состояний`; затем для каждой шины по состоянию пара `{u64 мкВ, u64 Гц}`; в конце `u64` минимальное напряжение каждой шины (мкВ). У нас 248 байт = 1 шина × 14 состояний.
    - `PerfStateInfo`: `+0` число состояний, `+4` число шин, `+0x8` частоты `[16]` (Гц), `+0x48` напряжения `[16][2]` (мВ), `+0xc8` напряжения с учётом минимума `[16][2]` (мВ). Размер `0x148`.
  - `AGXArmFirmware::initPowerAndPerformanceData` переносит их в буфер 0 (`HWDATA_0`):
    - домен 1 (если `acc+0x505`): `+0x1b64` = число−1, `+0x1b68` = `[fw+0xf20]`, `+0x1b6c[16]` = МГц, `+0x1bac[16][2]` = мВ, `+0x1c2c[16][2]` = мВ с минимумом;
    - домен 2 (если `acc+0x506`): то же на `+0x1cac`, `+0x1cb0` (`[fw+0xf24]`), `+0x1cb4`, `+0x1cf4`, `+0x1d74`;
    - `populateLinearPowerTransferTable` пишет в `HWDATA_0+0x19e4`; таблицы на `+0x1a64` и `+0x1aa4` считаются из домена 2;
    - в буфер 4 идут сотни полей (например `+0x121d4`, `+0x8284`, `+0xa88..+0xb34`).
  - Основная таблица GPU (`perf-states`, `perf-states-sram`, `gpu-num-perf-states`, `perf-state-table-count`) разбирается прямо в `AGXAccelerator::start`. Куда она идёт, ещё не разобрано.
  - Пробник по этим смещениям сейчас ничего не пишет. Таблицы напряжений лучше заполнять только после полного разбора: ошибка в смещении может дать прошивке неверные напряжения.
- **Кекст: полная раскладка основной таблицы частот/напряжений GPU (2026-12-05).**
  - **Разбор ADT в `AGXAccelerator::start`** (база `B = acc+0x1c780`):
    - `gpu-num-perf-states` + 1 = число состояний (у нас 13 + 1 = 14);
    - `perf-state-table-count` = число таблиц напряжений (у нас 4, не больше 16);
    - `perf-states` — для каждой таблицы `t` и состояния `s` пара `{u32 частота, u32 напряжение}` (14 × 4 × 8 = 448 байт);
    - `perf-states-sram` — тот же формат, напряжения SRAM.
  - **Структура таблицы `T` = `B+0x180`** (`0x848` байт): `+0` число состояний, `+4` число таблиц, `+0x8` частоты`[16]`, `+0x48` напряжения`[16][16]` (`s*0x40 + t*4`), `+0x448` напряжения SRAM`[16][16]`. Пустые (0) напряжения заполняются значением таблицы 0.
  - **Рабочая копия `D` = `B+0x9c8` (`acc+0x1d148`).** Если флаг `acc+0x501` выключен, это просто копия `T` (`memcpy 0x848`). Если включён, в неё отбираются состояние 0 и состояния из списка в `acc+0x1c87c`, а полная таблица кладётся ещё и в `E` = `acc+0x1d990`.
  - **Куда это идёт в буфере 0 (наш `HWDATA_0`):**
    - `+0x10e0` = `[fw+0xf18]` (пока неизвестно);
    - `+0x10e4` = частоты `D` в МГц`[16]` (`AGXFirmware::initPowerAndPerformanceData`, Гц × `0x431bde83 >> 50`);
    - `+0x1124` = напряжения `D[16][16]`, `+0x1524` = напряжения SRAM `D[16][16]` (`AGXArmFirmware::initPowerAndPerformanceData`, шаг строки `0x40`);
    - `+0x1924` = частоты `E` в МГц`[16]`; `+0x1964`, `+0x19a4` — ещё два массива по 16 (источник пока не разобран);
    - `+0x19e4` — таблица линейной передачи мощности (`populateLinearPowerTransferTable`), `+0x1a24` — числа с плавающей точкой по частотам `D`; `+0x1a64`, `+0x1aa4` считаются из домена 2;
    - `+0x1ae4..` — поля из `acc+0x1c880..0x1c8c0`;
    - `+0x1b64..` — домен CS, `+0x1cac..` — домен AFR (формат записан выше);
    - `+0x1df4` — полная таблица `E` (число−1, МГц`[16]` на `+0x1df8`, напряжения на `+0x1e38`, SRAM на `+0x2238`), только при `acc+0x501`. Конец в `+0x263c`, прямо перед кольцами событий (`+0x2740`).
  - **Буфер 0 до таблиц:** `+0x30` = адрес GPU ресурса `acc+0x1c178`, `+0x38..+0x638` = 32 записи по `0x18` из `acc+0x1c180`; дальше io_mappings на `+0x640`. Это совпадает с нашей раскладкой.
  - **Сейчас в пробнике весь диапазон `HWDATA_0+0x10e0..0x263c` нулевой**: у прошивки нет ни одного состояния производительности. Это хорошо объясняет, почему GPU остаётся в состоянии 0.
  - **Ещё не разобрано:** скалярные поля (`[fw+0xf18]`, `[fw+0xf20]`, `[fw+0xf24]`, флаги `acc+0x501/0x505/0x506`), источник `+0x1964/+0x19a4`, сотни полей буфера питания (буфер 4, `0x12728`) — например `+0xb44` (из `acc+0x12bdc`), `+0xb94` (базовое состояние), `+0x121d4`, `+0x21e0..+0x2260` (из `fw+0xe38..0xef8`), `+0x22d4..+0x22e0`.
  - **План v50 (первоначальный):** заполнить таблицы `HWDATA_0` из ADT и смотреть, сдвинется ли `+0xe01000` после тега 14. Значения в git и в публичный репозиторий не попадают.
- **Кекст: флаги ускорителя и скаляры (уточнение перед v50).**
  - Конструктор `AGX·PI_300·X·A0·Accelerator` записывает в `acc+0x500..0x507` константы `[0,0,0,0,1,0,0,0]`:
    - `0x501 = 0` — отбора состояний нет, поэтому `D` = `T`, а `E` (и `HWDATA_0+0x1924`, `+0x1df4..`) остаются нулевыми;
    - `0x505 = 0` — домен CS не используется (`getPerfStateCap` для домена 1 вызывает panic);
    - `0x506 = 0` — домен AFR не используется.
  - **На t6050 важна только основная таблица GPU.** Домены CS/AFR (`+0x1b64`, `+0x1cac`) и поля из домена 2 (`+0x1a64`, `+0x1aa4`) остаются нулевыми.
  - `AGXFirmware::setupConfig`: `[fw+0xf18]` = число состояний `D` − 1 → `HWDATA_0+0x10e0` (у нас 13). `[fw+0xf1c]` = предел домена 0 из `getPerfStateCap` = 14; куда он идёт, пока не найдено (читает его `AGXCommandQueue::init`). `[fw+0xf20]`/`[fw+0xf24]` задаются только при `0x505`/`0x506`, у нас нет.
  - `HWDATA_0+0x1a24` — массив `float[16]`: `n` = число состояний, `idx0` = `buf4+0xb94` / 100 (у нас 0), `f0` = частота `idx0`, `fmax` = частота `n−1`. Для `i` от `idx0` до `n−2`: `(f[i] − f0) × 100 / (fmax − f0)`, последний элемент = `100.0`, остальное нули.
  - Состояние 0 в таблице имеет частоту 0 (выключенное состояние), остальные 13 — рабочие частоты.
- **v50 собран и записан на ESP (2026-12-05).**
  - Перед включением питания пробник читает ADT этой машины: `/sys/kernel/debug/j714c_smp/adt` (сам монтирует debugfs, если нужно), иначе `/chosen j714c,adt` через `/dev/mem`, либо `--adt FILE`.
  - Из `arm-io/sgx` строится таблица `T` (как в кексте, с заполнением пустых напряжений из таблицы 0) и пишется в `HWDATA_0`: `+0x10e0` = число − 1, `+0x10e4` МГц`[16]`, `+0x1124` напряжения`[16][16]`, `+0x1524` SRAM`[16][16]`, `+0x1a24` проценты (float).
  - В лог идут только размеры (`14 states x 4 tables`) — сами значения не печатаются и не попадают в git.
  - Проверено на локальном ADT: два парсера дают одинаковый `sgx`, счётчик = 13, частоты 1..13 монотонны и правдоподобны, строки напряжений 0..13 заполнены, `pct[0]=0`, `pct[13]=100`.
  - `--no-perf-tables` = v49. Если ADT прочитать не удалось, пробник останавливается до включения питания.
  - **Что смотреть:** строку `=== 0. GPU perf-state table`, затем `+0xe01000` (GPC perf state) и KSM `+0x21208` после тега 14; появятся ли события или сбой прошивки.
- **Результат v50 (2026-12-05): таблицы приняты, но картина та же.**
  - ADT прочитан из debugfs (770048 байт), `14 states x 4 tables`, в InitData записано `perf=14x4`.
  - Обе ASC приняли INIT без сбоя (`crash=[]`, crashlog не тронут, `CPU_STS=0x6e`), MMU без ошибок.
  - Как в v49: после тега 14 `+0x21010 = 1<<49`, KSM `+0x21208 7→4`, `+0xe01000 = 0`, событий нет. Прошивка пишет в память ровно то же, что и раньше: `FWSTS`, `EXTRA_B0_GFX +0xc910/+0xc920/+0xe718`, `HWDATA_2 +0x0`, `HWD_GFX1_481 +0x38/+0x78/+0x122e0`.
  - **Прошивка (локальный образ): обработчик INIT ep 0x20 — функция `0x21750`.** Она берёт указатель на `HWDATA_0` и переносит его поля в свои глобальные данные:
    - таблицы: МГц `+0x10e4`, напряжения `+0x1124` и SRAM `+0x1524` (только 4 таблицы на состояние — совпадает с `perf-state-table-count`), `+0x1964/+0x19a4/+0x19e4/+0x1a24` (float); отдельно считает `1000.0 / МГц` для ненулевых частот;
    - 105 скалярных полей: `+0x8f0`, **`+0xfb0..+0x10c8`**, `+0x1a64..+0x1aa0`, `+0x1cb4..+0x1cf0` (таблица AFR), **`+0x265c..+0x26d4`, `+0x272c..+0x2824`**.
  - Почти все эти скаляры у нас нулевые. В кексте их пишут `AGXFirmware::initFirmwareData`, `AGXArmFirmware::initFirmwareData` и `AGXArmFirmware::setupConfig` (`+0x1064`, `+0x280c`, `+0x281c`).
  - **Вывод:** одних таблиц мало: без конфигурации контроллера питания (периоды, пороги, флаги) прошивка, видимо, не запускает управление питанием GPC. Следующий шаг — разобрать эти три функции кекста и заполнить скаляры `HWDATA_0` (v51).
- **Разбор скаляров `HWDATA_0` (кекст) и v51 (2026-12-05).**
  - В `AGXArmFirmware::initFirmwareData` и `AGXFirmware::initFirmwareData` указатель на буфер 0 берётся из `[fw+0x2c8]`, источник значений — ускоритель `[fw+0x2a8]`. Помощник `work/tools/buf0_stores.py` выводит все записи в буфер 0 вместе с источником.
  - **Флаговое слово `acc+0x6b8`** собирается в `AGXAccelerator::configureDevice`, затем в `AGX·PI_300·X·A0·Accelerator::configureDevice` (`|= 0x800184c0`, `|= 0x0002003000000000`) и в варианте `…AcceleratorX` (`|= 0x0001000018020000`, условно биты 34 и 42). Для t6050 получаются биты 7 = 1, 8 = 1 (если не включён отладочный флаг), 10 = 1, 36 = 1, 37 = 1; биты 11, 18, 20, 24, 29, 44, 53 = 0.
  - **Однозначные поля (v51 ставит их):** `+0xfc4 = 1`, `+0xfdc = 1`, `+0xfe4 = 1`, `+0xfec = 24000`, `+0xff0 = 1`, `+0xffc = 1`, `+0x1000 = {1,1}`, `+0x1010 = 1`, `+0x1020 = 31`, `+0x104c = {0,1,1,0}`, `+0x2664 = 6`, `+0x2694 = 1`, `+0x26b8 = 1`, `+0x26bc = 1`, `+0x26c0 = 1`, `+0x26c8 = {1,1}`, `+0x26d0 = 1`, `+0x26d8 = ~0`, `+0x26e0..+0x26ff = ~0`, `+0x2700 = ~0`, `+0x271c = 150`, `+0x27e8 = 1`, `+0x2818 = {1,0}`. Всего 24 поля; это константы драйвера и флаги чипа, а не калибровка.
  - **Ещё не определены (остаются нулями):** поля из состояния ускорителя — `+0xfb0` (`acc+0x11520`), `+0xff4`, `+0x10a4`, `+0x10cc` (виртуальные вызовы), `+0x100c/+0x1040/+0x1048/+0x268c` (`acc+0x114a0..0x114ac`, похоже, конфигурация ядер), `+0x10a8` (`acc+0x114b0`), `+0x2668/+0x2670` (маски из `acc+0x4c0/0x4c8`), `+0x267c`, `+0x26b0` (`acc+0x14be8`), `+0x2660` (`acc+0x714`), `+0x2710` (`acc+0x718`), `+0x27e4`, `+0x1024/+0x2810/+0x27f0`, `+0x1068`, `+0x1088`, `+0x10b4`, `+0x10d4/+0x10dc`, `+0x272c..+0x2738`, `+0xfcc`.
  - **v51 записан на ESP.** В логе строка `CFG: HWDATA_0 24 config fields`, в заголовке шага 4 `cfg=24`. `--no-hwd0-config` = v50. Что смотреть: изменится ли поведение прошивки после INIT и тега 14 (`+0xe01000`, KSM `+0x21208`, новые записи в общей памяти, сбой).
- **Результат v51 (2026-12-05): прошивка начала использовать новые поля — и упала.**
  - INIT, барьер и DC_Init прошли как раньше. Сразу после тега 15 GFX прислала CRASHLOG: data abort, `PC=0x9d94`, `FAR=0xe00`, `ESR=0x96000004`, стек `0x9d94 ← 0xa010 ← 0x29874 ← 0x29bd4 ← 0x24e30`. GFX1 не упала.
  - **Разбор (локальный образ прошивки).** Обработчик INIT копирует поля `HWDATA_0` в глобальные данные с базы `0x1092a0`: `+0xfc0` → `G[0x109d88]`, `+0xff0` → `G[0x109db0]`, `+0xff4` → `G[0x109db4]`.
  - Цикл в `0x29854..0x29874` вызывает `0x9ff4`, когда `(счётчик % G[0x109db0]) | G[0x109d88] == 0`. В v50 `+0xff0` было 0, в v51 стало 1 — теперь вызов идёт на каждом проходе.
  - `0x9ff4` → `0x9d54` читает 8-байтный указатель из `HWDATA_0+0x27d8` и затем `[указатель+0xe00]`. Указатель был 0 — отсюда `FAR=0xe00`.
  - В кексте эта область заполняется в `AGXFirmware::initFirmwareData`: `+0x27d4` (8 байт) = `[[acc+0x520]+0x28]` (адрес ещё одного общего буфера), `+0x27dc` = `acc+0x13bb0`. Смещения расходятся на 4 байта с тем, что читает прошивка (`+0x27d8`); пока не объяснено.
  - Тот же указатель `+0x27d8` прошивка читает ещё в `0xe574`, `0xe5e8`, `0x27bd4` и `0x2813c`.
- **v52 собран и записан на ESP (2026-12-05).**
  - Новый регион `HWD_27D8` (4 страницы, нули) в конце списка регионов; его адрес GPU пишется в `HWDATA_0+0x27d8`. Остальные 24 поля v51 оставлены.
  - В логе строка `CFG: HWDATA_0 +0x27d8 = HWD_27D8 …`; изменения в регионе покажет раздел 8.
  - **Что смотреть:** ушёл ли сбой; что прошивка записала в `HWD_27D8`; `+0xe01000` и KSM `+0x21208` после тега 14.
- **Результат v52 (2026-12-05): сбоя нет, заработал периодический цикл питания/статистики.**
  - INIT, барьер, DC_Init, теги 15 и 14 прошли без CRASHLOG.
  - **Новое:** сразу после тега 15 GFX начала слать на ep 0x20 `0x0042000000000000` (RX doorbell, как `MSG_RX_DOORBELL` у Asahi) — по одному на каждый сэмпл.
  - Каждый раз она пишет запись в канал статистики **CH1F0** (`REG_B+0x1f0`): шаг `0x48`, `+0 = u32 тип 0x13`, `+4` — растущий штамп времени (шаг около `0x5e00`), `+8 = 1`. Кольцо заполнилось на `w=255`, потому что хост его не читает.
  - 64 doorbell'а исчерпали лимит цикла приёма (`rx=64`), так что наблюдение закончилось раньше обычного.
  - `CPU_STS` GFX стал `0x4e` (был `0x6e`): бит 5 снят.
  - `HWD_27D8` прошивка только читает (изменений нет).
  - Как и раньше: KSM `+0x21208 7→4`, `+0xe01000 = 0`; слоты-пустышки 0, 11, 58 получили те же записи, что и в прошлых версиях.
- **v53 собран и записан на ESP (2026-12-05).**
  - Пробник ведёт себя как хост: на каждый RX doorbell считает типы сообщений CH1F0 и ставит `read = write` во всех RX-каналах GFX и GFX1. Doorbell'ы не входят в лимит 64 сообщений, в лог попадают только первые 4.
  - После последнего тега приём продолжается 1,5 с (было 0,25 с; на деле 0,6 с).
  - В разделе 6 строка `RX doorbells (0x42): N; drained: …` со счётчиками типов. `--no-rx-drain` = v52.
  - **Что смотреть:** сколько сэмплов за время работы, появятся ли другие типы или сообщения в других каналах, сдвинется ли `+0xe01000` или KSM, когда кольцо не переполнено.
- **Результат v53 (2026-12-05):** сбоя нет; опустошено 2022 записи CH1F0 — 2020 типа `0x13` и **2 нового типа `0x20`** — при всего 10 doorbell'ах (прошивка звонит не на каждую запись). Частота сэмплов около 1 мс. `CPU_STS` GFX снова `0x6e`, значит `0x4e` в v52 — прошивка ждала места в полном кольце. Другие RX-каналы молчат. GPU не включился: KSM `7→4`, `+0xe01000 = 0`. Содержимое записей `0x20` к дампу уже перезаписано.
- **v54 записан на ESP:** при опустошении сохраняет сырые 0x48 байт первой записи `0x13` и до 8 записей других типов вместе со временем от начала приёма; в разделе 6 строки `GFX/CH1F0[idx] type=… t+…s: …`.
- **Результат v54 (2026-12-05):** сбоя нет, 10 doorbell'ов, опустошено 2021 записи `0x13` и 2 записи `0x20`.
  - Запись `0x13` = `u32 тип` + `u32 штамп времени`, остальные 0x40 байт — нули. Запись `0x20` целиком нулевая, кроме типа; пришла на `t+2.03 s` и `t+2.89 s`.
  - **Разбор `0x9ff4` (локальный образ прошивки):** функция для нескольких задач прошивки (структуры `G[0xb6950]`, `G[0xb6970]`, `G[0xb6990]`, `G[0xb69b0]`) считает по таймеру `100 − занятость%`. Это учёт простоя процессора самой прошивки, а не питание GPU. Канал CH1F0 — её статистика загрузки, к включению ядер GPU отношения не имеет.
  - GPU по-прежнему без питания: KSM `7→4`, `+0xe01000 = 0`.
  - **Главная гипотеза теперь:** в `HWDATA_0` остаются нулевыми поля конфигурации ядер (`+0x100c`, `+0x1040`, `+0x1048`, `+0x268c` из `acc+0x114a0..0x114ac`; маски `+0x2668`/`+0x2670` из числа ядер в `acc+0x4c0`/`acc+0x4c8`). Если прошивка видит 0 ядер, ей нечего включать.
- **Проверка гипотезы и v55 (2026-12-05).**
  - **Гипотеза о ядрах не подтвердилась.** `acc+0x112d4..0x119b3` — это `AGFDPEPPTConfigData`, её заполняет `vtable+0xd80` = `AGXAccelerator::populateDPEPPTConfigData`, который на G17X (проверено по таблице методов `AGXAcceleratorG17X`) только обнуляет 0x6e0 байт. Значит, `+0x100c/+0x1040/+0x1048/+0x268c/+0x10a8/+0xfb0/+0x27e4` равны 0 и в macOS.
  - **`AGX·PI_300·X·A0·Accelerator::populateKSMCompletionQueue(AGFKSMCompletionQueue[4])`** вызывается из `initFirmwareData` с `HWDATA_0+0x273c` (по раскладке кекста). Каждый дескриптор 0x20 байт: `+0` и `+8` — адреса GPU двух буферов, `+0x10 = acc+0x11668`, `+0x14 = 64`, `+0x18 = номер очереди`, `+0x1c = 0`. Это ровно «кольца событий» пробника на `+0x2740` (там `+0x14 = 64`, `+0x18 = e`); отличается только `+0x10` (у нас 64).
  - **Сдвиг на 4 байта.** Сравнение ширины чтений обработчика INIT с записями кекста показывает: начиная с `+0x2728` кекста, смещения прошивки на 4 байта больше — u64 `+0x2734` ← u64 `+0x2730`, байты `+0x2828/+0x2829` ← байты `+0x2824/+0x2825`, `+0x2740` ← `+0x273c`, `+0x27d8` ← `+0x27d4`. До `+0x26d4` сдвига нет (u64 `+0x26b0` совпадает). Граница — между `+0x26d8` и `+0x2728`; поля `+0x2714..+0x2720` пока оставлены как в v51.
  - **v55:** два поля v51 из этой зоны поставлены по сдвинутым адресам: `1` → `+0x27ec` (было `+0x27e8`), `{1,0}` → `+0x281c` (было `+0x2818`). Остальное как в v54. Записан на ESP.
  - **Что смотреть:** изменится ли поведение прошивки (это поля, которые прошивка переносит в свои глобальные переменные), `+0xe01000` и KSM `+0x21208` после тега 14.
- **Результат v55 (2026-12-05):** ничего не изменилось. Сбоя нет, 10 RX doorbell'ов, опустошено 2019 записей `0x13` и 2 записи `0x20`; KSM `+0x21208 7→4`, `+0xe01000 = 0`, `CPU_STS 0x6e`. Список изменившихся областей в разделе 8 (REG_B_GFX, FWSTS, EXTRA_B0_GFX, HWDATA_2, HWD_GFX1_481, состояния каналов, кольцо CH1F0, CMDQ_CL, слоты-пустышки 0/11/58) тот же, что в v54. Сдвинутые поля `+0x27ec`/`+0x281c` видимого эффекта не дали.
  - **Кто пишет `+0xe01000`.** В прошивке единственная запись `str wN, [xM, #0x1000]` — `0x2f110`. Это драйвер контроллера прерываний (маски `+0xa00..+0xa3c`, `+0xa80..`, `+0x1000/+0x1004 = 10`, `+0x1010/+0x1014`, ожидание `+0x818`/`+0x820`). Он же пишет `+0x4100/+0x4104`, а окно слота 40 (`sgx_coremask`, `0x2300e00000`) всего 0x4000 байт — значит, это другой блок. Прошивка `+0xe01000` напрямую не пишет; судя по кексту (`AGXFenderCommon`), это регистр состояния, который выставляет аппаратура/контроллер питания.
- **Откуда «сдвиг на 4 байта» (2026-12-05).** Это разница версий kext, а не ошибка разбора. Наш `work/kc` (kext 362.5.1) — из macOS **27.2** (26B118), а прошивка GFX под Linux грузится iBoot'ом из **27.3 26C5035r** (том «macos 27 beta 3 for linux»). Kext 26C5035r вынут из его Preboot: `work/kc/c35r/` (+ `dis/AGXG17X.txt`), kext основной 27.3 26C5056a — `work/kc/c56a/` (вне git).
  - В 27.3 `AGXArmFirmware::initFirmwareData` вставляет новое u32 **`+0x2720` = `acc+0x284` × 1000** (насыщение до `0xffffffff`; `acc+0x284` — интервал таймера прогресса в секундах, см. `startHardwareProgressTimer`), u64 `+0x2724 = 0`. Всё от `+0x2720` в 27.3 сдвинуто на +4 относительно 27.2. Граница найдена точно.
  - `allocFirmwareData` одинаков в 27.2, 26C5035r и 26C5056a: буферы объекта прошивки `+0x2c8` (`HWDATA_0`, 0x2850), `+0x2d0` (0xc18), `+0x2d8` (0x1048), `+0x2e0` (0xe10), `+0x2e8` (0x12728), `+0x2f0` (0x68), `+0x2f8` (0x800), `+0x308` (0x88); GPU VA — на 0x48 дальше (`+0x310..`).
  - Записи в `HWDATA_0` в 26C5035r и 26C5056a совпадают; в других буферах есть различия (например, +0x14 в области `+0x9cc..`).
  - Прошивки GFX в 26C5035r и 26C5056a разные (sha IM4P различаются).
  - **Следствие:** всё, что пробник взял из kext 27.2, нужно сверить с 26C5035r; для других буферов (`HWDATA_1/2` и т. д.) сдвиги тоже возможны.
- **Дамп настоящих InitData из macOS (dtrace).** На macOS с выключенным SIP у `fbt` есть 1464 пробы `com.apple.AGXG17X`, в том числе методы `AGXArmFirmware`. `work/tools/agx-initdata-dump.d` ловит первый вызов `kickFirmware` / `checkGPUProgress` / `isFWAwake`, пишет GPU VA буферов, `acc+0x284/0x6b8/0x718` и через `tracemem` выгружает все буферы выше; `work/tools/agx_dump_parse.py` превращает вывод в `.bin`. Дамп — только локально (`results/`, вне git): там калибровка.
- **Дамп снят (2026-12-05, macOS 27.3 26C5056a, `results/agx-initdata/`, вне git).**
  - Указатели ядра на M5 несут тег MTE в старшем байте (`0xf3fffe…`), поэтому D-скрипт проверяет только биты 48–55.
  - Объект прошивки один (зацепка — `getGPUCLPCSharedData`), все буферы лежат подряд в GPU VA.
  - **Соответствие регионам пробника** (`AGXArmFirmware::initFirmwareSharedData`): REG_B GFX = `[fw+0xa80]`, GFX1 = `[fw+0xbb0]`.
    - `REG_B+0` = буфер `+0x2c8` (HWDATA_0).
    - `+8` и `+0x10` = буферы `+0x300` (пустой, тот же VA) и `+0x308` (0x88 Б): это HWDATA_1 и HWDATA_2.
    - `+0x254..+0x274` = буферы `+0x2d0`, `+0x2d8`, `+0x2e0`, `+0x2f0`, `+0x2f8` (SUB254..SUB274).
    - **`REG_B_GFX1+0x481` = буфер `+0x2e8` (0x12728 Б) = `HWD_GFX1_481`.**
  - **`HWD_GFX1_481` в macOS заполнен:** 678 ненулевых слов в ~30 областях, похоже на конфигурацию питания (целые и f32). Пробник пишет туда только указатель `+0x8284` (в macOS там тоже указатель). Это главный кандидат на причину «GPU без питания».
  - **io_mappings (`+0x640`, шаг 0x28) сильно отличаются.**
    - `+0x18` = смещение окна от `0x2300000000` для регионов sgx (0 для остальных); `+0x20 = 2` почти у всех слотов (0 у слотов 4, 10, 14). У пробника `+0x18 = 1`, `+0x20 = 0`.
    - `+0x10` = общий размер, `+0x14` = размер элемента (слот 3: 0x90000/0x18000; 20: 0x100000/0x40000; 24: 0x40000/0x10000; 44: 0x10000/0x8000).
    - macOS отображает реальные регионы вне sgx: слот 0 `0x280414000`, 3 `0x2220104000`, 4 `0x280468000`, 9 `0x284250000` (pmp0/mcc), 10 `0x284240000` (mcc), 11 `0x284258000`, 12 `0x50965c000`, 14 `0x2380300000`, 15 `0x28cdc0000` (aon-ptd).
    - Из sgx ещё слоты 18 `0x2300eb4000`, 22 `0x2301000000`, 44 `0x2300e08000`, 52 `0x2300e48000`, 58 `0x2300e73800`; слот 46 — 0x4000 байт.
    - **Слот 50 (`sgx_sapt`) в macOS пуст.** Слоты 0, 11, 58 у пробника были пустышками — туда прошивка и писала.
  - **Поля конфигурации HWDATA_0.** Все 24 поля `HWD0_CONFIG` совпали, кроме `+0x1010` (в macOS 0). `+0x27e8` и `+0x27ec` в macOS оба = 1.
    - Пробник не пишет: `+0xfb0..+0xfbc` (16 Б из `acc+0x11520`, начинается с 0x6050), `+0xfc0`, `+0xfd8`, `+0xff4`, `+0x1040`, `+0x1044`, `+0x1068`, `+0x1088`, `+0x10a4`, `+0x10a8`, `+0x10d4..+0x10dc`, `+0x1b00..` (таблицы `initPowerAndPerformanceData`), `+0x2668/+0x266c/+0x2670`, `+0x268c`, `+0x26b0`, `+0x2718`, `+0x2720` (= `acc+0x284` × 1000, `acc+0x284 = 5`), `+0x2730`, `+0x2734`, `+0x273c`, `+0x2814`, `+0x2844/+0x2848`.
    - **Гипотеза «нулевые поля ядер» снова в силе:** `+0x1040`, `+0x268c`, `+0x2668`, `+0x2670` в macOS не нули. Мой прошлый вывод был неверен: `populateDPEPPTConfigData` обнуляет другую структуру, а эти поля заполняются иначе.
    - `+0x30` в macOS = 0 (пробник пишет туда PA `HWD_28`).
  - **Таблицы perf:** число состояний, частоты и вольты совпадают с тем, что пробник строит из ADT. Отличаются две таблицы:
    - SRAM: в macOS `max(volt[s], порог)`, где порог ниже значения из `perf-states-sram`; правило выбора порога пока не понятно.
    - Проценты: в macOS `100·(f[i]−f[1])/(f[13]−f[1])`, то есть 0 и у состояния 1.
  - Кольца KSM (`+0x2740`, 4×0x20): `+0x10 = 0x800`, `+0x14 = 0x40`, `+0` — другой VA (`0x72…`), `+0x1c` меняется во время работы. Перед ними `+0x273c = 0x100`.
- **v56 собран и записан на ESP (2026-12-05).** InitData теперь повторяет macOS 27.3.
  - **io_mappings** — ровно таблица macOS (`MACOS_IOMAP`): 30 слотов с реальными регионами (все через `PTE_FW_MMIO`), пустые слоты с `+0x20 = 2`, `+0x18` = смещение от sgx, `+0x10/+0x14` = общий размер и размер элемента. Слот 50 больше не отображается. `--iomap-dummy 0,12,…` оставляет выбранные слоты на пустышках (на случай зависания), `--iomap legacy` = v55. `--real-mmio` из `j gp-mmio` в режиме macos ни на что не влияет.
  - **Шаблон из дампа:** `/mnt/esp/j714c/agx-initdata/hwdata0.bin` и `hwd_gfx1_481.bin` (копии `results/agx-initdata/fw1_2c8.bin` и `fw1_2e8.bin`, только на ESP и в `results/`, не в git). Пробник берёт из него диапазоны HWDATA_0, которые пишет kext (`+0x0..+0x27`, `+0xfa8`, `+0xfb0..+0x273f` с таблицами perf, `+0x27c0..+0x27d7`, `+0x27e8..+0x284f`), и весь `HWD_GFX1_481`; свои указатели оставляет (`+0x28`, `+0xfa0`, GFX1 `+0x8284`, кольца KSM `+0x2740..`). `+0x27e0` = `HWD_27D8`, `+0x27d8` = `HWD_27D8 + 0x8000` (как в macOS), `+0x30 = 0`, `+0x1010 = 0`. `--no-template` = данные v55.
  - В логе: `TEMPLATE: perf table vs ADT-built: differing bytes …` (ожидается: freq 0, volt 0, sram 554, pct 38), строки `IOMAP slot N` (в файле).
  - Офлайн-проверка (сборка InitData на поддельной памяти, сравнение с дампом): io_mappings совпадают во всех полях, кроме VA; HWDATA_0 отличается только указателями, областью `+0x30..+0x63f` (её, видимо, пишет прошивка во время работы) и кольцами KSM; GFX1 — только указателем `+0x8284`.
  - **Что смотреть:** не зависнет ли система от реальных регионов вне sgx (слоты 0, 3, 4, 9–12, 14, 15 — mcc, pmp0, aon-ptd и др.); `+0xe01000`, KSM `+0x21208`, новые записи прошивки, ответы на теги.
- **Результат v56 (2026-12-05): GFX1 упала сразу после барьера.**
  - Шаблон подхватился (`perf … freq 0, volt 0, sram 106, pct 38` — на устройстве ADT отличается от локальной копии `work/adt` в SRAM), 30 реальных слотов io_mappings, система не зависла.
  - INIT и барьер прошли, затем CRASHLOG GFX1: data abort (`ESR 0x96000006`, ошибка трансляции), `FAR = 0xfffffc20c07d80d8`, `x8 = 0xfffffc20c07d8000` — это адрес macOS. В буфере GFX1 по `+0x11a4c` лежит второй указатель macOS (u64 с выравниванием 4, мой поиск с шагом 8 его пропустил), прошивка читает `+0xd8` того буфера. Рядом метки `RT0g`/`RT1g`.
  - GFX: впервые запись CH1F0 типа `0x1a` (одна, на `t+2.0 s`), `CPU_STS 0x6d`. Теги не отправлялись (прогон остановлен падением GFX1).
- **v57 собран и записан на ESP.** `HWD_GFX1_481 +0x11a4c` → новый пустой буфер `HWD_G1_11A4C` (8 страниц). Все диапазоны шаблона просматриваются с шагом 4 на значения, похожие на VA прошивки/ядра (`0xfffffc…`/`0xfffffe…`): известные заменяются своими, неизвестные обнуляются с записью в лог. Офлайн-проверка (`work/tools/initdata_offline_check.py`): GFX1 отличается от дампа только `+0x8284` и `+0x11a4c`.
- **Результат v57 (2026-12-05): GFX1 больше не падает, и GPC впервые сменил perf state.** Краша нет, MMU_FSTS = 0. DC_Init приняли оба ASC: DevCtrl CH1A0 GFX(r=1,m=1,w=1), GFX1(r=1,m=1,w=1). GFX1 сам прочитал свой DC_Init, без companion 0x3c. Регистры AGX: `+0xe01000` (GPC perf state) 0→1, `+0xe01010` = 5, `+0xe01014` = 2. Раньше там всегда был 0. Ещё изменились `+0x211c0` = 0x11, `+0x211e0` → 0x3fffffffffffff, `+0x21148..+0x21160` (4 дескриптора). В CH1F0 появились новые типы сообщений: GFX 0x1a×5; GFX1 0x1a×2, 0x11×1, 0x19×2. У 0x1a чередуется 0/1, у 0x19 — небольшие числа 9/1/1/9/0x64/6. Периодической статистики 0x13 больше нет. RX doorbells 0; CPU_STS GFX 0x6d, GFX1 0x6e.
- **Почему в v57 не ушли теги 15/14 — баг пробника.** Если `gfx1_r != 0`, companion пропускался, но `dc_companion_sent_t` оставался `None`. Из-за этого не срабатывали recheck, kick 0x86 и TX CL_0, и цикл заканчивался по deadline.
- **v58 собран и записан на ESP.** При пропуске companion таймер следующего шага теперь запускается, а в логе появляется строка `.. GFX companion DC skipped`. Остальное как в v57.
- **Результат v58 (2026-12-05): вся последовательность прошла, краша нет, но KSM-слот не зарегистрирован.** Companion пропущен, ушли recheck, тег 15 (`cl0_r=1`) и тег 14 (`cl0_r=2`); `CMDQ_CL +0x18/+0x8000/+0x8030` обновлены. Однако `sgx+0x21008 = 0`, `+0x21038 = 0`, `+0x21208` остаётся 7 (в v40–v55 было 7→4). Тег 14 через 20 мс по-прежнему ставит `+0x21010` бит 49. NOP в HWQ не тронут. Новое: GFX1 пишет в KTrace CH1E0 (2 записи типа 5) и в CH1F0 тип 0x12; в `HWD_GFX1_481` 29 изменённых слов (штампы времени и float 1.0 / 3.33 / 2.56 — похоже на работу DVFS/PPM на GFX1).
- **Почему нет слота:** тег 15 пишет `sgx+0x21008` только при `G[0x109e1c] == 0`. Этот флаг прошивка копирует при INIT из **`HWDATA_0 +0x2730`** (`0x219dc`), kext пишет туда бит `acc+0x11671` (26C5035r `0x8ba6d6c`), а шаблон macOS кладёт 1. При 1 прошивка сама вставляет notifier-команды (`0x19338` в `0xc718/0xc7b4`), а слот KSM, видимо, программирует хост (kext). Рядом: `+0x272c` = `acc+0x500 & 1` (0 в macOS), `+0x2734` = u64 `acc+0x11658`.
- **v59 собран и записан на ESP:** `+0x2730 = 0` поверх шаблона (опция `--hwd0-2730`, по умолчанию 0; `template` = v58). В логе строка `TEMPLATE: +0x2730 1 -> 0`, в заголовке шага 4 `2730=0`. Офлайн-проверка: от дампа отличается только это слово (плюс прежние указатели). Цель —, чтобы тег 15 снова регистрировал слот сам при сохранённом perf state 1; смотреть `+0x21008`, `+0x21208`, EVRING и счётчики `+0x21168..`. Альтернатива — оставить 1 и программировать KSM-регистры из пробника, как kext.
- **Результат v59 (2026-12-05): GPU впервые сам пошёл в память — и получил fault.**
  - Тег 15 зарегистрировал слот: `sgx+0x21008 = 0x31c0042000a04001` (HWQ), `+0x21038 = 1`. Через 20 мс после тега 14: `+0x21010` бит 49, `+0x21208 7→4`, `+0x211c8/+0x211d0 1→0`.
  - Сразу после этого от GFX пришёл RX doorbell (`0x0042…`), в CH1C0 появилась запись (`+0 = 4`, `+0xc = 0xffffffff`), в CH1F0 — новый тип `0x16`. `CPU_STS` GFX `0x6c` (было `0x6d/0x6e`).
  - **`MMU_FSTS = 0x802c81b619`** — первый ненулевой за всё время: бит 0 (fault есть), причина `(>>1)&7 = 4` (нет доступа), чтение. **`MMU_FADR << 6 = 0x42000a04280` = HWQ + 0x280** (низкие 43 бита VA `0xfffffc2000a04000`, тот же адрес, что в дескрипторе `+0x21008`).
  - Причина: все регионы пробника замаплены PTE `0x00c000000000074b` (`OS=1 AP=1 UXN=1 PXN=0`) — по таблице `m1n1 hw/uat.py` это прошивке RW, **GPU — нет доступа**. Общие буферы m1n1 мапит с `AP=0 UXN=1 PXN=1` (обе стороны RW).
  - CRASHLOG нет, обе ASC живы. EVRING пуст, NOP в HWQ не тронут.
- **v60 собран и записан на ESP:** HWQ и EVRING замаплены `PTE_GPU_FW_RW = 0x00e000000000070b` (`OS=1 AP=0 UXN=1 PXN=1`, прошивка и GPU RW); остальные регионы по-прежнему только для прошивки. В логе строка `PTE: FW+GPU RW … for HWQ, EVRING`, в заголовке шага 4 `gpu_pte=hwq`. `--gpu-pte ksm` добавляет `CMDQ_CL`, `--gpu-pte none` = v59. Проверено офлайн (PTE регионов). **Что смотреть:** `MMU_FSTS` (новый fault и по какому адресу), EVRING, счётчики `+0x21168..`, тронут ли NOP в HWQ, новые сообщения после тега 14.
- **Результат v60 (2026-12-05): GPU прочитал HWQ и пошёл дальше — следующий fault по NULL.**
  - Fault на HWQ ушёл. Через 20 мс после тега 14 новые изменения: `+0x21010` младшее поле 1→2, `+0x21030 0→1`, `+0x211f0 0→1`, `+0x211e0 → 0`, `+0xc020 = 0x80b`, `+0xc120 = 1`, `+0x21208 7→4`. Затем, как в v59, RX doorbell, CH1C0 (`4`, `0xffffffff`), CH1F0 `0x16`; `CPU_STS` GFX `0x6c`.
  - **`MMU_FSTS = 0x800901a111`, `MMU_FADR = 0`:** по раскладке Asahi (до G14X, предварительно) — чтение, причина 0 (не замаплено), уровень 2, адрес 0 (или < 0x40). То есть GPU разыменовал нулевой указатель. CRASHLOG нет, EVRING пуст, NOP не тронут.
  - `sgx+0x21100 = 0x4000000000000000` — регистр флагов событий (так же было в v40), не адрес.
- **v61 собран и записан на ESP:** запись HWQ по умолчанию `canary` — тот же NOP, но все u64, кроме известных полей (`+0x00`, маска событий `+0x10/+0x18`, родители `+0x20..+0x120`, типы зависимостей `+0x180`), равны незамапленным адресам `0xca_0000_0000 | смещение << 16` (27 штук: `+0x08`, `+0x128..+0x178`, `+0x188..+0x1f8`). Если GPU читает указатель из записи, `MMU_FADR << 6` назовёт поле; в разделе 6 новая строка `MMU fault decode …`. `--hwq-entry nop` = v60.
- **Результат v61 (2026-12-05):** всё как в v60, включая fault (`MMU_FSTS = 0x800901a111`, адрес 0). Канарейки в записи 0 не задеты, значит NULL берётся не из её полей.
  - **Новая гипотеза:** в v59 первый доступ GPU был к HWQ +0x280, то есть к **записи 1** (+0x80), а не 0. Младшее поле `sgx+0x21010` до звонка = 1, после = 2. Очередь начинает с timestamp/индекса 1, и GPU исполнил нулевую запись 1 — отсюда и NULL.
- **v62 собран и записан на ESP:** `--hwq-index auto` (по умолчанию) перед тегом 14 читает `sgx+0x21010` и кладёт запись (NOP с канарейками) в индекс `(младшие 40 бит) & 0xff` с этим timestamp; запись 0 остаётся. `--hwq-index 0` = v61, `fill` — NOP во все 256 записей (ts = индекс). В логе строка `HWQ +0x21010=… -> next ts …; … run index …`. Проверено офлайн.
- **Результат v62 (2026-12-05): GPU выполнил запись HWQ и записал первое событие — прошивка упала на его разборе.**
  - Перед тегом 14 `+0x21010 = 0x1000000000001` → запись в индекс 1 (ts 1). MMU fault **нет**. Через 20 мс: `+0x21010` 1→2, `+0x21020 0→1`, **`+0x21168 0→0x10000`** (счётчик записи кольца событий 0), `+0x211c8/+0x211d0 1→0`, **`+0x211e0` = канарейка поля `+0x178`**.
  - В EVRING кольцо 0 первая запись от GPU: `+0x00 = 0x0001000000000034`, `+0x10`/`+0x28` — штампы времени (на 1 различаются).
  - **CRASHLOG GFX:** `PC = 0x48370` (`dc civac`), `LR = 0xc270`, `ESR = 0x96000144` (запись, трансляция), `FAR = 0`; стек `0xc26c ← 0xf16c ← 0x262dc ← 0x29c14 ← 0x24e30`; `x20 = x22` = EVRING.
  - **Разбор (локальный образ прошивки):** `0xf140..0xf16c` — цикл по кольцу событий (дескриптор `HWDATA_0+0x2740`: `+0x8` VA, `+0x14` шаг, `+0x1c` индекс чтения). `0xbfc8` — фильтр: слово 0 события, биты 9..15 = очередь (таблица слотов `0xb94d0`), биты 48..55 = индекс записи HWQ (×0x200). `0xc22c` — обработчик: `+0x30` события = указатель на u32 (штамп, бит 0 — флаг), `+0x38` = запись 0x78 Б, `+0x10/+0x18/+0x20/+0x28` — данные/время. Оба указателя 0 → `dc civac` по NULL.
  - **Kext 26C5035r `encodeNOPKickEntry`:** индекс записи = младший байт ts очереди; слово 0 = тип 2 | ts<<2 | очередь<<42 | приоритет<<59; `+0x10/+0x18` = маска флагов событий; зависимости в `+0x20`, `+0x28..`, `+0x180`; **полезная нагрузка 4×u64 в `+0x128..+0x140`**; у `+0x148` чистится младший байт, у `+0x150..+0x16f` — младшие 50 бит; **`+0x178 = 0`**.
  - Дескрипторы колец событий в macOS (`+0x2740`, по 0x20 Б): `+0x00` — второй адрес (не `0xfffffc…`, вид `0x72_0184_8000`), `+0x08` — VA прошивки, `+0x10 = 0x800` записей, `+0x14 = 0x40` шаг, `+0x18` = номер, `+0x1c` — индекс чтения. У нас 64 записи и `+0x00 = +0x08`.
  - **Вывод:** ненулевой `+0x178` (канарейка) включил у KSM отчёт через кольцо событий, а событие без указателей роняет прошивку.
- **v63 собран и записан на ESP (не запускался, заменён v64):** запись HWQ по умолчанию как у kext: канарейки только в полезной нагрузке `+0x128..+0x140`, остальное (включая `+0x08` и `+0x148..+0x1f8`, то есть `+0x178`) = 0. `--hwq-entry canary-all` = v62, `nop` = без канареек. Проверено офлайн.
  - D-скрипт (v2) теперь выгружает и сам объект прошивки (`fw1_obj`, 0x2000 Б): при следующей загрузке macOS по нему можно найти буфер `0xfffffc20c07d8000` и снять его содержимое.
- **v64:** по одному звонку в слот KSM (тег 14) на каждый элемент `--hwq-plan` (по умолчанию `nop,work`).
  - Звонок 1 — запись как в v63 (по образцу kext).
  - Звонок 2 — рабочая запись в формате drm-shim G17G: `+0x10` → страница `KSM_DESC` (u32 селектор 3 в `+0`), `+0x18` → страница `KSM_QREC`; `+0x20`, `+0x28`, `+0x138`, два локатора `+0x150/+0x158`, `+0x178`, `+0x180` — значения из drm-shim.
  - Обе новые страницы отображены FW+GPU RW.
  - В режиме индекса `auto` пишется только запись, которую очередь выполнит следующей (копии в индексе 0 больше нет).
  - Через 20 мс после каждого звонка в лог пишутся `MMU_FSTS`/`MMU_FADR`.
  - Проверено офлайн: 819 страниц, PTE `KSM_DESC`/`KSM_QREC` = FW+GPU RW, запись 1 = `0x0800000000000006`, запись 2 = `0x0800000000000008`.
- **Результат v64:** GFX упал уже на звонке 1 (запись по образцу kext), как в v62. До звонка 2 дело не дошло.
  - Падение: `PC 0x48370`, `LR 0xc270`, `FAR 0`, `ESR 0x96000144`.
  - `+0x211e0` взял 0 из `+0x178` записи, `+0x21168` 0→0x10000, `MMU_FSTS` = 0.
  - В EVRING снова только слово 0 `0x0001000000000034` и два штампа времени.
  - Значит, `+0x178 = 0` событие не отключает.
  - Разбор прошивки:
    - цикл `0xf140` передаёт в `0xc22c` саму запись EVRING;
    - фильтр `0xbfc8` находит запись HWQ (база слота + индекс×0x200) и читает её `+0x20` как маску зависимостей, а `+0x28..` — как сами зависимости;
    - поля события `+0x30` (объект с u32 в `+0`) и `+0x38` (запись 0x78 Б) совпадают с полями рабочей записи drm-shim `+0x10` (объект с селектором) и `+0x18` (запись очереди 0x80 Б).
  - **Вывод:** KSM копирует эти поля в событие, поэтому любая запись с нулями в `+0x10/+0x18` роняет обработчик.
- **v65:**
  - по умолчанию `--hwq-plan work`: один звонок, сразу рабочая запись;
  - в `KSM_QREC` числовые слова из drm-shim:
    - `+0x20 = 0xFFFFFFFF00000000`;
    - поля приоритета `+0x28..+0x3c` для приоритета 1;
    - `+0x40 = 0x119<<32 | 0xFFFFFFFF`;
  - указатели в записи очереди остаются 0: если прошивка упадёт, по сбою будет видно, какое поле ей нужно дальше;
  - проверено офлайн.
- **Результат v65: рабочая запись прошла без падения прошивки, после чего GPU получил ошибку MMU.**
  - После звонка сдвинулось состояние KSM: `+0x21010` 1→2, `+0x21030 = 1`, `+0x211f0 = 1`, `+0x21208` 7→4, `+0xc020 = 5`.
  - Событие не записано (`+0x21168 = 0`, EVRING пуст). GFX и GFX1 живы, crash log нет.
  - `MMU_FSTS = 0x802281b111`. По раскладке m1n1 `R_FAULT_INFO`: чтение, уровень 2, unit `0xd8`, контекст 0.
  - Адрес ошибки: `0x7200340040`.
  - Локаторы рабочей записи — это VA, сдвинутый вправо на 5, в младших 35 битах: `+0x150` → `0x7200340040`, `+0x158` → `0x7200340760`.
  - В drm-shim дескриптор отображён по этому «нижнему» адресу (`COMPUTE_DESCRIPTOR_LOW = 0x7200340000`). У нас TTBR0 контекста 0 был пустым.
- **v66:** добавлены таблицы TTB0 L2 и L3, страница `KSM_DESC` отображена по `0x7200340000` (FW+GPU RW).
  - GPU и прошивка видят одну и ту же физическую страницу.
  - `--desc-alias none` = v65.
  - Дескриптор по-прежнему нулевой, кроме селектора 3.
  - Проверено офлайн: 821 страница, записи L1/L2/L3 верны.
- **Результат v66:** ошибки по `0x7200340040` больше нет: GPU прочитал дескриптор.
  - Дальше — ошибка чтения NULL: `MMU_FSTS = 0x800901a111` (unit `0xd0`), то же значение, что в v60.
  - KSM: `+0xc020 = 0xb`, `+0xc120 = 1`. События нет, падения нет.
  - В drm-shim дескриптор (селектор 3) содержит программу из 40 записей регистров в `+0x40` (по 12 Б: u32 регистр, u64 значение) и вторичную программу из 4 записей в `+0x760`. Локаторы указывают именно на эти массивы.
  - Нулевой дескриптор дал нулевую базу CDM (регистр `0x1A420`).
- **v67:** дескриптор заполнен по схеме drm-shim (контекст 0) как пустое вычислительное задание.
  - CDM указывает на поток из одного терминатора `0x40000000`.
  - Resource, robustness и scratch — нулевые страницы, отображённые в TTB0 по адресам `0x7200344000..0x7200370000`.
  - Указатели для прошивки (scheduler, dispatch A/B, status A/B, shared control, zero page) ведут в обнулённую страницу FW+GPU RW.
  - `--desc-fill zero` = v66.
  - Проверено офлайн: 826 страниц.
- **Результат v67: первое задание выполнено на GPU.**
  - Ошибок MMU нет (`MMU_FSTS = 0`), счётчик кольца событий `+0x21168` 0→0x10000.
  - В EVRING пришло событие: слово 0 `0x0001000000000033`, штампы времени, `+0x30` = `KSM_DESC`, `+0x38` = `KSM_QREC`. Это подтверждает, что KSM копирует в событие поля `+0x10/+0x18` рабочей записи.
  - Затем упал обработчик прошивки: `PC 0x1e2e4` (вызов из `0xca3c`), `ESR 0x96000004`, `FAR 0xc800000000000008`.
  - В `0xca1c` прошивка читает u64 из дескриптора `+0xFAC` и u32 из `+0xFF9`, потом вызывает `0x1e2c0`. Эта функция сразу выходит, если u64 = 0.
  - u64 по `+0xFAC` перекрывается двумя младшими байтами shared control (`+0xFB2`). У drm-shim этот адрес выровнен на 64 КБ (`0xFFFFFC20C08B0000`), поэтому там получается 0. У нас младшие байты были `c800`.
- **v68:** shared control вынесен в отдельную обнулённую страницу FW+GPU RW (`KSM_SHR`), выровненную на 64 КБ, поэтому `+0xFAC` = 0. Проверено офлайн.
- **Результат v68:** прошивка прошла `+0xFAC` и заполнила запись планировщика (`KSM_AUX`): счётчики в `+0x08/+0x18`, указатель на `+0xF40` дескриптора в `+0x74`, идентификатор задания в `+0xb8`, `+0xc0 = 2`. Событие в EVRING опять пришло.
  - Затем падение в `0x18d20` (`FAR 0x14`), в функции `AGFAcceleratorProcessTimeStampQueue` (название из строки ошибки самой прошивки). Её вызвали из `0xe904` с полем записи очереди `+0x10` = 0.
  - Функция читает поля `+0x14`/`+0x10` этого объекта и выходит, если его первое слово (`+0`) = 0.
  - В drm-shim поле `+0x10` записи очереди — нулевая страница job list, `+0x00` — нулевой pointer block, `+0x70` — channel control (queue aux: `+0 = 0x1000000ffff`, `+0x20 = 0x2000000000000`, `+0x30 = 0xff000000`).
- **v69 собран и записан на ESP:** в `KSM_QREC` вписаны эти три страницы (`KSM_PTRS`, `KSM_JOB`, `KSM_QAUX`, FW+GPU RW). `+0x08` (item ring) остаётся 0. `--qrec-fill none` = v68. Проверено офлайн.

### GPU: сверка с drm-shim Gravity Linux для G17G (2026-12-05)

- Источник: ветка `PUBLIC_m5_drm_shim_27.3` в `ADevWithAnIdea/m1n1` (GPL-2.0). Это драйвер прошивки GPU базового M5 (T8142, G17G) под **ту же сборку прошивки 27.3 26C5035r**. Локальная копия только для чтения — `work/ext/gravity-m1n1` (вне git). Подробности на английском — в `docs/t6050/gpu.md`, раздел «Comparison with Gravity Linux's G17G drm-shim».
- **Совпадает с нами:**
  - холодный старт двух ASC, handoff, UAT, `0x81`/`0x09`;
  - таблица каналов REG_B `+0x20` (17 × 0x20);
  - служебный канал 12 (`+0x1a0`) = наш DevCtrl CH1A0 со звонком `0x84…11`;
  - `+0x4c0` = 0x15/0x2a, наши типы DC_Init;
  - io_mappings `+0x640`, дескрипторы колец событий.
  - Звонок `0x83|n` — канал `n−2`: compute = канал 8 (`…0a`), render = каналы 6/7 (`…08`), наш TX CL_0 (`…02`) = канал 0.
- **KSM — тот же механизм:**
  - их селектор 15 = наш тег 15 (регистрация очереди, pipe 2 = compute);
  - селектор 14 = наш тег 14 (событие и звонок);
  - селектор 3 = дескриптор compute;
  - страница «queue context» (256 × 0x200) = наш HWQ.
  - Рабочая запись: `+0x00 = 0x1000000000000004 + qi<<42 + 4·idx`, `+0x10` = дескриптор, `+0x18` = запись очереди, `+0x20 = 0xFFFF080000000001`, **`+0x178 = 0x003FFFFFFFFFFFFF`** (то самое значение `+0x211e0`), `+0x180 = 1`.
  - Отсюда падение в v62: GPU кладёт `+0x10/+0x18` записи в `+0x30/+0x38` события, а у нас они были 0.
- **Отличия G17X:** HWDATA 0x2850 против 0x3ef4. Слова версии в INIT: у них для 27.3 `0x6339/0x83a0/0x0c8b`, у нас `0x4339/0x8728/0x0c8e` — проверить по kext 26C5035r. Адреса и io_mappings свои.
- **План переноса:**
  1. Запись KSM как у них (`+0x178`, `+0x180`, `+0x20`, `+0x10/+0x18` на замапленные страницы) — проверить, что событие больше не роняет GFX.
  2. Правильный путь: запись очереди и кольцо элементов на канале 8, сначала только селектор 15, потом `[15, 3, 14]` с пустым CDM, звонок `…0a`.
  3. Перенести дескриптор compute, VM контекста 1 и проверку отчёта/штампа под нашу раскладку.

### GPU: быстрый путь через backend Gravity (2026-12-05)

- Решение: не доводить пробу по одному полю, а запустить на устройстве backend прошивки из Gravity (G17G, та же сборка 26C5035r) и переносить только отличия G17X.
- План, таблица вызовов прокси и список отличий G17G → G17X — в `work/agx-local/README.md`.
- Написан локальный транспорт `work/agx-local/local_proxy.py` (заменяет прокси m1n1 на самой машине). Проверен на macOS с имитацией памяти и настоящим ADT; на устройстве ещё не запускался.
- 2026-12-06: карта G17G ↔ G17X (`work/agx-local/T6050_PROFILE.md`). Корень InitData и main config совпадают по формату. Отличаются версии корня, HWDATA (0x3EF4 против 0x2850) и константные страницы. Раскладку VA оставляем как у Gravity, объекты собираем в формате G17X.
- Шаг 1 профиля: `t6050_profile.py` (параметры устройства без проверки T8142, совпадает с Gravity на данных T8142) и команда `j gp-info` → `/root/agx-info.log`. Она читает реальные ID-регистры GPU (версия, кластеры, ядра) и пишет, чем T6050 отличается от квалификации Gravity. Значения perf не логируются.
- Что даёт Gravity: их drm-shim на M5 Air выполняет compute и render (8 вложений по 64 КБ) через Honeykrisp (Vulkan из Mesa), с шейдерами, собранными компилятором Metal. Порта компилятора Mesa для G17 нет; отправка синхронная, на Python.
- `j gp-info` на устройстве (2026-12-06) — первый запуск кода Gravity на M5 Max: Python 3.14 и m1n1 работают, регистры ID прочитаны. Версия GPU `0x0b041100` (G17, вариант 0x4, ревизия 0x11; у M5 — вариант 0x2, ревизия 0x20). 4 кластера по 10 слотов, включено по 8, всего 32 ядра (совпадает с `system_profiler`). CNTFRQ = 1 ГГц. Подробно — в `work/agx-local/T6050_PROFILE.md`.
- Шаг 2 профиля (2026-12-06): `work/agx-local/g17x_initdata.py` собирает InitData M5 Max в раскладке VA Gravity. Офлайн-тест — 16 PASS. Находки: macOS на G17X кладёт объекты по тем же VA, что на M5; объект +0x481 у G17X в 2,6 раза больше и вынесен на `0xFFFFFC20C0A00000`; на HWDATA +0xFA0 стоит новый указатель.
- **Ошибка в пробе (v50–v69):** блок perf, который проба собирает из ADT, не совпадает с блоком kext macOS — таблица SRAM +0x1524, таблица масштабов +0x1964, относительные таблицы +0x19E4/+0x1A28 (проба пишет проценты на +0x1A24, сдвиг на 4). В backend по умолчанию берём блок kext из дампа.
- Шаг 3 профиля (2026-12-06): `work/agx-local/t6050_boot.py` загружает прошивку GPU через путь Gravity (`G17GBootRuntime`) с нашим InitData G17X. Handoff и привязка L1 сделаны как в пробе. Офлайн-прогон подготовки проходит. На устройстве: `j gp-boot` сразу после загрузки (до `gp-mmio`), лог `/root/agx-boot.log`, цель — `INITDATA ACK` от обеих ASC.
- Шаг 3, запуск 1 (2026-12-06): `j gp-boot` повесил Mac, лог не сохранился. Найдена ошибка карты MMIO: слот 20 (AFR) у Gravity сплошной, а экземпляры AFR лежат с шагом 0x200000 (та же ошибка, что в пробе v44, исправлена в v47). Исправлено. Лог теперь с `fsync` на каждую строку, отметками этапов и первым обращением к каждой странице `/dev/mem`. По умолчанию `--sparse none`. Подробности — в `work/agx-local/T6050_PROFILE.md`.
- Шаг 3, запуск 2 (2026-12-06): снова зависание. По фото экрана последней была запись `UAT_TLB_INV` (`0x2300d08030`) при выключенном питании GPU: так `local_proxy` эмулировал `tlbi` из подготовки Gravity. v3 делает эту запись только при включённом GPU и один раз сразу после включения. Лог не сохранился: по журналу ext4 видно, что всё записанное через `sync`/`fsync` осталось в кеше SSD и пропало при принудительном выключении (как у `smp-scan64`). `gp-boot` теперь выводит `write_cache` очереди NVMe и на время сессии включает `write back`, чтобы ядро слало Flush. `work/tools/read-linux-log.py` теперь проигрывает журнал (только чтение) и умеет `--journal-info`.
- Шаг 3, запуск 3 (2026-12-06): **обе ASC GPU ответили на INITDATA** (`0x0009000000000000`) через загрузчик Gravity с нашим InitData G17X, Mac не завис, лог сохранился. До ACK 0,55 с. Очередь NVMe и раньше была `write back`, так что лог в запуске 2 пропал из кеша SSD, несмотря на Flush. Следующий шаг — compute-smoke Gravity.
- Шаг 4 (2026-12-06), подготовка: `j gp-boot compute` — после загрузки запускает эталонный compute Gravity (64 float, страница 16 КБ, сверка с ожидаемым). Две ассемблерные вставки Gravity заменены на Python в `local_proxy`. Офлайн-тест 10 PASS. На устройстве ещё не запускалось.
- Шаг 4, запуск 1: загрузка прошла, compute остановился до обращений к прошивке: канал 12 не в состоянии `(0, 0, 1)`. Эту единицу у Gravity ставит одна константа G17G, а мы её не задавали (`--sparse none`). v5: режим `--sparse cursor` (по умолчанию для `compute`) — нулевые страницы плюс только этот указатель.
- Шаг 4, запуски 2–4: с константами G17G (`--sparse gravity`) прошивка приняла старт канала, контекст и объекты compute. Затем secondary ASC (GFX1) упала на нулевом указателе: поле `+0x788` общего объекта по `+0xB8` корня secondary, в macOS его заполняет драйвер (флаг «AP занят»). По пути исправлен пул (выделение поперёк двух огромных страниц), разрешён разбор отчёта о падении на T6050, после падения снимаются образы прошивок. v8: `--ap-word` — указатель на собственное слово 1.
- **Свой kernel-драйвер `agx_g17x` (2026-12-07), `work/agx-driver/`.** DRM-драйвер вне дерева ядра, UAPI `asahi` на render node. Run 3: VM/GEM — 43 проверки PASS, 200 циклов без утечки памяти. Run 4: транспорт поднялся, но работа 0 получила UAT fault на `0x10000018000` — тест не мапил нулевые страницы пользовательской раскладки Gravity. Run 5: с этими страницами 4200/4200 работ сложения дали точный результат, очередь пересоздана 33 раза, ~1 мс на работу, подготовка транспорта 5 мс. Первая работа идёт сразу в пустую очередь, граф первой работы Gravity не нужен. Сборщик работ на C (`agx_cwave.c`) побайтно совпадает с Python Gravity на 4200 работах (`test_host_compute`). Входной образ теста (`agx-compute-in.bin`, с support-регионом macOS) делает `work/agx-local/gen_compute_inputs.py`, он лежит только на ESP. Дальше: страницы Gravity перенести в драйвер, свой шейдер и свой support-регион, потом Mesa.
- **Драйвер: своя страница и fence завершения (2026-12-08), прогоны 6–12.**
  - Нулевые страницы раскладки Gravity теперь мапит сам драйвер при создании очереди (`fixed_mask`); тест их больше не биндит, образ теста — 10 страниц вместо 69. Нужна одна страница, `0x10000018000` (прогон 9): незамапленные чтения шейдера и так дают ноль. Bind и unbind поверх страницы драйвера отклоняются (`-EINVAL`).
  - Прогоны 6–9 нашли гонку: `SUBMIT` возвращался до того, как результат виден CPU — до 814 из 4200 работ опаздывали, максимум на 26 мкс. Фолтов UAT нет (прогон 7, `fault_check`). Постоянный flush ID 9 гонку не убрал (прогон 9).
  - Зонд `probe_out` (прогоны 10–11) засекал каждый сигнал относительно появления результата: отметки status, retirement, регистр CDM и счётчик shared `+0x74` приходят раньше; позиция кольца событий 0 — на 100–250 мкс позже; сообщение-событие прошивки (ep `0x20`, тег `0x42`) — примерно вместе с результатом. Ни в одной работе кольцо и сообщение не пришли раньше результата вместе.
  - Новый fence (`fence=1`, по умолчанию): status + позиция кольца 0 = номер работы + сообщение-событие. **Прогон 12: 4200/4200, опозданий 0, ~0,94 мс на работу.** Подробности — спецификация 0.3, §6.2 и §8.4.
- **Шаг 2: своя стартовая программа add через ассемблер (2026-12-08), `work/g17x-isa/`.**
  - Дизассемблер applegpu (G13) G17X не понимает, поэтому кодировки расшифрованы «чёрным ящиком»: компилятор Metal на этом Mac, меняем одно свойство ядра и сравниваем байты (`corpus.py`, `exp.py`, `bitmap.py`). Выход компилятора лежит только локально (`corpus/`, в git не попадает).
  - Расшифровано: mov imm32 (и регистры r16+ через бит 6 байта 2), загрузки и записи в память (значение, база, индекс, смещение в байтах, число слов, слот ожидания), перенос GPR → uniform, короткая форма fadd/fmul/ffma, длинная форма fadd (dst, источники, отрицание, модуль, подсказки cache/discard), 8-битная float-константа (1+3+4, смещение 3). Факты — в `docs/t6050/gpu-isa.md`.
  - CDM указывает не на тело ядра, а на стартовую программу (пролог драйвера + константная программа ядра, 177 байт). Тело ядра лежит в support-регионе — это шаг 3. Отличия G17X от G17G в стартовой программе — два значения, оба ×4 (кластеры) и адрес таблицы.
  - `asm.py` (свой мини-ассемблер) + `launch.py`: стартовая программа собирается из текста; нерасшифрованные инструкции пока записаны как `raw` с именем. `test_asm.py`: 50/50 совпадений байт-в-байт (тело add, 42 длинных и 17 коротких float-инструкций, стартовая программа G17G Gravity и G17X macOS).
  - `gen_compute_inputs.py` теперь берёт стартовую программу из ассемблера и сверяет её со старым путём. Образ `agx-compute-in.bin` вышел побайтно равен проверенному на устройстве в прогоне 12, так что новый прогон не нужен.
  - Дальше: расшифровать оставшиеся `raw` (пять инструкций пролога и `23 00 07 02 …`), затем свой support-регион (шаг 3).
