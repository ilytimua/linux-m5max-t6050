# Boot path

## Overview

- m1n1 is installed as a **raw** boot object (`kmutil configure-boot --raw`) on a second macOS
  volume in Permissive Security. In this path m1n1 runs at **EL2** directly; nothing runs above it.
- Stage 1: plain m1n1 with `CHAINLOADING=1`, reads `chainload=<partuuid>;m1n1/boot.bin` from a
  FAT32 ESP on the internal SSD (m1n1's own NVMe/ANS + SART v4 support works on t6050).
- Stage 2 (`m1n1/boot.bin`): m1n1 + `chosen.bootargs=` + DTB + `Image.gz` + initramfs, built by
  `kernel/make_standalone.sh`. Updating the kernel = replacing this file.

## Quirks found on t6050

1. **Raw image size must be a multiple of 16 KiB.** Otherwise iBoot does not start it (blinking
   Apple logo, then recovery). `make_standalone.sh` pads the image with zeros.
2. **DAPF writes to `dart-aop` (and `dart-isp0`) cause an SError** in m1n1's `dapf_init_all()`
   (reported at `0x2890fc180`). These DARTs belong to firmware that does not run in this boot
   path. Workaround used during bring-up: skip DAPF for those nodes (see
   `kernel/m1n1-t6050.patch`).
3. **Apple system registers are write-locked** (`apple_sysregs_unlocked = false`, as on M4):
   - RVBAR of every core is already locked by iBoot to the m1n1 base;
   - Linux must not write `SYS_IMP_APL_VM_TMR_FIQ_ENA_EL2` (S3_5_C15_C1_3), `PMCR0`, `UPMCR0`
     (undefined instruction) — see [aic-console.md](aic-console.md).
4. **CPU cores**: E2H is always 1 (no nVHE), so Linux stays at EL2; KVM is disabled.
5. Our stage 2 skips m1n1's `smp_start_secondaries()` on t6050; Linux runs on one core.

## Memory map facts

- DRAM base `0x10000000000` (36 GiB on this machine).
- The low part of the iBoot-provided area right below the stage 1 image contains the ADT and other
  iBoot-provided data; the experiment kernel reserves `0x10004000000–0x10006000000`
  (`reserved-memory/j714c-rvbar`) so Linux never allocates there.
- iBoot framebuffer: 3024×1964, 30 bpp, stride `0x2f40`, address varies per boot (taken from m1n1
  boot args).

## Console

- m1n1's console inside the Mac is the dockchannel UART at `0x288e28000`, not `uart0`.
- `uart0` (`0x505200000`, `apple,s5l-uart`, IRQ 1359) exists but is not wired to anything usable.
- Linux early output: framebuffer earlycon, see [aic-console.md](aic-console.md).
