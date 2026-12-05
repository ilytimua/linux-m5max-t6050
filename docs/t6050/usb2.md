# USB 2.0 data path (DWC3 + ATC PHY, USB2-only)

Result: high-speed USB works on all three USB-C data ports (tested: USB stick, USB keyboard,
USB tethering from a phone). SuperSpeed is not enabled yet.

## Per-port blocks

Layout matches M3 Max (`t6031-dieX.dtsi`) with different ATC bases.

| | ATC0 | ATC1 | ATC2 |
|---|---|---|---|
| ATC base | `0x2a0000000` | `0x2a8000000` | `0x380000000` |
| dwc3 core (+0x2280000, 0xcd00) | `0x2a2280000` | `0x2aa280000` | `0x382280000` |
| dwc3 apple (+0x228cd00) | `0x2a228cd00` | `0x2aa28cd00` | `0x38228cd00` |
| DART 0 / 1 (+0x2f00000 / +0x2f80000) | `0x2a2f00000` / `0x2a2f80000` | `0x2aaf00000` / … | `0x382f00000` / … |
| ATC PHY core (+0x3000000) | `0x2a3000000` | `0x2ab000000` | `0x383000000` |
| USB2 PHY (+0x2a90000) / pipehandler (+0x2a84000) | per ATC | | |
| IRQ dwc3 / DART | 1419 / 1423 | 1451 / 1455 | 1483 / 1487 |

DARTs are `apple,t8110-dart`.

## Power

See [pmgr.md](pmgr.md): ATCn_USB needs ATCn_COMMON (group 0), ATCn_USB_AON and ATCn_PHYMXWRAP
(group 2, AON block `0x288300000`), with `apple,clear-reset`.

## PHY

- The t6050 ATC PHY (`atc-phy,t6050|t6040`) is driven by its own coprocessor (`acio-phy-cpuN`,
  RTKit) and has different calibrations from M1–M3.
- **Any write to the PHY core block (`core + 0x0`, `ATCPHY_EVT_USB2_CTL`) hangs the bus** from
  Linux, even with all power domains on.
- The USB2 PHY block itself is the same as on M1–M3 (host tunable: `+0x08`, mask `0x7003`).
- USB2-only mode (`kernel/patches/atcphy_t6050_usb2.py`): skip the PHY core writes, keep SS lanes
  off, stub PIPE, and set `maximum-speed = "high-speed"` on dwc3.

Working order (traced with `usb_trace.py`): mux → USB2 PHY power on → reset → dwc3 core → xHCI.

## Next: USB 3

Needs the SS lanes, i.e. the PHY core block, which is not accessible from Linux in this state.
Likely involves the `acio-phy-cpuN` coprocessor (RTKit) — not investigated yet.
