#!/usr/bin/env python3
"""iommu/apple-dart: more t8110 diagnostics for the t6050 MTP DART.

On an IRQ without ERROR_FLAG also dump the ERROR/ERROR_ADDR registers of the
two neighbouring 16K pages (the ADT dart-mtp reg[0] is 0xc000 long) and the
first words of the DAPF block (DT reg index 1), to find who raises IRQ 659.
Apply after dart_t8110_debug.py. Usage (from the kernel tree root).
"""
p = "drivers/iommu/apple-dart.c"
s = open(p).read()

if "apple_dart_dbg_dapf" in s:
    print("already patched")
    raise SystemExit


def sub(old, new):
    global s
    assert s.count(old) == 1, old
    s = s.replace(old, new)


sub("""static void apple_dart_dump_boot_state(struct apple_dart *dart)
{
	int i;
""", """static void __iomem *apple_dart_dbg_dapf;
static resource_size_t apple_dart_dbg_size;

static void apple_dart_dump_boot_state(struct apple_dart *dart)
{
	struct resource res;
	int i;

	if (!of_address_to_resource(dart->dev->of_node, 0, &res))
		apple_dart_dbg_size = resource_size(&res);
	apple_dart_dbg_dapf = of_iomap(dart->dev->of_node, 1);
""")

sub("""		if (dumped++ < 5)
			dev_err(dart->dev,
				"irq without ERROR_FLAG: error %08x mask %08x addr %016llx streams %08x %08x\\n",
				error, readl(dart->regs + DART_T8110_ERROR_MASK), addr,
				readl(dart->regs + DART_T8110_ERROR_STREAMS),
				readl(dart->regs + DART_T8110_ERROR_STREAMS + 4));
		return IRQ_NONE;""", """		if (dumped++ < 3) {
			int pg;

			dev_err(dart->dev,
				"irq without ERROR_FLAG: error %08x mask %08x addr %016llx streams %08x %08x\\n",
				error, readl(dart->regs + DART_T8110_ERROR_MASK), addr,
				readl(dart->regs + DART_T8110_ERROR_STREAMS),
				readl(dart->regs + DART_T8110_ERROR_STREAMS + 4));
			for (pg = 0x4000; pg + 0x4000 <= apple_dart_dbg_size; pg += 0x4000)
				dev_err(dart->dev,
					"  page +%#x: p0 %08x err %08x mask %08x addr %08x:%08x streams %08x\\n",
					pg, readl(dart->regs + pg),
					readl(dart->regs + pg + DART_T8110_ERROR),
					readl(dart->regs + pg + DART_T8110_ERROR_MASK),
					readl(dart->regs + pg + DART_T8110_ERROR_ADDR_HI),
					readl(dart->regs + pg + DART_T8110_ERROR_ADDR_LO),
					readl(dart->regs + pg + DART_T8110_ERROR_STREAMS));
			if (apple_dart_dbg_dapf)
				dev_err(dart->dev,
					"  dapf: %08x %08x %08x %08x | %08x %08x %08x %08x\\n",
					readl(apple_dart_dbg_dapf + 0x0), readl(apple_dart_dbg_dapf + 0x4),
					readl(apple_dart_dbg_dapf + 0x8), readl(apple_dart_dbg_dapf + 0xc),
					readl(apple_dart_dbg_dapf + 0x100), readl(apple_dart_dbg_dapf + 0x104),
					readl(apple_dart_dbg_dapf + 0x108), readl(apple_dart_dbg_dapf + 0x10c));
		}
		return IRQ_NONE;""")

if "#include <linux/of_address.h>" not in s:
    sub("#include <linux/of.h>\n", "#include <linux/of.h>\n#include <linux/of_address.h>\n")

open(p, "w").write(s)
print("patched")
