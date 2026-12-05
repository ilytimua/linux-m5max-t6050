#!/usr/bin/env python3
"""soc/apple/sart: add SARTv4 (t6050, ADT sart-version = 4).

Layout from the SPTM SART version table (sptm.t6050, "SRT4" entry):
v3 registers with 24 entries instead of 16, so the arrays move:
CONFIG at 0x00 + 4*i, PADDR at 0x60 + 4*i, SIZE at 0xc0 + 4*i,
size/paddr in 4 KiB units, max 0x3fffffff.
Usage (from the kernel tree root): python3 sart_v4.py
"""
p = "drivers/soc/apple/sart.c"
s = open(p).read()

if "APPLE_SART4_" in s:
    print("already patched")
    raise SystemExit

def sub(old, new, count=1):
    global s
    assert s.count(old) == count, old
    s = s.replace(old, new)

sub("#define APPLE_SART_MAX_ENTRIES 16\n",
    "#define APPLE_SART_MAX_ENTRIES 24\n")

sub("""#define APPLE_SART3_FLAGS_ALLOW 0xff
""", """#define APPLE_SART3_FLAGS_ALLOW 0xff

/* SARTv4 registers: SARTv3 with 24 entries */
#define APPLE_SART4_CONFIG(idx) (0x00 + 4 * (idx))
#define APPLE_SART4_PADDR(idx)	(0x60 + 4 * (idx))
#define APPLE_SART4_SIZE(idx)	(0xc0 + 4 * (idx))
""")

sub("""	unsigned int flags_allow;
	unsigned int size_shift;""", """	unsigned int flags_allow;
	unsigned int num_entries;
	unsigned int size_shift;""")

for v, n in (("0", 16), ("2", 16), ("3", 16)):
    sub(f"""	.flags_allow = APPLE_SART{v}_FLAGS_ALLOW,
""", f"""	.flags_allow = APPLE_SART{v}_FLAGS_ALLOW,
	.num_entries = {n},
""")

sub("""static int apple_sart_probe(struct platform_device *pdev)""",
"""static void sart4_get_entry(struct apple_sart *sart, int index, u8 *flags,
			    phys_addr_t *paddr, size_t *size)
{
	phys_addr_t paddr_ = readl(sart->regs + APPLE_SART4_PADDR(index));
	size_t size_ = readl(sart->regs + APPLE_SART4_SIZE(index));

	*flags = readl(sart->regs + APPLE_SART4_CONFIG(index));
	*size = size_ << APPLE_SART3_SIZE_SHIFT;
	*paddr = paddr_ << APPLE_SART3_PADDR_SHIFT;
}

static void sart4_set_entry(struct apple_sart *sart, int index, u8 flags,
			    phys_addr_t paddr_shifted, size_t size_shifted)
{
	writel(paddr_shifted, sart->regs + APPLE_SART4_PADDR(index));
	writel(size_shifted, sart->regs + APPLE_SART4_SIZE(index));
	writel(flags, sart->regs + APPLE_SART4_CONFIG(index));
}

static struct apple_sart_ops sart_ops_v4 = {
	.get_entry = sart4_get_entry,
	.set_entry = sart4_set_entry,
	.flags_allow = APPLE_SART3_FLAGS_ALLOW,
	.num_entries = 24,
	.size_shift = APPLE_SART3_SIZE_SHIFT,
	.paddr_shift = APPLE_SART3_PADDR_SHIFT,
	.size_max = APPLE_SART3_SIZE_MAX,
};

static int apple_sart_probe(struct platform_device *pdev)""")

sub("	for (i = 0; i < APPLE_SART_MAX_ENTRIES; ++i) {",
    "	for (i = 0; i < sart->ops->num_entries; ++i) {", count=4)

sub("""	{
		.compatible = "apple,t6000-sart",
		.data = &sart_ops_v3,
	},""", """	{
		.compatible = "apple,t6050-sart",
		.data = &sart_ops_v4,
	},
	{
		.compatible = "apple,t6000-sart",
		.data = &sart_ops_v3,
	},""")

open(p, "w").write(s)
print("patched", p)
