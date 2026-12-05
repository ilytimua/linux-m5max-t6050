# PMGR power states

## Where the PS registers are

Each ADT `pmgr/devices` entry is 48 bytes:

| Offset | Size | Meaning |
|---|---|---|
| 0x04 | u16 | parent device id |
| 0x10 | u32 | PS register index: `(value >> 3) & 0x1fffff` |
| 0x13 | u8 | **PS register group** (not an ADT `reg` index) |
| 0x1a | u16 | device id |
| 0x20 | 16 bytes | name |

Register address = `group_base + index * 8`. Group bases come from ADT `pmgr/ps-groups`
(12 bytes per group: ADT reg index, offset):

| Group | Base | Notes |
|---|---|---|
| 0 | pmgr reg[0] = `0x280600000` | most SoC domains, CPU cores |
| 1 | pmgr reg[1] = `0x280900000` | e.g. ANS |
| 2 | pmgr reg[9] = **`0x288300000`** | AON block (also holds the watchdog) |
| 3, 4, 5 | reg[51], reg[46], reg[49] | not used yet |

A common mistake (ours too): treating byte 0x13 as an ADT reg index, which points at registers
that read back 0 or ignore writes.

## PS register format

Same as earlier Apple SoCs (`apple,pmgr-pwrstate`): target state in bits 3:0, actual state in
bits 7:4, bit 8 is W1C, bit 10 `DEV_DISABLE`, bit 31 reset.

On t6050 some domains are left by the bootloader with **bit 31 (reset) set**, and they never reach
the target state (`Failed to reach power state 0xf (now: 0x8710000f)`). Patch
`kernel/patches/pmgr_clear_reset.py` adds `apple,clear-reset`, which clears bit 31 together with
the power-on request; it also logs the initial value of every PS register at probe.

`kernel/patches/pmgr_t6050_slow.py` raises the transition timeout (100 µs → 100 ms) and logs the
value after a timeout.

## Domains used so far

| Domain | Address | Parent(s) |
|---|---|---|
| FAB6_SOC | `0x280900138` | always on |
| ANS | `0x280900140` | FAB6_SOC (always on) |
| FAB3_SOC | `0x2806001e0` | always on |
| FAB5_SOC | `0x2806001f0` | always on |
| ATC0/1/2_COMMON | `0x280600208` / `…210` / `…238` | FAB3 / FAB3 / FAB5 |
| ATC0/1/2_USB_AON | `0x288300148` / `…160` / `…178` | — (needs `apple,clear-reset`) |
| ATC0/1/2_PHYMXWRAP | `0x288300158` / `…170` / `…188` | COMMON + USB_AON |
| ATC0/1/2_USB | `0x288300150` / `…168` / `…180` | COMMON + USB_AON (+ PHYMXWRAP) |

