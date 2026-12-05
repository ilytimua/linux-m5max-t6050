#!/usr/bin/env python3
"""dwc3-apple + phy/apple/atc: trace USB bring-up steps (t6050 debugging).

With USB stage 2 the system boots, but plugging in a device hangs the
machine. Log each step from the Type-C mux request to xHCI start, with a
100 ms pause so the last line reaches the screen.
Usage (from the kernel tree root, after atcphy_t6050_usb2.py):
python3 usb_trace.py
"""
import pathlib

TRACE = """
/* t6050 bring-up: log a step and give the console time to show it */
#define J714C_UTRACE(dev, fmt, ...)					\\
	do {								\\
		dev_info((dev), "utrace: " fmt "\\n", ##__VA_ARGS__);	\\
		msleep(100);						\\
	} while (0)
"""

def patch(path, marker_after, subs):
    p = pathlib.Path(path)
    s = p.read_text()
    if "J714C_UTRACE" in s:
        print(f"{path}: already patched")
        return
    assert s.count(marker_after) == 1, marker_after
    s = s.replace(marker_after, marker_after + TRACE, 1)
    for old, new in subs:
        assert s.count(old) == 1, (path, old)
        s = s.replace(old, new)
    if "#include <linux/delay.h>" not in s:
        s = s.replace("#include <linux/", "#include <linux/delay.h>\n#include <linux/", 1)
    p.write_text(s)
    print(f"{path}: patched")

patch("drivers/usb/dwc3/dwc3-apple.c", "#define APPLE_DWC3_CIO_PM_ENTRY_TIMER_VALUE 0x10\n", [
    ("	ret = reset_control_deassert(appledwc->reset);\n	if (ret) {\n		dev_err(appledwc->dev, \"Failed to deassert reset, err=%d\\n\", ret);",
     "	J714C_UTRACE(appledwc->dev, \"init state %d: usb2 phy mode set, deassert reset\", state);\n"
     "	ret = reset_control_deassert(appledwc->reset);\n	if (ret) {\n		dev_err(appledwc->dev, \"Failed to deassert reset, err=%d\\n\", ret);"),
    ("	ret = dwc3_apple_core_init(appledwc);\n	if (ret)\n		goto reset_assert;",
     "	J714C_UTRACE(appledwc->dev, \"reset deasserted, dwc3 core init\");\n"
     "	ret = dwc3_apple_core_init(appledwc);\n"
     "	J714C_UTRACE(appledwc->dev, \"dwc3 core init: %d\", ret);\n	if (ret)\n		goto reset_assert;"),
    ("		ret = dwc3_host_init(&appledwc->dwc);",
     "		J714C_UTRACE(appledwc->dev, \"usb3 phy host mode set, xhci init\");\n"
     "		ret = dwc3_host_init(&appledwc->dwc);\n"
     "		J714C_UTRACE(appledwc->dev, \"xhci init: %d\", ret);"),
])

patch("drivers/phy/apple/atc.c", "#define USB2PHY_MISCTUNE_REFCLK_GATE_OFF BIT(30)\n", [
    ("static void atcphy_usb2_power_on(struct apple_atcphy *atcphy)\n{",
     "static void atcphy_usb2_power_on(struct apple_atcphy *atcphy)\n{\n"
     "	J714C_UTRACE(atcphy->dev, \"usb2 phy power on: ctl 0x%x sig 0x%x\",\n"
     "		     readl(atcphy->regs.usb2phy + USB2PHY_CTL),\n"
     "		     readl(atcphy->regs.usb2phy + USB2PHY_SIG));"),
    ("	/* Take the PHY out of its low power state */",
     "	J714C_UTRACE(atcphy->dev, \"sig forced, clear siddq\");\n	/* Take the PHY out of its low power state */"),
    ("	if (atcphy->hw->gen == ATCPHY_GENERATION_T8122) {\n		core_set32(atcphy, ATCPHY_EVT_USB2_CTL,",
     "	J714C_UTRACE(atcphy->dev, \"resets released, evt usb2 ctl (core)\");\n	if (atcphy->hw->gen == ATCPHY_GENERATION_T8122) {\n		core_set32(atcphy, ATCPHY_EVT_USB2_CTL,"),
    ("	set32(atcphy->regs.usb2phy + USB2PHY_CTL, USB2PHY_CTL_APB_RESET_N);\n	udelay(10);\n	clear32(atcphy->regs.usb2phy + USB2PHY_MISCTUNE, USB2PHY_MISCTUNE_APBCLK_GATE_OFF);",
     "	J714C_UTRACE(atcphy->dev, \"apb reset, clock gates\");\n	set32(atcphy->regs.usb2phy + USB2PHY_CTL, USB2PHY_CTL_APB_RESET_N);\n	udelay(10);\n	clear32(atcphy->regs.usb2phy + USB2PHY_MISCTUNE, USB2PHY_MISCTUNE_APBCLK_GATE_OFF);"),
    ("	/* Enable the PHY */\n	writel(USB2PHY_USBCTL_RUN, atcphy->regs.usb2phy + USB2PHY_USBCTL);",
     "	/* Enable the PHY */\n	writel(USB2PHY_USBCTL_RUN, atcphy->regs.usb2phy + USB2PHY_USBCTL);\n"
     "	J714C_UTRACE(atcphy->dev, \"usb2 phy running\");"),
    ("	if (atcphy->hw->usb2_only && target_mode != APPLE_ATCPHY_MODE_OFF)",
     "	J714C_UTRACE(atcphy->dev, \"mux set: mode %lu -> current %d\", state->mode, atcphy->mode);\n"
     "	if (atcphy->hw->usb2_only && target_mode != APPLE_ATCPHY_MODE_OFF)"),
])
