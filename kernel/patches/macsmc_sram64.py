#!/usr/bin/env python3
"""mfd/macsmc: read the SMC SRAM buffer with 64-bit loads only (t6050).

Results so far on t6050 (memcpy_fromio uses readq for 8-byte aligned blocks
and readb for the rest):
- key info (6 bytes, readb x6): works
- CHNC (8 bytes, one readq): works
- BMDN (255 bytes, readq x31 + readb x7): hangs
- 32-bit readl (macsmc_sram32.py): hangs already at the first key info read
So reads now use readq only: whole 8-byte words from the (8-byte aligned)
buffer, copying the bytes needed. Writes stay 32-bit (they work: NTAP).
The key/SRAM trace is visible again (dev_info, 20 ms pause).
Usage (from the kernel tree root, after macsmc_sram32.py):
python3 macsmc_sram64.py
"""
p = "drivers/mfd/macsmc.c"
s = open(p).read()

if "readq(src + i)" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""	for (size_t i = 0; i < len; i += 4) {
		u32 w = readl(src + i);

		memcpy(d + i, &w, min_t(size_t, 4, len - i));
	}""", """	for (size_t i = 0; i < len; i += 8) {
		u64 w = readq(src + i);

		memcpy(d + i, &w, min_t(size_t, 8, len - i));
	}""")

sub("""	dev_dbg(smc->dev, "trace: %s %p4ch w%zu r%zu\\n", what, &key, wsize, rsize);""",
    """	dev_info(smc->dev, "trace: %s %p4ch w%zu r%zu\\n", what, &key, wsize, rsize);
	msleep(20);""")

open(p, "w").write(s)
print("patched", p)
