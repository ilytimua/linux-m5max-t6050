# SMC

Result: battery and charger status, power button, lid, reboot and poweroff work with the Asahi
`macsmc` drivers plus small patches.

## Blocks

| Block | Address | Notes |
|---|---|---|
| SMC ASC (ascwrap-v6) | `0x28c600000` | RTKit already running (started by iBoot) |
| SMC mailbox | `0x28c608000` | IRQ 899–902 |
| SMC SRAM (shared buffer) | `0x28de00000`, size `0x140000` | ADT `iop-smc-nub` region-base |

(On M3 Max the SRAM is at `0x2a5e00000`.)

## ASC v6 registers (for reference)

`+0x44` CPU control (bit 4 = run), `+0x8000` idle, `+0x8110` / `+0x8114` mailbox. **Do not read
from `+0x40` as a block**: it hangs the bus. Read single words only.

## Quirks

1. **Do not request more bytes than a key has.** Reading string keys (BMDN, BMSN, BMDT) with
   size 255, as the battery driver did, hangs the whole machine inside the SRAM copy. Read them
   with the size from key info: BMDN 32, BMSN 21, BMDT 7. Patch `macsmc_power_strings.py`.
2. SRAM exchange is done with 32-bit words (`macsmc_sram32.py`). This turned out not to be the
   cause of (1) but is kept as a safe default.
3. `macsmc-power` writes charging keys at probe (CHTE/CH0C, CH0I, CH0K, CH0B). On t6050 this is
   disabled (`macsmc_power_readonly.py`) until it is understood.
4. ~3866 keys; `NTAP` = 0.

## Reboot, poweroff, button

- Reboot through SMC (`macsmc-reboot`) works.
- Poweroff needs the PMU nvmem cells, otherwise the Mac turns back on immediately. PMU:
  SPMI bus `0x28a014000` (Gen4, IRQ 726), `pmu,abbey` at SPMI address `0xe`; cells as on M3 Max:
  `rtc-offset` `0x2100` (6 bytes), `boot-stage` `0xf801`, `boot-error-count` `0xf802` (bits 0–3),
  `panic-count` `0xf802` (bits 4–7), `shutdown-flag` `0xf80f` bit 3.
- Power button: SMC notification `0x7201060x` = `SMC_EV_BTN`, button `0x06`, pressed/released;
  `macsmc-input` reports `KEY_POWER`. User space needs logind (D-Bus) to act on it.
