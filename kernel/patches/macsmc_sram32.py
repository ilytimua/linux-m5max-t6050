#!/usr/bin/env python3
"""mfd/macsmc: access the SMC SRAM buffer with 32-bit accesses only (t6050).

Trace on t6050: an 8-byte key through SRAM works (CHNC), a 255-byte one
(BMDN) hangs the machine inside memcpy_fromio(). memcpy_fromio() uses 64-bit
loads for the aligned part and byte loads for the rest; the SMC SRAM on
t6050 apparently only takes 32-bit (and 64-bit) accesses. Copy through 32-bit
words: reads round up to a whole word, writes pad the last word with zeros
(the SMC only uses wsize bytes).
Usage (from the kernel tree root, after macsmc_cmd_trace.py):
python3 macsmc_sram32.py
"""
p = "drivers/mfd/macsmc.c"
s = open(p).read()

if "j714c_sram_read" in s:
    print("already patched")
    raise SystemExit

def sub(old, new, count=1):
    global s
    assert s.count(old) == count, (old, s.count(old))
    s = s.replace(old, new)

sub("""/* t6050 bring-up: trace this many SMC accesses (with a pause) */""",
"""/* SMC SRAM takes 32-bit accesses only (t6050): copy whole words */
static void j714c_sram_read(void *dst, const void __iomem *src, size_t len)
{
	u8 *d = dst;

	for (size_t i = 0; i < len; i += 4) {
		u32 w = readl(src + i);

		memcpy(d + i, &w, min_t(size_t, 4, len - i));
	}
}

static void j714c_sram_write(void __iomem *dst, const void *src, size_t len)
{
	const u8 *b = src;

	for (size_t i = 0; i < len; i += 4) {
		u32 w = 0;

		memcpy(&w, b + i, min_t(size_t, 4, len - i));
		writel(w, dst + i);
	}
}

/* t6050 bring-up: trace this many SMC accesses (with a pause) */""")

sub("memcpy_toio(smc->shmem.iomem, wbuf, wsize);", "j714c_sram_write(smc->shmem.iomem, wbuf, wsize);", count=2)
sub("memcpy_fromio(rbuf, smc->shmem.iomem, rsize);", "j714c_sram_read(rbuf, smc->shmem.iomem, rsize);")
sub("memcpy_fromio(key_info, smc->shmem.iomem, sizeof(key_info));",
    "j714c_sram_read(key_info, smc->shmem.iomem, sizeof(key_info));")
sub("memcpy_toio(smc->shmem.iomem, buf, size);", "j714c_sram_write(smc->shmem.iomem, buf, size);")

# trace was useful, keep it but shorter and without the pause
sub("""static int j714c_smc_trace = 120;""", """static int j714c_smc_trace = 40;""")
sub("""	dev_info(smc->dev, "trace: %s %p4ch w%zu r%zu\\n", what, &key, wsize, rsize);
	msleep(20);""", """	dev_dbg(smc->dev, "trace: %s %p4ch w%zu r%zu\\n", what, &key, wsize, rsize);""")

open(p, "w").write(s)
print("patched", p)
