#!/usr/bin/env python3
"""nvme-apple: queue registers through the secure BAR (t6050, "nvme-secure-bar").

On t6050 the ADT ans node has "nvme-secure-bar" (and no
"nvme-secure-reg-layout"). The SPTM (sptm.t6050, nvme.c) then maps ADT
ans reg[9] (0x45dcc0000) and writes the queue setup registers there,
always as two 32-bit halves (low, then high):
  AQA 0x24, ASQ 0x28/0x2c, ACQ 0x30/0x34,
  I/O SQ base 0x1200/0x1204, I/O CQ base 0x1208/0x120c, IOQA 0x1210.
NVMMU stays in the normal BAR (+0x28000: NUM_TCBS 0x28100, ASQ/IOSQ TCB
base 0x28108/0x28110, also as 32-bit halves); CC/CSTS and the doorbells
are not touched by the SPTM, so they stay in the normal BAR as well.

DT: optional reg "secure". Without it the driver behaves as before, except
that 64-bit registers are now always written as two 32-bit halves.
Each step is traced (J714C_TRACE from nvme_apple_trace.py).
Usage (from the kernel tree root, after nvme_apple_trace.py):
python3 nvme_apple_secure_bar.py
"""
p = "drivers/nvme/host/apple.c"
s = open(p).read()

if "mmio_secure" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""#define APPLE_ANS_MAX_PEND_CMDS_CTRL 0x1210
""", """#define APPLE_ANS_MAX_PEND_CMDS_CTRL 0x1210

/* secure BAR only (t6050): I/O queue base addresses */
#define APPLE_ANS_SEC_IOSQ_BASE 0x1200
#define APPLE_ANS_SEC_IOCQ_BASE 0x1208
""")

sub("""	void __iomem *mmio_coproc;
	void __iomem *mmio_nvme;
""", """	void __iomem *mmio_coproc;
	void __iomem *mmio_nvme;
	/* queue setup registers (t6050 secure BAR), else mmio_nvme */
	void __iomem *mmio_secure;
""")

sub("""		/* Allow as many pending command as possible for both queues */
		writel(anv->hw->max_queue_depth
			| (anv->hw->max_queue_depth << 16), anv->mmio_nvme
			+ APPLE_ANS_MAX_PEND_CMDS_CTRL);

		/* Setup the NVMMU for the maximum admin and IO queue depth */
		writel(anv->hw->max_queue_depth - 1,
			anv->mmio_nvme + APPLE_NVMMU_NUM_TCBS);
	}

	/* Setup the admin queue */
	aqa = APPLE_NVME_AQ_DEPTH - 1;
	aqa |= aqa << 16;
	writel(aqa, anv->mmio_nvme + NVME_REG_AQA);
	writeq(anv->adminq.sq_dma_addr, anv->mmio_nvme + NVME_REG_ASQ);
	writeq(anv->adminq.cq_dma_addr, anv->mmio_nvme + NVME_REG_ACQ);

	if (anv->hw->has_lsq_nvmmu) {
		/* Setup NVMMU for both queues */
		writeq(anv->adminq.tcb_dma_addr,
			anv->mmio_nvme + APPLE_NVMMU_ASQ_TCB_BASE);
		writeq(anv->ioq.tcb_dma_addr,
			anv->mmio_nvme + APPLE_NVMMU_IOSQ_TCB_BASE);
	}

	anv->ctrl.sqsize =
		anv->hw->max_queue_depth - 1; /* 0's based queue depth */
	anv->ctrl.cap = readq(anv->mmio_nvme + NVME_REG_CAP);
""", """		J714C_TRACE(anv, "linear sq enabled");

		/* Allow as many pending command as possible for both queues */
		writel(anv->hw->max_queue_depth
			| (anv->hw->max_queue_depth << 16), anv->mmio_secure
			+ APPLE_ANS_MAX_PEND_CMDS_CTRL);
		J714C_TRACE(anv, "ioqa set");

		/* Setup the NVMMU for the maximum admin and IO queue depth */
		writel(anv->hw->max_queue_depth - 1,
			anv->mmio_nvme + APPLE_NVMMU_NUM_TCBS);
		J714C_TRACE(anv, "nvmmu tcbs set");
	}

	/*
	 * Setup the admin queue. The SPTM writes all 64-bit queue registers
	 * as two 32-bit halves, do the same.
	 */
	aqa = APPLE_NVME_AQ_DEPTH - 1;
	aqa |= aqa << 16;
	writel(aqa, anv->mmio_secure + NVME_REG_AQA);
	lo_hi_writeq(anv->adminq.sq_dma_addr, anv->mmio_secure + NVME_REG_ASQ);
	lo_hi_writeq(anv->adminq.cq_dma_addr, anv->mmio_secure + NVME_REG_ACQ);
	J714C_TRACE(anv, "admin queue set");

	if (anv->mmio_secure != anv->mmio_nvme) {
		lo_hi_writeq(anv->ioq.sq_dma_addr,
			     anv->mmio_secure + APPLE_ANS_SEC_IOSQ_BASE);
		lo_hi_writeq(anv->ioq.cq_dma_addr,
			     anv->mmio_secure + APPLE_ANS_SEC_IOCQ_BASE);
		J714C_TRACE(anv, "io queue bases set");
	}

	if (anv->hw->has_lsq_nvmmu) {
		/* Setup NVMMU for both queues */
		lo_hi_writeq(anv->adminq.tcb_dma_addr,
			     anv->mmio_nvme + APPLE_NVMMU_ASQ_TCB_BASE);
		lo_hi_writeq(anv->ioq.tcb_dma_addr,
			     anv->mmio_nvme + APPLE_NVMMU_IOSQ_TCB_BASE);
		J714C_TRACE(anv, "nvmmu tcb bases set");
	}

	anv->ctrl.sqsize =
		anv->hw->max_queue_depth - 1; /* 0's based queue depth */
	anv->ctrl.cap = lo_hi_readq(anv->mmio_nvme + NVME_REG_CAP);
""")

sub("""	if (anv->hw->has_lsq_nvmmu) {
		/*
		 * Enable NVMMU and linear submission queues which is required
		 * since T6000.
		 */""", """	J714C_TRACE(anv, "secure bar: %s",
		    anv->mmio_secure != anv->mmio_nvme ? "yes" : "no");
	if (anv->hw->has_lsq_nvmmu) {
		/*
		 * Enable NVMMU and linear submission queues which is required
		 * since T6000.
		 */""")

sub("""	anv->mmio_nvme = devm_platform_ioremap_resource_byname(pdev, "nvme");
	if (IS_ERR(anv->mmio_nvme)) {
		ret = PTR_ERR(anv->mmio_nvme);
		goto put_dev;
	}
""", """	anv->mmio_nvme = devm_platform_ioremap_resource_byname(pdev, "nvme");
	if (IS_ERR(anv->mmio_nvme)) {
		ret = PTR_ERR(anv->mmio_nvme);
		goto put_dev;
	}
	anv->mmio_secure = anv->mmio_nvme;
	if (platform_get_resource_byname(pdev, IORESOURCE_MEM, "secure")) {
		anv->mmio_secure =
			devm_platform_ioremap_resource_byname(pdev, "secure");
		if (IS_ERR(anv->mmio_secure)) {
			ret = PTR_ERR(anv->mmio_secure);
			goto put_dev;
		}
	}
""")

open(p, "w").write(s)
print("patched", p)
