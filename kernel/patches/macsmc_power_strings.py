#!/usr/bin/env python3
"""power/supply/macsmc-power: read identity strings with the key's real size.

The driver reads BMDN/BMSN/BMDT with 255 bytes. On t6050 the machine hangs
while reading those 255 bytes from the SMC SRAM buffer (with byte, 32-bit
and 64-bit loads alike), while keys read with their real size work. Ask the
SMC for the key size first and read only that much.
Usage (from the kernel tree root): python3 macsmc_power_strings.py
"""
p = "drivers/power/supply/macsmc-power.c"
s = open(p).read()

if "macsmc_read_string" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""static int macsmc_power_probe(struct platform_device *pdev)
{""", """/* Read a string key with its real size (255-byte reads hang on t6050) */
static void macsmc_read_string(struct apple_smc *smc, smc_key key, char *buf, size_t len)
{
	struct apple_smc_key_info info;
	size_t size;

	if (apple_smc_get_key_info(smc, key, &info) < 0 || !info.size)
		return;
	size = min_t(size_t, info.size, len - 1);
	apple_smc_read(smc, key, buf, size);
}

static int macsmc_power_probe(struct platform_device *pdev)
{""")

sub("""		apple_smc_read(smc, SMC_KEY(BMDN), power->model_name,
			       sizeof(power->model_name) - 1);
		apple_smc_read(smc, SMC_KEY(BMSN), power->serial_number,
			       sizeof(power->serial_number) - 1);
		apple_smc_read(smc, SMC_KEY(BMDT), power->mfg_date,
			       sizeof(power->mfg_date) - 1);""", """		macsmc_read_string(smc, SMC_KEY(BMDN), power->model_name,
				   sizeof(power->model_name));
		macsmc_read_string(smc, SMC_KEY(BMSN), power->serial_number,
				   sizeof(power->serial_number));
		macsmc_read_string(smc, SMC_KEY(BMDT), power->mfg_date,
				   sizeof(power->mfg_date));""")

open(p, "w").write(s)
print("patched", p)
