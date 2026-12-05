#!/usr/bin/env python3
"""mfd/macsmc: trace SMC commands and shared-memory accesses (t6050).

The battery driver hangs the whole machine on t6050 although every SMC
command has a timeout. Suspect: data bigger than 4 bytes comes through the
shared SRAM buffer (memcpy_fromio/memcpy_toio on smc->shmem.iomem), and the
SRAM window (ADT iop-smc-nub region) may be wrong. Log the shmem buffer
address at setup, and trace the first SMC commands (key, sizes) and each
SRAM access, with a 20 ms pause so the line reaches the screen.
Usage (from the kernel tree root, after macsmc_event_trace.py):
python3 macsmc_cmd_trace.py
"""
p = "drivers/mfd/macsmc.c"
s = open(p).read()

if "j714c_smc_trace" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""static int apple_smc_rw_locked(struct apple_smc *smc, smc_key key,""",
"""/* t6050 bring-up: trace this many SMC accesses (with a pause) */
static int j714c_smc_trace = 120;

static void j714c_trace(struct apple_smc *smc, const char *what, smc_key key,
			size_t wsize, size_t rsize)
{
	if (j714c_smc_trace <= 0)
		return;
	j714c_smc_trace--;
	dev_info(smc->dev, "trace: %s %p4ch w%zu r%zu\\n", what, &key, wsize, rsize);
	msleep(20);
}

static int apple_smc_rw_locked(struct apple_smc *smc, smc_key key,""")

sub("""	if (rsize && wsize) {
		cmd = SMC_MSG_RW_KEY;
		memcpy_toio(smc->shmem.iomem, wbuf, wsize);""", """	j714c_trace(smc, "key", key, wsize, rsize);
	if (rsize && wsize) {
		cmd = SMC_MSG_RW_KEY;
		j714c_trace(smc, "sram write", key, wsize, rsize);
		memcpy_toio(smc->shmem.iomem, wbuf, wsize);""")

sub("""	} else if (wsize && !rsize) {
		cmd = SMC_MSG_WRITE_KEY;
		memcpy_toio(smc->shmem.iomem, wbuf, wsize);""", """	} else if (wsize && !rsize) {
		cmd = SMC_MSG_WRITE_KEY;
		j714c_trace(smc, "sram write", key, wsize, rsize);
		memcpy_toio(smc->shmem.iomem, wbuf, wsize);""")

sub("""		if (rsize <= 4)
			memcpy(rbuf, &rdata, rsize);
		else
			memcpy_fromio(rbuf, smc->shmem.iomem, rsize);""", """		if (rsize <= 4) {
			memcpy(rbuf, &rdata, rsize);
		} else {
			j714c_trace(smc, "sram read", key, 0, rsize);
			memcpy_fromio(rbuf, smc->shmem.iomem, rsize);
		}""")

sub("""	bfr->iomem = smc->sram_base + (bfr->iova - smc->sram->start);
	bfr->is_mapped = true;
""", """	bfr->iomem = smc->sram_base + (bfr->iova - smc->sram->start);
	bfr->is_mapped = true;
	dev_info(smc->dev, "shmem: iova 0x%llx size 0x%zx (SRAM %pR)\\n",
		 (unsigned long long)bfr->iova, bfr->size, smc->sram);
""")

if "#include <linux/delay.h>" not in s:
    sub("#include <linux/device.h>\n", "#include <linux/delay.h>\n#include <linux/device.h>\n")

open(p, "w").write(s)
print("patched", p)
