#!/usr/bin/env python3
"""iommu/apple-dart: bring-up diagnostics for t8110 DARTs (t6050 MTP).

1. Before the first hardware reset, print the stream configuration left by
   iBoot (ENABLE_STREAMS, per-stream TCR/TTBR) so we can see which stream
   the coprocessor actually uses.
2. When the IRQ fires without ERROR_FLAG, dump the raw error registers a few
   times instead of silently returning IRQ_NONE.
Usage (from the kernel tree root): python3 dart_t8110_debug.py
"""
p = "drivers/iommu/apple-dart.c"
s = open(p).read()

if "apple_dart_dump_boot_state" in s:
    print("already patched")
    raise SystemExit


def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)


sub("""static int apple_dart_hw_reset(struct apple_dart *dart)
{""", """static void apple_dart_dump_boot_state(struct apple_dart *dart)
{
	int i;

	if (dart->hw->type != DART_T8110)
		return;

	dev_info(dart->dev, "boot state: ENABLE_STREAMS %08x TCR0 %08x ERROR %08x\\n",
		 readl(dart->regs + DART_T8110_ENABLE_STREAMS),
		 readl(dart->regs + DART_T8110_TCR),
		 readl(dart->regs + DART_T8110_ERROR));
	for (i = 0; i < dart->num_streams; i++)
		dev_info(dart->dev, "boot state: sid %2d TCR %08x TTBR %08x\\n", i,
			 readl(dart->regs + DART_T8110_TCR + 4 * i),
			 readl(dart->regs + DART_T8110_TTBR + 4 * i));
}

static int apple_dart_hw_reset(struct apple_dart *dart)
{""")

# Dump only at probe time, right before the first reset
sub("""	if (!dart->locked) {
		ret = apple_dart_hw_reset(dart);
		if (ret)
			goto err_clk_disable;""", """	if (!dart->locked) {
		apple_dart_dump_boot_state(dart);
		ret = apple_dart_hw_reset(dart);
		if (ret)
			goto err_clk_disable;""")

sub("""	if (!(error & DART_T8110_ERROR_FLAG))
		return IRQ_NONE;

	/* there should only be a single bit set but let's use == to be sure */""",
    """	if (!(error & DART_T8110_ERROR_FLAG)) {
		static int dumped;

		if (dumped++ < 5)
			dev_err(dart->dev,
				"irq without ERROR_FLAG: error %08x mask %08x addr %016llx streams %08x %08x\\n",
				error, readl(dart->regs + DART_T8110_ERROR_MASK), addr,
				readl(dart->regs + DART_T8110_ERROR_STREAMS),
				readl(dart->regs + DART_T8110_ERROR_STREAMS + 4));
		return IRQ_NONE;
	}

	/* there should only be a single bit set but let's use == to be sure */""")

open(p, "w").write(s)
print("patched")
