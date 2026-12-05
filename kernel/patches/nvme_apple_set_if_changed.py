#!/usr/bin/env python3
"""nvme-apple: write queue setup registers only when they change (t6050).

Probe result (2026-10-23): LSQ_CTRL (0x24908) already reads 0x1 after the
ANS boots, and writing it again hangs the machine. So every queue setup
register is now read first, traced with old and new value, and written
only if it differs. 64-bit registers are two 32-bit halves (low, high).
Replaces the timed wait of nvme_apple_lsq_probe.py.
Usage (from the kernel tree root, after nvme_apple_lsq_probe.py):
python3 nvme_apple_set_if_changed.py
"""
p = "drivers/nvme/host/apple.c"
s = open(p).read()

if "j714c_set32" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""static void apple_nvme_reset_work(struct work_struct *work)
{""", """/*
 * t6050: some ANS registers are already set after boot and hang the bus when
 * written again (LSQ_CTRL). Read first, write only if the value changes.
 */
static void j714c_set32(struct apple_nvme *anv, void __iomem *base, u32 off,
			u32 val, const char *name)
{
	u32 old;

	J714C_TRACE(anv, "%s: read %s+0x%x", name,
		    base == anv->mmio_nvme ? "bar" : "secure", off);
	old = readl(base + off);
	J714C_TRACE(anv, "%s: 0x%x -> 0x%x", name, old, val);
	if (old != val) {
		writel(val, base + off);
		J714C_TRACE(anv, "%s: written", name);
	}
}

static void j714c_set64(struct apple_nvme *anv, void __iomem *base, u32 off,
			u64 val, const char *name)
{
	j714c_set32(anv, base, off, lower_32_bits(val), name);
	j714c_set32(anv, base, off + 4, upper_32_bits(val), name);
}

static void apple_nvme_reset_work(struct work_struct *work)
{""")

start = s.index("	for (int i = 0; i < 10; i++)\n")
end_marker = """		J714C_TRACE(anv, "nvmmu tcb bases set");
	}
"""
end = s.index(end_marker) + len(end_marker)
s = s[:start] + """	if (anv->hw->has_lsq_nvmmu) {
		/*
		 * Enable NVMMU and linear submission queues which is required
		 * since T6000.
		 */
		j714c_set32(anv, anv->mmio_nvme, APPLE_ANS_LINEAR_SQ_CTRL,
			    APPLE_ANS_LINEAR_SQ_EN, "lsq_ctrl");

		/* Allow as many pending command as possible for both queues */
		j714c_set32(anv, anv->mmio_secure, APPLE_ANS_MAX_PEND_CMDS_CTRL,
			    anv->hw->max_queue_depth |
			    (anv->hw->max_queue_depth << 16), "ioqa");

		/* Setup the NVMMU for the maximum admin and IO queue depth */
		j714c_set32(anv, anv->mmio_nvme, APPLE_NVMMU_NUM_TCBS,
			    anv->hw->max_queue_depth - 1, "num_tcbs");
	}

	/* Setup the admin queue */
	aqa = APPLE_NVME_AQ_DEPTH - 1;
	aqa |= aqa << 16;
	j714c_set32(anv, anv->mmio_secure, NVME_REG_AQA, aqa, "aqa");
	j714c_set64(anv, anv->mmio_secure, NVME_REG_ASQ,
		    anv->adminq.sq_dma_addr, "asq");
	j714c_set64(anv, anv->mmio_secure, NVME_REG_ACQ,
		    anv->adminq.cq_dma_addr, "acq");

	if (anv->mmio_secure != anv->mmio_nvme) {
		j714c_set64(anv, anv->mmio_secure, APPLE_ANS_SEC_IOSQ_BASE,
			    anv->ioq.sq_dma_addr, "iosq");
		j714c_set64(anv, anv->mmio_secure, APPLE_ANS_SEC_IOCQ_BASE,
			    anv->ioq.cq_dma_addr, "iocq");
	}

	if (anv->hw->has_lsq_nvmmu) {
		/* Setup NVMMU for both queues */
		j714c_set64(anv, anv->mmio_nvme, APPLE_NVMMU_ASQ_TCB_BASE,
			    anv->adminq.tcb_dma_addr, "asq_tcb");
		j714c_set64(anv, anv->mmio_nvme, APPLE_NVMMU_IOSQ_TCB_BASE,
			    anv->ioq.tcb_dma_addr, "iosq_tcb");
	}
""" + s[end:]

open(p, "w").write(s)
print("patched", p)
