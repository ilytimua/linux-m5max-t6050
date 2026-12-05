# PMP (power management processor)

Result: PMP firmware boots and reports "PMP started" under Linux with the Asahi Rust driver
`drivers/soc/apple/pmp.rs` plus RTKit fixes below.

## Blocks

| Block | Address | Notes |
|---|---|---|
| PMP SRAM (firmware) | `0x284500000`, size `0x100000` | loaded by iBoot, **not started** in this boot path |
| PMP ASC (ascwrap-v6) | `0x284e00000` | `+0x44` bit 4 = run; read single words only |
| PMP IORVBAR | `0x284850000` | reads `0x284500001` (SRAM base, locked) |
| PMP mailbox | `0x284e08000` | IRQ 396–399 |
| PMP DART | `0x2841a0000`, size `0xc000` | IRQ 371, locked by iBoot, stream 0 |

At boot: SMC ASC `+0x44 = 0x10` (running), PMP ASC `+0x44 = 0x00` (halted).

## What was needed

1. **DART without `apple,dma-range`**: the DART is locked, so Linux limits it to ias = 36 bits; a
   dma-range above that makes every buffer allocation fail (-12).
2. **Start system endpoint 7.** The firmware announces endpoints 0, 1, 2, 3, 4, 7 and 0x20; RTKit
   refuses to boot unless all system endpoints are started. Patch `rtkit_ep7.py`.
3. **EP7 is CoreAnalytics**, with its own message format:
   - type bits 55:54 (0/1 buffer request, 2 event);
   - unit bits 53:52 (1 = 4 KiB, 2 = 1 MiB, 3 = 2 MiB);
   - count bits 51:44;
   - IOVA bits 43:0.

   Buffer reply: `1<<54 | unit<<52 | count<<44 | iova`. Event ack: `3<<54 | (msg & 0xffff00000000)`.
   Patches `rtkit_ep7_rx.py`, `rtkit_ep7_coreanalytics.py`.
4. **Cold boot instead of wake**: the PMP was halted, so use `apple_rtkit_boot()` (the firmware
   acknowledges power itself after EPMAP), not `apple_rtkit_wake()`. Patch `pmp_cold_boot.py`.
   `rtkit_pwr_on_fallback.py` sends SET_IOP_PWR_STATE ON if no ack arrives.
5. **Tunables**: the firmware asks for named properties (`afc-turbo-enable`, `pm-ptd-ranges`, …)
   and crashes with a data abort if `pm-ptd-ranges` is missing. They are passed as
   `apple,tunable-<name>` DT properties generated from the ADT `iop-pmp0-nub` node
   (`kernel/gen_pmp_tunables.py`, generated locally, values not committed). Some optional ones are
   absent on t6050 (`fast-die-ctrl-loop`, `ane-*-bw-*`, `afi-sld-bw-*`); the firmware continues.

DT also needs `apple,dram-vendor-id` and `apple,board-id` (patched into the firmware boot args).
