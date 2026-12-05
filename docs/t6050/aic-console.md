# AIC v3, timer, early console, framebuffer

## AIC

- Node `aic`, compatible `aic,3` in ADT; Linux: `"apple,t6050-aic3", "apple,t8122-aic3"`.
- reg: core `0x280400000` size `0x1cc000`, plus the event block (see DTS).
- Works with the existing Asahi AIC v3 driver once the locked system registers are left alone.

### Locked system registers

`aic_init_cpu()` writes several Apple registers that are write-locked on t6050 (undefined
instruction at EL2):

| Register | Encoding |
|---|---|
| `SYS_IMP_APL_VM_TMR_FIQ_ENA_EL2` | S3_5_C15_C1_3 |
| `SYS_IMP_APL_PMCR0_EL1` | (PMU control) |
| `SYS_IMP_APL_UPMCR0_EL1` | (uncore PMU control) |

Patch `kernel/patches/aic_sysregs_locked.py`: DT property `apple,sysregs-locked` on the AIC node
skips these writes. With it the arch timer runs through AIC FIQ normally.

`kvm_arm.mode=nvhe` does not help: E2H is always 1 on these cores
(`ID_AA64MMFR1_EL1[11:8]: impossible override`).

## Fast IPI

`IPI_RR_LOCAL` = S3_5_C15_C0_0, `IPI_RR_GLOBAL` = S3_5_C15_C0_1 are usable from Linux
(bits 7:0 core, 23:16 cluster). The boot CPU's MPIDR is `0x80040000` (Aff2 = 4 marks an M-core
on M5; P-cores use Aff2 = 1).

## Early console and framebuffer

- Patch `kernel/patches/applefb_earlycon.py` adds an early parameter to
  `drivers/firmware/efi/earlycon.c`: `applefb=<base>,<width>,<height>,<stride>` (32 bpp),
  used with `earlycon=efifb`. The loader fills it from m1n1's boot args.
- Later, `simpledrm` takes over the iBoot framebuffer (`apple,simple-framebuffer`, filled by m1n1).
  `fbcon=font:TER16x32` gives a readable console at 3024×1964.

## Watchdog

`apple,t8103-wdt` at `0x28836c000` (IRQ 721) works for `reboot` when SMC is not available.
