#!/usr/bin/env python3
"""dwc3-apple + phy/apple/atc: USB bring-up trace via dyndbg, no pauses.

USB 2.0 works on t6050 (plug-in -> PHY -> dwc3 -> xHCI -> usb-storage).
Keep the trace points as dev_dbg (enable with dwc3_apple.dyndbg=+p or
phy_apple_atc.dyndbg=+p), without the 100 ms pause.
Usage (from the kernel tree root, after usb_trace.py): python3 usb_quiet.py
"""
import pathlib

OLD = """#define J714C_UTRACE(dev, fmt, ...)					\\
	do {								\\
		dev_info((dev), "utrace: " fmt "\\n", ##__VA_ARGS__);	\\
		msleep(100);						\\
	} while (0)"""
NEW = """#define J714C_UTRACE(dev, fmt, ...) \\
	dev_dbg((dev), "utrace: " fmt "\\n", ##__VA_ARGS__)"""

for path in ("drivers/usb/dwc3/dwc3-apple.c", "drivers/phy/apple/atc.c"):
    p = pathlib.Path(path)
    s = p.read_text()
    if NEW in s:
        print(f"{path}: already patched")
        continue
    assert s.count(OLD) == 1, path
    p.write_text(s.replace(OLD, NEW))
    print(f"{path}: patched")
