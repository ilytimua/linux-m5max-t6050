#!/usr/bin/env python3
"""usb/typec/tipd/spmi: allow SN201202x without a "select" interrupt (t6050).

On M3 the ADT hpm nodes have four interrupts (interrupt-type 0,1,2,3:
irq, select, sleep, wake). On M5 (t6050) there are only three (types 0,2,3):
no "select". Without that interrupt, register selection is confirmed by
polling register 0 until it reads back the selected address, which the
driver already does right after the interrupt.
Usage (from the kernel tree root): python3 tipd_spmi_no_select.py
"""
p = "drivers/usb/typec/tipd/spmi.c"
s = open(p).read()

if "has_select_irq" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("""	reinit_completion(&sn->select_completion);
	err = spmi_register_zero_write(sdev, reg);
	if (err)
		return err;

	if (!wait_for_completion_timeout(&sn->select_completion, msecs_to_jiffies(100)))
		return -ETIMEDOUT;

	while (--attempts) {""", """	reinit_completion(&sn->select_completion);
	err = spmi_register_zero_write(sdev, reg);
	if (err)
		return err;

	if (sn->has_select_irq) {
		if (!wait_for_completion_timeout(&sn->select_completion,
						 msecs_to_jiffies(100)))
			return -ETIMEDOUT;
	} else {
		/* t6050: no select interrupt, poll for the selection instead */
		attempts = 20;
		warned = true;
	}

	while (--attempts) {""")

sub("""	irq_select = of_irq_get_byname(device->dev.of_node, "select");
	if (irq_select < 0)
		return irq_select;""", """	irq_select = of_irq_get_byname(device->dev.of_node, "select");
	if (irq_select == -EINVAL || irq_select == -ENODATA)
		irq_select = 0;	/* t6050 */
	else if (irq_select < 0)
		return irq_select;
	sn->has_select_irq = irq_select > 0;""")

sub("""	ret = devm_request_irq(&device->dev, irq_select, sn201202x_irq,
			       0, NULL, &sn->select_completion);
	if (ret)
		return ret;""", """	if (sn->has_select_irq) {
		ret = devm_request_irq(&device->dev, irq_select, sn201202x_irq,
				       0, NULL, &sn->select_completion);
		if (ret)
			return ret;
	}""")

open(p, "w").write(s)
print("patched", p)

h = "drivers/usb/typec/tipd/tps6598x.h"
t = open(h).read()
old = """	struct completion wake_completion;
	struct spmi_device *sdev;
};"""
assert t.count(old) == 1
t = t.replace(old, """	struct completion wake_completion;
	struct spmi_device *sdev;
	bool has_select_irq;
};""")
open(h, "w").write(t)
print("patched", h)
