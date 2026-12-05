#!/usr/bin/env python3
"""nvme-apple: IOQA in the t6050 secure BAR is 0's based.

With the secure BAR, 0x1210 is the I/O queue attributes register (SPTM
sptm_nvme_bar_ioqa_reg): (CQ entries - 1) << 16 | (SQ entries - 1), like
AQA; the SPTM sizes the I/O SQ as (field + 1) * 64 bytes. The old meaning
(MAX_PEND_CMDS_CTRL = depth | depth << 16) told the firmware the queues have
65 entries, and it asserted "CQ (Host I/O) DB error ... head: 63" when the
host wrapped the 64-entry completion queue.
Usage (from the kernel tree root, after nvme_apple_write_window.py):
python3 nvme_apple_ioqa.py
"""
p = "drivers/nvme/host/apple.c"
s = open(p).read()

if "0's based on t6050" in s:
    print("already patched")
    raise SystemExit

old = """		/* Allow as many pending command as possible for both queues */
		j714c_set32(anv, anv->mmio_secure, APPLE_ANS_MAX_PEND_CMDS_CTRL,
			    anv->hw->max_queue_depth |
			    (anv->hw->max_queue_depth << 16), "ioqa");
"""
new = """		/*
		 * Allow as many pending command as possible for both queues.
		 * With the secure BAR this is IOQA, 0's based on t6050.
		 */
		depth = anv->hw->max_queue_depth;
		if (anv->mmio_secure != anv->mmio_nvme)
			depth--;
		j714c_set32(anv, anv->mmio_secure, APPLE_ANS_MAX_PEND_CMDS_CTRL,
			    depth | (depth << 16), "ioqa");
"""
assert s.count(old) == 1
s = s.replace(old, new)

old = """	unsigned int nr_io_queues = 1;
	int ret;
	u32 boot_status, aqa;"""
assert s.count(old) == 1
s = s.replace(old, """	unsigned int nr_io_queues = 1;
	int ret;
	u32 boot_status, aqa, depth;""")

open(p, "w").write(s)
print("patched", p)
