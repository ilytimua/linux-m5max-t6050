# NVMe: ANS + SART v4

Result: internal SSD (APPLE SSD AP2048Z) works read/write; Fedora root lives on it. Logical
sector 4096 bytes.

## Blocks

| Block | Address | Notes |
|---|---|---|
| ANS ASC (ascwrap-v6) | `0x419600000` | RTKit protocol 12 |
| ANS mailbox | `0x419608000` | IRQ 1347–1350 |
| NVMe BAR | `0x41dcc0000`, size `0x60000` | IRQ 2338 |
| NVMe "secure" BAR copy | `0x45dcc0000`, size `0x10000` | ADT ans reg[9] (`nvme-secure-bar`) |
| SART | `0x41dc50000`, size `0xc000` | `sart-version 4` |
| SART power gate | `0x41dcc0000 + 0x13e8` | ADT `sart-power-reg-offset` |
| PS ANS | `0x280900140` | parent FAB6_SOC `0x280900138` |

## SART v4

v3 layout with 24 entries:

| Register | Offset |
|---|---|
| CONFIG[i] | `0x00 + 4*i` |
| PADDR[i] | `0x60 + 4*i` |
| SIZE[i] | `0xc0 + 4*i` |

Units are 4 KiB; maximum size field `0x3fffffff`. Patch `kernel/patches/sart_v4.py`.

**Power gate** (`sart-power-managed`): write 0 to `base+0x13e8` and poll until it reads 0 to
enable; write 1 to disable. Without it the machine hangs on the first SART access. Patch
`kernel/patches/sart_power.py`.

## Bring-up sequence that works

1. Power ANS, enable the SART power gate.
2. Boot ANS through RTKit; `boot_status` becomes `0xde71ce55`.
3. Queue setup registers are written to the **secure BAR** (`0x45dcc0000`), as 32-bit halves:
   AQA `0x24`, ASQ `0x28/0x2c`, ACQ `0x30/0x34`, I/O SQ base `0x1200/0x1204`,
   I/O CQ base `0x1208/0x120c`, IOQA `0x1210`. NVMMU registers stay in the normal BAR
   (`+0x28100 = 0x3f`, TCB bases `+0x28108/+0x28110`). Patch `nvme_apple_secure_bar.py`.
4. `LSQ_CTRL` (`0x24908`) already reads `1` after ANS boots, and **writing it hangs the machine**.
   All queue setup registers are therefore written only if their value differs
   (`nvme_apple_set_if_changed.py`).
5. **IOQA is 0-based**, like AQA: write `63 | 63 << 16` for 64-entry queues. Writing
   `64 | 64 << 16` (as on M1) makes the firmware assume 65 entries and it crashes when the I/O
   CQ wraps (~63 commands: `CQ (Host I/O) DB error, status_reg 0x4, head: 63`). Patch
   `nvme_apple_ioqa.py`.

Doorbells for the linear SQ: `0x2490c` / `0x24910` (as in mainline Linux). `CAP` = `0x20f00100fd`.

## Safety in this tree

During bring-up the driver was read-only (`nvme_apple_readonly.py`: allow-list of commands and
`NVME_QUIRK_FORCE_RO`). Now writes are allowed only inside one partition window
(`kernel/linux-window.conf`, `nvme_apple_write_window.py`). Firmware messages
"PANICLOG not yet written, ERR_ABORT" are harmless.
