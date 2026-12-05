# Internal keyboard: MTP + dockchannel

Result: internal keyboard works. Trackpad not tested yet (needs the AFE/STM reset GPIO and
trackpad firmware).

## Blocks

| Block | Address | Notes |
|---|---|---|
| MTP ASC | `0x294600000` | `rtk-helper-asc4`, RTKit protocol 12 |
| MTP SRAM | `0x294c00000`, size `0x100000` | firmware preloaded by iBoot (`pre-loaded = 1`) |
| MTP mailbox | `0x294608000` | IRQ 676–679 |
| MTP DART | **`0x294800000`**, size `0xc000` | IRQ 659 |
| dockchannel (irq) | `0x294b14000` | IRQ 660 |
| dockchannel data | `0x294b28000…` | |

## Key finding: DART stream 0

`mtp.iommu-parent` in the ADT points at `/arm-io/dart-mtp/mapper-mtp` with `reg = 0`, so MTP and
mtp-transport use **stream 0** (it is 1 on t6031). With the wrong stream MTP answers RTKit HELLO
but never acknowledges the power state (`Failed to wake up coprocessor`). The DART has an
`error-reflector`, so the errors do not show in its own ERROR register.

Other DART details:
- `apple,dma-range` from ADT `vm-base 0x10000004000` / `vm-size 0xffff0000`;
- `+0x8000` from the DART is not a DART (guessing the address by analogy with M3 gave
  `Too many streams (506 > 256)`);
- iBoot leaves the MTP DART disabled (`ENABLE_STREAMS 0`).

## Firmware memory

Firmware segments in SRAM and a log buffer in DRAM are reserved via `memory-region`. Their DRAM
address changes per boot, so the loader takes it from the live ADT.

## Kernel options

APPLE_MAILBOX, APPLE_RTKIT(_HELPER), APPLE_DART, APPLE_DOCKCHANNEL, HID_DOCKCHANNEL, HID_APPLE.
