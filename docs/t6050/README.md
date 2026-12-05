# Apple t6050 (M5 Max, MacBook Pro J714c) — hardware notes from Linux bring-up

Notes collected while bringing up Linux 7.1 (Asahi-based tree) on a MacBook Pro 14" M5 Max
(Mac17,7, board J714c, SoC t6050, chip id 0x6050, CPU MIDR part 0x68 "Sotra C").
Everything here was measured on real hardware from m1n1 or from Linux, unless marked otherwise.

What is deliberately **not** in these files: Apple binaries, raw ADT dumps, serial numbers or
other machine identifiers, per-machine calibration/tunable values, and excerpts from
disassembled Apple firmware.

Addresses are physical. "ADT reg[N]" is the Nth (address, size) pair of the ADT node, with the
arm-io base 0x200000000 added. Register widths are given explicitly where they matter: on t6050
several blocks hang the bus on accesses of the wrong width.

## State of the port

| Component | State | File |
|---|---|---|
| Boot path (raw m1n1 stage 1 → stage 2 + Linux) | works, no PC needed | [boot.md](boot.md) |
| AIC v3, timer, early console, framebuffer | works | [aic-console.md](aic-console.md) |
| PMGR power states (three register groups) | works for the domains below | [pmgr.md](pmgr.md) |
| NVMe (ANS + SART v4) | read/write, Fedora root on it | [nvme.md](nvme.md) |
| SMC (battery, power button, reboot/poweroff) | works | [smc.md](smc.md) |
| SPMI Gen4 + USB-C PD (sn201202x) | works, 4 ports | [spmi-typec.md](spmi-typec.md) |
| USB 2.0 data (DWC3, ATC PHY in USB2-only mode) | works (high-speed) | [usb2.md](usb2.md) |
| Internal keyboard (MTP + dockchannel) | works; trackpad not yet | [mtp.md](mtp.md) |
| PMP coprocessor | boots and runs | [pmp.md](pmp.md) |
| Secondary CPUs (SMP) | **works, 18 cores** — needs the macOS 27.3 (mBoot-20457.60.65) iBoot; see below | — |
| CPU DVFS (`cpufreq`, 3 clusters) | **works, 3 clusters (300 MHz – 4.38/4.61 GHz, `schedutil`)** | [cpufreq.md](cpufreq.md) |
| GPU (`sgx`, `gfx-asc`, `gfx1-asc`) | PMGR group 3, `sgx` ID/core masks (32 cores), and dual ASC (`gfx-asc` + `gfx1-asc`) RTKit v12 `HELLO`/`EPMAP` (`[0, 1, 32, 33]`) verified; `kboot_gpu.c` reservation active | [gpu.md](gpu.md) |
| USB 3, Wi-Fi (PCIe), DCP, audio, camera | not started | — |

## Краткое описание (по-русски)

Заметки по железу t6050, собранные при переносе Linux. По каждому компоненту — отдельный файл:
адреса, регистры, ширина доступа, порядок действий, что проверено на железе и какие патчи ядра это
реализуют (`kernel/patches/`). Файлы на английском, чтобы их можно было сразу передать Asahi.
Бинарников Apple, дампов ADT, серийных номеров, калибровок и выдержек из прошивок Apple здесь нет.

## SMP (all 18 cores)

Works since the macOS 27.3 boot loader fix ("Only a single core is available when you boot Linux ... from a custom
raw boot object on Mac computers with M5 Pro, M5 Max, and M5 Ultra"): the raw boot object must be installed on a
volume whose OS is macOS 27.3 or later. With an older iBoot the cores power up but never execute code.

What else is needed:
- m1n1 starts the cores with the PMGR CPU start block at `0x280688000` (same offset as M3/M4 Pro/Max). On t605x the
  `+0x4` mask is numbered linearly by cpu-id (6 cores per cluster): write `1 << cpu_id`, then
  `+0x8 + 4*cluster = 1 << core`. Upstream m1n1 uses `1 << (4*cluster + core)`, which is wrong here.
- DT: 18 cpu nodes, `enable-method = "spin-table"`; MPIDR `0x8004XXYY` for the M cores (clusters 0, 1),
  the P cores (cluster 2) as reported by the cores (m1n1 fixes `reg` on t605x).
- Kernel: `idle=nop` and `arm64.nowfxt` (passed by m1n1). This tree needed `kernel/patches/no_wfxt_delay.py` so that
  `__delay()` honours `arm64.nowfxt`; without it WFIT corrupted registers once all cores were online.
