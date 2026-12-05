#!/usr/bin/env python3
"""nvme-apple: tell a hang on the LSQ_CTRL write from a hang after ANS boot.

After "secure bar" the driver now waits 2 s, tracing every 200 ms with
jiffies and the number of NVMe interrupts seen, then traces a read of
APPLE_ANS_LINEAR_SQ_CTRL (0x24908) before writing it.
- prints stop during the wait: something after ANS boot (IRQ storm, ...)
- prints stop at the read or the write: that register access
Usage (from the kernel tree root, after nvme_apple_secure_bar.py):
python3 nvme_apple_lsq_probe.py
"""
p = "drivers/nvme/host/apple.c"
s = open(p).read()

if "j714c_irq_count" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""static irqreturn_t apple_nvme_irq(int irq, void *data)
{
	struct apple_nvme *anv = data;
	bool handled = false;
	unsigned long flags;
""", """/* t6050 bring-up: NVMe interrupts seen */
static atomic_t j714c_irq_count = ATOMIC_INIT(0);

static irqreturn_t apple_nvme_irq(int irq, void *data)
{
	struct apple_nvme *anv = data;
	bool handled = false;
	unsigned long flags;

	atomic_inc(&j714c_irq_count);
""")

sub("""	J714C_TRACE(anv, "secure bar: %s",
		    anv->mmio_secure != anv->mmio_nvme ? "yes" : "no");
	if (anv->hw->has_lsq_nvmmu) {""", """	J714C_TRACE(anv, "secure bar: %s",
		    anv->mmio_secure != anv->mmio_nvme ? "yes" : "no");
	for (int i = 0; i < 10; i++)
		J714C_TRACE(anv, "wait %d: jiffies %lu, nvme irqs %d", i, jiffies,
			    atomic_read(&j714c_irq_count));
	J714C_TRACE(anv, "lsq_ctrl read...");
	J714C_TRACE(anv, "lsq_ctrl = 0x%x, writing...",
		    readl(anv->mmio_nvme + APPLE_ANS_LINEAR_SQ_CTRL));
	if (anv->hw->has_lsq_nvmmu) {""")

open(p, "w").write(s)
print("patched", p)
