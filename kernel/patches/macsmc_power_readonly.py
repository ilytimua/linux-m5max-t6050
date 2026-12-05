#!/usr/bin/env python3
"""power/supply/macsmc-power: no SMC key writes at probe on t6050.

With SMC enabled on t6050 the machine hung right after macsmc-reboot probed;
the next driver is macsmc-power, whose probe writes the charging control keys
(CHTE/CH0C, CH0I, CH0K, CH0B) to "reset optimised charging". Their meaning on
M5 is unknown, so on "apple,t6050-smc" these writes are skipped (the battery
is only read), and the probe logs its start and end.
Usage (from the kernel tree root): python3 macsmc_power_readonly.py
"""
p = "drivers/power/supply/macsmc-power.c"
s = open(p).read()

if "t6050_ro" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""	if (!smc)
		return -ENODEV;

	power = devm_kzalloc(dev, sizeof(*power), GFP_KERNEL);""", """	bool t6050_ro;

	if (!smc)
		return -ENODEV;

	/* t6050: leave the charging control keys alone (meaning unknown) */
	t6050_ro = of_device_is_compatible(dev->parent->of_node, "apple,t6050-smc");
	dev_info(dev, "probe start%s\\n", t6050_ro ? " (read-only)" : "");

	power = devm_kzalloc(dev, sizeof(*power), GFP_KERNEL);""")

sub("""		/* Reset "Optimised Battery Charging" flags to default state */
		if (power->has_chte)
			apple_smc_write_u32(smc, SMC_KEY(CHTE), 0);
		else if (power->has_ch0c)
			apple_smc_write_u8(smc, SMC_KEY(CH0C), 0);

		if (power->has_ch0i)
			apple_smc_write_u8(smc, SMC_KEY(CH0I), 0);

		apple_smc_write_u8(smc, SMC_KEY(CH0K), 0);
		apple_smc_write_u8(smc, SMC_KEY(CH0B), 0);

		/* Configure charge behaviour if supported */
		if (power->has_ch0i || power->has_ch0c || power->has_chte) {""", """		/* Reset "Optimised Battery Charging" flags to default state */
		if (!t6050_ro) {
			if (power->has_chte)
				apple_smc_write_u32(smc, SMC_KEY(CHTE), 0);
			else if (power->has_ch0c)
				apple_smc_write_u8(smc, SMC_KEY(CH0C), 0);

			if (power->has_ch0i)
				apple_smc_write_u8(smc, SMC_KEY(CH0I), 0);

			apple_smc_write_u8(smc, SMC_KEY(CH0K), 0);
			apple_smc_write_u8(smc, SMC_KEY(CH0B), 0);
		}

		/* Configure charge behaviour if supported */
		if (!t6050_ro &&
		    (power->has_ch0i || power->has_ch0c || power->has_chte)) {""")

sub("""	if (log_power)
		schedule_delayed_work(&power->dbg_log_work, 0);

	return 0;
}""", """	if (log_power)
		schedule_delayed_work(&power->dbg_log_work, 0);

	dev_info(dev, "probe done: battery %s, AC %s\\n",
		 power->batt ? "yes" : "no", power->ac ? "yes" : "no");
	return 0;
}""")

if "#include <linux/of.h>" not in s:
    sub("#include <linux/module.h>\n", "#include <linux/module.h>\n#include <linux/of.h>\n")

open(p, "w").write(s)
print("patched", p)
