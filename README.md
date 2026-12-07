# Linux on Apple M5 Max (t6050) — unofficial bring-up

Personal, **unofficial**, experimental work on running Linux on the Apple M5 Max
(SoC **t6050**, chip id 0x6050), tested on a MacBook Pro 14" **Mac17,7, board J714c**.
It should be relevant to other M5 Max machines too, but only J714c has been tested.

The boot loader is a fork of m1n1: [m1n1-m5max-t6050](https://github.com/ilytimua/m1n1-m5max-t6050).
This repository holds everything else: the device tree, kernel patches and configs, the
initramfs/rootfs scripts, test probes, install notes and the hardware notes.

## Honest note: AI-assisted work, not an Asahi contribution

This work was done with heavy help from an AI assistant (Anthropic's Claude), driven and
tested on real hardware by me. **This is not an Asahi Linux contribution** and is not
endorsed by the Asahi Linux project. Asahi does not accept AI/LLM-assisted work
(<https://asahilinux.org/slop/>), so please do not submit code from here upstream and do not
report problems with it to the Asahi developers. Everything here is experimental: it can hang
the machine, and the NVMe write path is deliberately restricted to one partition. Use at your
own risk.

## Thanks to Asahi Linux

Huge thanks to the [Asahi Linux](https://asahilinux.org/) developers. This port stands
entirely on their work: m1n1, the Asahi kernel tree and its drivers (AIC, DART, NVMe/ANS,
SART, RTKit, SMC, SPMI, Type-C, DWC3/ATC PHY, the GPU driver) and years of reverse
engineering. Special thanks for their bug report to Apple about secondary CPU cores not
starting from a custom raw boot object on M5 Pro / M5 Max / M5 Ultra: the fix in the
macOS 27.3 boot loader is what made all 18 cores work here. Without their base drivers and that
bug report, everything would have been much harder.

## State

| Component | State |
|---|---|
| Boot (raw m1n1 stage 1 → stage 2 + Linux), no second computer needed | works |
| AIC v3, timer, early console, framebuffer (simpledrm, 3024×1890) | works |
| Secondary CPUs | **18 cores** (needs the macOS 27.3+ boot loader on the volume with the raw boot object) |
| CPU DVFS (`cpufreq`, 3 clusters) | works |
| NVMe (ANS + SART v4) | read/write, writes limited to the Linux partition |
| SMC: battery, charging, power button, reboot, poweroff | works |
| SPMI Gen4 + USB-C PD, USB 2.0 (DWC3) | works |
| Internal keyboard (MTP + dockchannel) | works; trackpad in progress |
| PMP coprocessor | boots and runs |
| GPU | compute through our own kernel driver `agx_g17x` (`work/agx-driver/`, asahi UAPI): 4200 of 4200 add works exact, about 1 ms each; firmware transport derived from Gravity Linux's drm-shim; no render, Mesa or Vulkan yet |
| USB 3 / Thunderbolt / DisplayPort, Wi-Fi, audio, camera | not done |

Details per component: [docs/t6050/](docs/t6050/README.md) (English).

## Layout

- `docs/t6050/` — hardware notes: addresses, registers, access widths, sequences, what was
  verified on hardware.
- `kernel/` — device tree `t6050-j714c.dts`, kernel patch `patches/linux-j714c.patch` (against
  AsahiLinux/linux `asahi` @ `94fb23346`) and the small patch scripts in `patches/`, kernel
  configs, initramfs (`init`, `rootfs/`, `make_initramfs.sh`), image build
  (`make_standalone.sh`, `make_stage1.sh`), Fedora rootfs (`make_rootfs.sh`), install and test
  notes (`INSTALL_*.md`, `TEST_*.md`), m1n1 proxy scripts (`t6050_*.py`, `pc_*.sh`).
- `kernel/rootfs/bin/` — test probes run on the device (SMP, cpufreq, NVMe, GPU bring-up).
- `work/agx-driver/` — the experimental GPU kernel driver and its tests (see its README).
- `out/` — first m1n1 install and host setup notes, udev rule.
- `work/README.md` — the full bring-up log (in Russian), `work/tools/` — ADT helpers.

Install/test notes use placeholders such as `<MAIN-VOLUME-GROUP-UUID>`, `<LINUX-PARTUUID>` and
`YOUR-ESP-PARTUUID`; fill in your own values. `kernel/linux-window.conf` describes the author's
partition layout: regenerate it with `make_linux_window.sh` before building a kernel that writes
to NVMe.

## What is not here

No Apple binaries or firmware, no kernelcache or ADT dumps, no serial numbers, ECID or other
machine identifiers, no per-machine calibration/tunable values, and no excerpts from
disassembled Apple code. Files that need such data are generated locally from your own machine
(for example `kernel/gen_pmp_tunables.py` writes `t6050-j714c-pmp-tunables.dtsi` from your ADT,
`kernel/tools/mtfw2hidf.py` converts the trackpad firmware from your macOS install).

## License

- `kernel/patches/` (changes to Linux): GPL-2.0-only, like the Linux kernel.
- Device trees (`kernel/*.dts`): GPL-2.0+ OR MIT (see their SPDX headers), like the Asahi trees.
- `kernel/m1n1-t6050.patch`, `work/sptm-probe/*.patch` (changes to m1n1): MIT, like m1n1.
- Everything else (scripts, probes, docs): MIT, see [LICENSE](LICENSE).

## Кратко по-русски

Личный неофициальный проект: Linux на MacBook Pro M5 Max (Mac17,7, J714c, t6050). Сделано с
помощью ИИ (Claude), это **не вклад в Asahi Linux** — не отправляйте отсюда ничего в Asahi и не
пишите им об ошибках этого кода. Огромное спасибо разработчикам Asahi Linux: без их базовых
драйверов и их баг-репорта в Apple о запуске ядер на M5 Pro/Max/Ultra всё было бы гораздо
сложнее. Работают: загрузка без ПК, 18 ядер, cpufreq, NVMe, SMC, USB 2.0, клавиатура; на GPU
вычисления идут через собственный драйвер ядра `agx_g17x` (4200 из 4200 работ без ошибок; рендера и Mesa пока нет). Журнал всех шагов — `work/README.md`.
