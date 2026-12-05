#!/usr/bin/env python3
"""pmdomain/apple: optionally release the device reset when powering on (t6050).

On t6050 the ATCn_USB_AON power states are left with APPLE_PMGR_RESET
(bit 31) set when Linux starts (m1n1 shut USB down), and they never reach
the active state: "Failed to reach power state 0xf (now: 0x8710000f)".
apple_pmgr_ps_set() keeps bit 31 as it is. With "apple,clear-reset" the bit
is cleared together with the power-on request.
The initial register value of every t6050 power state is logged at probe.
Usage (from the kernel tree root): python3 pmgr_clear_reset.py
"""
p = "drivers/pmdomain/apple/pmgr-pwrstate.c"
s = open(p).read()

if "clear_reset" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""	bool externally_clocked;
};""", """	bool externally_clocked;
	/* t6050: drop APPLE_PMGR_RESET when powering on */
	bool clear_reset;
};""")

sub("""	reg &= ~(APPLE_PMGR_DEV_DISABLE | APPLE_PMGR_PS_RESET |
		 APPLE_PMGR_AUTO_ENABLE | APPLE_PMGR_FLAGS | APPLE_PMGR_PS_TARGET);
	reg |= FIELD_PREP(APPLE_PMGR_PS_TARGET, pstate);""", """	reg &= ~(APPLE_PMGR_DEV_DISABLE | APPLE_PMGR_PS_RESET |
		 APPLE_PMGR_AUTO_ENABLE | APPLE_PMGR_FLAGS | APPLE_PMGR_PS_TARGET);
	if (ps->clear_reset && pstate == APPLE_PMGR_PS_ACTIVE)
		reg &= ~APPLE_PMGR_RESET;
	reg |= FIELD_PREP(APPLE_PMGR_PS_TARGET, pstate);""")

sub("""	if (of_property_read_bool(node, "apple,force-reset"))
		ps->force_reset = true;
""", """	if (of_property_read_bool(node, "apple,force-reset"))
		ps->force_reset = true;

	if (of_property_read_bool(node, "apple,clear-reset"))
		ps->clear_reset = true;

	if (of_device_is_compatible(node, "apple,t6050-pmgr-pwrstate")) {
		u32 initial = 0;

		regmap_read(regmap, ps->offset, &initial);
		dev_info(dev, "PS %s: initial 0x%08x\\n", name, initial);
	}
""")

open(p, "w").write(s)
print("patched", p)
