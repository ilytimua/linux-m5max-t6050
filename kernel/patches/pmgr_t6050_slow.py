#!/usr/bin/env python3
"""pmdomain/apple: longer power-state timeout and real register value (t6050).

The t6050 USB power states (ATCn_USB, ATCn_USB_AON) start off (target 0,
actual 0, reset and on ATC1/2 also DEV_DISABLE set) and do not reach the
active state within APPLE_PMGR_PS_SET_TIMEOUT (100 us). For t6050 power
states wait up to 100 ms, and print the value read back (not the value
written) when the state is not reached.
Usage (from the kernel tree root, after pmgr_clear_reset.py):
python3 pmgr_t6050_slow.py
"""
p = "drivers/pmdomain/apple/pmgr-pwrstate.c"
s = open(p).read()

if "slow_timeout" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""	bool clear_reset;
};""", """	bool clear_reset;
	/* t6050: wait longer for the power state, report the read-back value */
	bool slow_timeout;
};""")

sub("""	} else {
		ret = regmap_read_poll_timeout_atomic(
			ps->regmap, ps->offset, cur,
			FIELD_GET(APPLE_PMGR_PS_ACTUAL, cur) == pstate, 1,
			APPLE_PMGR_PS_SET_TIMEOUT);
	}

	if (ret < 0)
		dev_err(ps->dev, "PS %s: Failed to reach power state 0x%x (now: 0x%x)\\n",
			genpd->name, pstate, reg);""", """	} else {
		ret = regmap_read_poll_timeout_atomic(
			ps->regmap, ps->offset, cur,
			FIELD_GET(APPLE_PMGR_PS_ACTUAL, cur) == pstate, 1,
			ps->slow_timeout ? 100000 : APPLE_PMGR_PS_SET_TIMEOUT);
	}

	if (ret < 0)
		dev_err(ps->dev, "PS %s: Failed to reach power state 0x%x (now: 0x%x)\\n",
			genpd->name, pstate, ps->slow_timeout ? cur : reg);
	else if (ps->slow_timeout)
		dev_info(ps->dev, "PS %s: power state 0x%x reached (0x%x)\\n",
			 genpd->name, pstate, cur);""")

sub("""	if (of_device_is_compatible(node, "apple,t6050-pmgr-pwrstate")) {
		u32 initial = 0;
""", """	if (of_device_is_compatible(node, "apple,t6050-pmgr-pwrstate")) {
		u32 initial = 0;

		ps->slow_timeout = true;""")

open(p, "w").write(s)
print("patched", p)
