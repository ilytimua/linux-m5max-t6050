#!/usr/bin/env python3
"""spmi/apple: support the generation 4 controller (t6050, ADT "gen" = 4).

macOS AppleSPMI has a handler per controller generation; each fills the same
register table in initHandler(). Generation 0 (the layout this driver was
written for) vs generation 4:
  status          +0x000 -> +0x200
  command FIFO    +0x004 -> +0x210
  response FIFO   +0x008 -> +0x220
  IRQ mask        +0x020 -> +0x400
  IRQ ack/status  +0x060 -> +0x600
  RX FIFO empty   bit 24 -> bit 30
  IRQ words       6(+notify) -> 8
The register block is 0x4000 long on t6050 (ADT nub-spmi-* reg[0]).
On generation 4 the RX notify interrupt is not used: the status is polled.
Usage (from the kernel tree root): python3 spmi_apple_gen4.py
"""
p = "drivers/spmi/spmi-apple-controller.c"
s = open(p).read()

if "apple_spmi_regs" in s:
    print("already patched")
    raise SystemExit

def sub(old, new, count=1):
    global s
    assert s.count(old) == count, (old, s.count(old))
    s = s.replace(old, new)

# register accesses go through a per-generation table
lines = s.split("\n")
for i, l in enumerate(lines):
    if l.startswith("#define") or l.lstrip().startswith(("/*", "*")):
        continue
    l = l.replace("SPMI_STATUS_REG", "spmi->r->status")
    l = l.replace("SPMI_CMD_REG", "spmi->r->cmd")
    l = l.replace("SPMI_RSP_REG", "spmi->r->rsp")
    l = l.replace("SPMI_IRQ_MASK_BASE", "spmi->r->irq_mask")
    l = l.replace("SPMI_IRQ_ACK_BASE", "spmi->r->irq_ack")
    l = l.replace("SPMI_RX_FIFO_EMPTY", "spmi->r->rx_empty")
    lines[i] = l
s = "\n".join(lines)

sub("""struct apple_spmi {
	void __iomem *regs;""", """struct apple_spmi_regs {
	u32 status;
	u32 cmd;
	u32 rsp;
	u32 irq_mask;
	u32 irq_ack;
	u32 rx_empty;
	unsigned int irq_words;	/* incl. the notify word, if any */
	bool notify;		/* RX notify interrupt (SPMI_IRQ_NOTIFY) */
};

/* generation 0 (M1 .. M3) */
static const struct apple_spmi_regs apple_spmi_regs_gen0 = {
	.status = 0x0, .cmd = 0x4, .rsp = 0x8,
	.irq_mask = 0x20, .irq_ack = 0x60,
	.rx_empty = BIT(24),
	.irq_words = SPMI_NUM_IRQS / 32,
	.notify = true,
};

/* generation 4 (t6050): layout from macOS AppleGen4SPMIHandler::initHandler */
static const struct apple_spmi_regs apple_spmi_regs_gen4 = {
	.status = 0x200, .cmd = 0x210, .rsp = 0x220,
	.irq_mask = 0x400, .irq_ack = 0x600,
	.rx_empty = BIT(30),
	.irq_words = SPMI_NUM_PERIPHERAL_IRQS / 32,
	.notify = false,
};

struct apple_spmi {
	void __iomem *regs;
	const struct apple_spmi_regs *r;""")

# notify interrupt only where it exists
sub("""	val = readl(spmi->regs + spmi->r->irq_ack + (SPMI_IRQ_NOTIFY / 32) * 4);
	if (val & BIT(SPMI_IRQ_NOTIFY % 32)) {""", """	val = spmi->r->notify ?
		readl(spmi->regs + spmi->r->irq_ack + (SPMI_IRQ_NOTIFY / 32) * 4) : 0;
	if (val & BIT(SPMI_IRQ_NOTIFY % 32)) {""")

sub("""	for (size_t offset = 0; offset < SPMI_NUM_IRQS / 8; offset += 4) {""",
    """	for (size_t offset = 0; offset < spmi->r->irq_words * 4; offset += 4) {""")

sub("""	spmi->notify_irq = true;""", """	spmi->notify_irq = spmi->r->notify;""")

sub("""	irq_set_chained_handler_and_data(spmi->irq, apple_spmi_irq_handler, spmi);
	apple_spmi_irq_unmask_raw(spmi, SPMI_IRQ_NOTIFY);""",
    """	irq_set_chained_handler_and_data(spmi->irq, apple_spmi_irq_handler, spmi);
	if (spmi->r->notify)
		apple_spmi_irq_unmask_raw(spmi, SPMI_IRQ_NOTIFY);""")

sub("""	spmi->regs = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(spmi->regs))
		return PTR_ERR(spmi->regs);
""", """	spmi->regs = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(spmi->regs))
		return PTR_ERR(spmi->regs);
	spmi->r = of_device_get_match_data(&pdev->dev) ?: &apple_spmi_regs_gen0;
""")

sub("""	{ .compatible = "apple,t8103-spmi", },""", """	{ .compatible = "apple,t6050-spmi", .data = &apple_spmi_regs_gen4 },
	{ .compatible = "apple,t8103-spmi", },""")

if "#include <linux/of_device.h>" not in s and "#include <linux/of.h>" not in s:
    sub("#include <linux/platform_device.h>\n",
        "#include <linux/of.h>\n#include <linux/platform_device.h>\n")

open(p, "w").write(s)
print("patched", p)
