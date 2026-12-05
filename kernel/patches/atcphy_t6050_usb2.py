#!/usr/bin/env python3
"""phy/apple/atc: USB2-only mode for t6050 ("apple,t6050-atcphy").

The t6050 (M5 Max) Type-C PHY has its own coprocessor (ADT acio-phy-cpuN) and
tunables with other names than M3, so the USB3/USB4/DP part is not brought up
yet. The USB2 PHY is separate and has the same layout as on M1..M3 (ADT
tunable_USB2PHY_HOST writes USB2PHY_SIG 0x08 mask 0x7003, as this driver
does). In USB2-only mode the driver
- maps only "core", "usb2phy" and "pipehandler",
- loads no tunables and never powers the SS lanes or the core PHY,
- turns every Type-C mux request other than "safe" into USB2,
- keeps dwc3's PIPE interface on the dummy PHY (as for USB2 cables).
Usage (from the kernel tree root): python3 atcphy_t6050_usb2.py
"""
p = "drivers/phy/apple/atc.c"
s = open(p).read()

if "usb2_only" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""struct atcphy_hw {
	enum atcphy_generation gen;
	int aciophy_lane_mode;
	int aciophy_crossbar;
};""", """struct atcphy_hw {
	enum atcphy_generation gen;
	int aciophy_lane_mode;
	int aciophy_crossbar;
	/* t6050: only the USB2 PHY is used, SS lanes stay off */
	bool usb2_only;
};""")

sub("""static int atcphy_power_off(struct apple_atcphy *atcphy)
{
	u32 reg;
	int ret;
""", """static int atcphy_power_off(struct apple_atcphy *atcphy)
{
	u32 reg;
	int ret;

	if (atcphy->hw->usb2_only) {
		atcphy_usb2_power_off(atcphy);
		return 0;
	}
""")

sub("""	if (mode == APPLE_ATCPHY_MODE_OFF) {
		ret = atcphy_power_off(atcphy);
		atcphy->mode = mode;
		return ret;
	}
""", """	if (mode == APPLE_ATCPHY_MODE_OFF) {
		ret = atcphy_power_off(atcphy);
		atcphy->mode = mode;
		return ret;
	}

	if (atcphy->hw->usb2_only) {
		atcphy_usb2_power_on(atcphy);
		atcphy->mode = mode;
		return 0;
	}
""")

sub("""	if (atcphy->mode == target_mode)
		return 0;

	/*
	 * If the pipehandler is still/already up here""", """	if (atcphy->hw->usb2_only && target_mode != APPLE_ATCPHY_MODE_OFF)
		target_mode = APPLE_ATCPHY_MODE_USB2;

	if (atcphy->mode == target_mode)
		return 0;

	/*
	 * If the pipehandler is still/already up here""")

sub("""	for (int i = 0; i < ARRAY_SIZE(resources); i++) {
		res = platform_get_resource_byname(pdev, IORESOURCE_MEM, resources[i].name);""",
    """	for (int i = 0; i < ARRAY_SIZE(resources); i++) {
		if (atcphy->hw->usb2_only && resources[i].addr != &atcphy->regs.core &&
		    resources[i].addr != &atcphy->regs.usb2phy &&
		    resources[i].addr != &atcphy->regs.pipehandler)
			continue;
		res = platform_get_resource_byname(pdev, IORESOURCE_MEM, resources[i].name);""")

sub("""	if (atcphy->hw->gen == ATCPHY_GENERATION_T8122) {
		tunable_count = ARRAY_SIZE(tunables) - 2;""", """	if (atcphy->hw->usb2_only)
		return 0;

	if (atcphy->hw->gen == ATCPHY_GENERATION_T8122) {
		tunable_count = ARRAY_SIZE(tunables) - 2;""")

# t6050: the PHY core (ADT atc-phy reg[2], +0x0 EVT_USB2_CTL) hangs the bus on
# access, also with ATCn_PHYMXWRAP powered: skip the t8122 event setup there.
sub("""	if (atcphy->hw->gen == ATCPHY_GENERATION_T8122) {
		core_set32(atcphy, ATCPHY_EVT_USB2_CTL, ATCPHY_EVT_USB2_CTL_LOAD_CNT |""",
    """	if (atcphy->hw->gen == ATCPHY_GENERATION_T8122 && !atcphy->hw->usb2_only) {
		core_set32(atcphy, ATCPHY_EVT_USB2_CTL, ATCPHY_EVT_USB2_CTL_LOAD_CNT |""")

sub("""static const struct of_device_id atcphy_match[] = {""", """static const struct atcphy_hw atcphy_hw_t6050 = {
	.gen = ATCPHY_GENERATION_T8122,
	.aciophy_lane_mode = ACIOPHY_LANE_MODE_T8122,
	.aciophy_crossbar = ACIOPHY_CROSSBAR_T8122,
	.usb2_only = true,
};

static const struct of_device_id atcphy_match[] = {
	{ .compatible = "apple,t6050-atcphy", .data = &atcphy_hw_t6050 },""")

open(p, "w").write(s)
print("patched", p)
