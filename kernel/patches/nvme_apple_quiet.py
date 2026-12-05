#!/usr/bin/env python3
"""nvme-apple: quiet the t6050 bring-up trace once NVMe works.

J714C_TRACE becomes dev_dbg() without the 100 ms pause (it added ~5 s to
boot). Enable it again with nvme_apple.dyndbg=+p and loglevel=8.
Also drops the IRQ counter of nvme_apple_lsq_probe.py.
Usage (from the kernel tree root, after nvme_apple_set_if_changed.py):
python3 nvme_apple_quiet.py
"""
p = "drivers/nvme/host/apple.c"
s = open(p).read()

if "/* t6050 bring-up trace (dyndbg) */" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""/* t6050 bring-up: log a step and give the console time to show it */
#define J714C_TRACE(anv, fmt, ...)					\\
	do {								\\
		dev_info((anv)->dev, "trace: " fmt "\\n", ##__VA_ARGS__);	\\
		msleep(100);						\\
	} while (0)
""", """/* t6050 bring-up trace (dyndbg) */
#define J714C_TRACE(anv, fmt, ...) \\
	dev_dbg((anv)->dev, "trace: " fmt "\\n", ##__VA_ARGS__)
""")

sub("""/* t6050 bring-up: NVMe interrupts seen */
static atomic_t j714c_irq_count = ATOMIC_INIT(0);

""", "")
sub("""
	atomic_inc(&j714c_irq_count);
""", "")

open(p, "w").write(s)
print("patched", p)
