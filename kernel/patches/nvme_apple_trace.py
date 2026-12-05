#!/usr/bin/env python3
"""nvme-apple: bring-up trace of apple_nvme_reset_work() (t6050 debugging).

Prints each step with dev_info() and sleeps 100 ms afterwards so the line
reaches the framebuffer console before a possible hang.
Usage (from the kernel tree root): python3 nvme_apple_trace.py
"""
p = "drivers/nvme/host/apple.c"
s = open(p).read()

if "J714C_TRACE" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""static void apple_nvme_reset_work(struct work_struct *work)
{""", """/* t6050 bring-up: log a step and give the console time to show it */
#define J714C_TRACE(anv, fmt, ...)					\\
	do {								\\
		dev_info((anv)->dev, "trace: " fmt "\\n", ##__VA_ARGS__);	\\
		msleep(100);						\\
	} while (0)

static void apple_nvme_reset_work(struct work_struct *work)
{""")

sub("""	/* there's unfortunately no known way to recover if RTKit crashed :( */""",
"""	J714C_TRACE(anv, "reset: cpu_control 0x%x boot_status 0x%x",
		    readl(anv->mmio_coproc + APPLE_ANS_COPROC_CPU_CONTROL),
		    readl(anv->mmio_nvme + APPLE_ANS_BOOT_STATUS));

	/* there's unfortunately no known way to recover if RTKit crashed :( */""")

sub("""		ret = apple_rtkit_reinit(anv->rtk);
		if (ret)
			goto out;
""", """		J714C_TRACE(anv, "rtkit reinit");
		ret = apple_rtkit_reinit(anv->rtk);
		if (ret)
			goto out;
""")

sub("""		writel(APPLE_ANS_COPROC_CPU_CONTROL_RUN,
		       anv->mmio_coproc + APPLE_ANS_COPROC_CPU_CONTROL);

		ret = apple_rtkit_boot(anv->rtk);
	} else {
		ret = apple_rtkit_wake(anv->rtk);
	}
""", """		J714C_TRACE(anv, "cpu run, rtkit boot");
		writel(APPLE_ANS_COPROC_CPU_CONTROL_RUN,
		       anv->mmio_coproc + APPLE_ANS_COPROC_CPU_CONTROL);

		ret = apple_rtkit_boot(anv->rtk);
	} else {
		J714C_TRACE(anv, "cpu running, rtkit wake");
		ret = apple_rtkit_wake(anv->rtk);
	}
	J714C_TRACE(anv, "rtkit boot/wake: %d", ret);
""")

sub("""	if (ret) {
		dev_err(anv->dev, "ANS did not initialize");
		goto out;
	}
""", """	J714C_TRACE(anv, "boot_status 0x%x (%d)", boot_status, ret);
	if (ret) {
		dev_err(anv->dev, "ANS did not initialize");
		goto out;
	}
""")

sub("""	anv->ctrl.cap = readq(anv->mmio_nvme + NVME_REG_CAP);

	dev_dbg(anv->dev, "Enabling controller now");
	ret = nvme_enable_ctrl(&anv->ctrl);
	if (ret)
		goto out;
""", """	anv->ctrl.cap = readq(anv->mmio_nvme + NVME_REG_CAP);

	J714C_TRACE(anv, "queues set up, cap 0x%llx, enabling", anv->ctrl.cap);
	ret = nvme_enable_ctrl(&anv->ctrl);
	J714C_TRACE(anv, "enable: %d", ret);
	if (ret)
		goto out;
""")

open(p, "w").write(s)
print("patched", p)
