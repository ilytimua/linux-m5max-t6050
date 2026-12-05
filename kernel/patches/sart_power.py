#!/usr/bin/env python3
"""soc/apple/sart: power the SART up before using it (t6050).

ADT sart-ans has "sart-power-managed" and "sart-power-reg-offset" (0x13e8)
into its third reg range (0x41dcc0000, inside the ANS NVMe BAR). macOS
(IOCoastGuardSARTMapper::iovmMapMemory) writes 0 there and polls until it
reads back 0 before mapping, and writes 1 when the last mapping goes away.
Without this the first SART entry write hangs the machine.

DT: reg[1] = that range, "apple,power-reg-offset" = offset. The range is
shared with the NVMe node, so it is mapped without requesting it. Linux
never powers the SART down again.
Usage (from the kernel tree root): python3 sart_power.py
"""
p = "drivers/soc/apple/sart.c"
s = open(p).read()

if "apple,power-reg-offset" in s:
    print("already patched")
    raise SystemExit

def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)

sub("#include <linux/io.h>\n", "#include <linux/io.h>\n#include <linux/iopoll.h>\n")

sub("""	unsigned long protected_entries;
	unsigned long used_entries;
};
""", """	unsigned long protected_entries;
	unsigned long used_entries;
};

#define APPLE_SART_POWER_TIMEOUT_US 100000

/* Optional power gate (t6050): write 0, wait until it reads back 0 */
static int apple_sart_power_on(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct resource *res;
	void __iomem *base;
	u32 offset, val;
	int ret;

	if (of_property_read_u32(dev->of_node, "apple,power-reg-offset", &offset))
		return 0;

	res = platform_get_resource(pdev, IORESOURCE_MEM, 1);
	if (!res || offset > resource_size(res) - 4)
		return -EINVAL;

	/* shared with the NVMe controller registers: map, do not request */
	base = devm_ioremap(dev, res->start, resource_size(res));
	if (!base)
		return -ENOMEM;

	dev_info(dev, "power reg 0x%x = 0x%x\\n", offset, readl(base + offset));
	writel(0, base + offset);
	ret = readl_poll_timeout(base + offset, val, !val, 100,
				 APPLE_SART_POWER_TIMEOUT_US);
	if (ret)
		dev_err(dev, "power on timed out (0x%x)\\n", val);
	else
		dev_info(dev, "powered on\\n");
	return ret;
}
""")

sub("""	sart->regs = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(sart->regs))
		return PTR_ERR(sart->regs);
""", """	sart->regs = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(sart->regs))
		return PTR_ERR(sart->regs);

	ret = apple_sart_power_on(pdev);
	if (ret)
		return ret;
""")

sub("""static int apple_sart_probe(struct platform_device *pdev)
{
	int i;""", """static int apple_sart_probe(struct platform_device *pdev)
{
	int i, ret;""")

sub("""		dev_dbg(sart->dev,
			"SART bootloader entry: index %02d;""", """		dev_info(sart->dev,
			"SART bootloader entry: index %02d;""")

open(p, "w").write(s)
print("patched", p)
