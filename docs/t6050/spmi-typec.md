# SPMI (Gen4) and USB-C PD controllers

## SPMI register layout differs by generation

ADT SPMI nodes on t6050 have `gen = 4`. The Linux `spmi-apple` driver implements the Gen0 layout.
Gen4 offsets:

| Register | Gen0 | Gen4 |
|---|---|---|
| status | +0x000 | +0x200 |
| command | +0x004 | +0x210 |
| reply | +0x008 | +0x220 |
| IRQ mask | +0x020 | +0x400 |
| IRQ ack | +0x060 | +0x600 |
| "RX empty" status bit | 24 | 30 |

With the Gen0 layout every transaction fails (`failed to wait for RX FIFO not empty`, -110).
Patch `kernel/patches/spmi_apple_gen4.py` (notifications off, polling).

## Buses

| Bus | Address | IRQ | Devices |
|---|---|---|---|
| nub-spmi-a0 | `0x28a188000` | 761 | hpm0 @0xc, hpm1 @0xa, hpm5 @0x8 |
| nub-spmi-a1 | `0x28a1a8000` | 763 | hpm2 @0xc |
| nub-spmi0 | `0x28a014000` | 726 | PMU `pmu,abbey` @0xe |

## PD controllers

`usbc,sn201202x,spmi`, handled by Asahi `tipd/spmi.c`. Requires `CONFIG_TYPEC_TPS6598X=y`:
`drivers/usb/typec/tipd/` is only built under that option.

The ADT hpm nodes have three interrupts (types 0, 2, 3 = irq, sleep, wake) and **no "select"**.
Patch `tipd_spmi_no_select.py` (polling).

| Linux port | PD | Physical port | ATC |
|---|---|---|---|
| port0 | hpm0 | left rear | ATC0 |
| port1 | hpm1 | left front | ATC1 |
| port2 | hpm5 | MagSafe (sink, PD) | — |
| port3 | hpm2 | right | ATC2 |
