#!/usr/bin/env python3
"""soc/apple: j714c-smp, a reset-vector marker for secondary core bring-up.

On t6050 every core's RVBAR (cpu-impl-reg +0x0) is locked by iBoot to the
stage 1 m1n1 base, which moves from boot to boot (seen 0x10004ce8000,
0x1000411c000, 0x1000591c000). The DT reserves 0x10004000000..0x10006000000
(/reserved-memory/j714c-rvbar, kept in the linear map) so nothing in Linux
lives there.

/sys/kernel/debug/j714c_smp/ctl:
  echo stub > ctl; cat ctl   read cpu0 RVBAR, put a stub there: each core that
                             starts stores MPIDR and CurrentEL in its slot
                             (cluster * 8 + core) and waits in WFE
  echo show > ctl; cat ctl   print the filled slots
  echo "poke OFF VAL" > ctl  replace a 32-bit word of the stub page (hex), cleaned to DRAM
  echo "peek OFF [N]" > ctl  dump N (default 4, max 64) words of the stub page from DRAM
  echo "fill PA LEN" > ctl   fill [PA, PA+LEN) of the reserved range with NOPs + MMIO marker
  echo "rphys PA [N]" > ctl  dump N (max 64) words at PA of the reserved range from DRAM
/sys/kernel/debug/j714c_smp/sysreg: echo N > sysreg; cat sysreg   read system register N of
  the boot core (RVBAR_EL2, CTRR/CTXR; "end" past the last one; an unimplemented one oopses
  the writing process, cat then shows "TRAPPED")
/sys/kernel/debug/j714c_smp/adt: iBoot's ADT (place from /chosen j714c,adt), read-only
The stub is written only when the RVBAR page lies inside the reserved range
and outside the kernel image and the initramfs.
Usage (from the kernel tree root): python3 j714c_smp.py
"""
import pathlib

SRC = r'''// SPDX-License-Identifier: GPL-2.0
/*
 * j714c bring-up: marker stub at the (locked) reset vector of the secondary
 * cores, to see whether a core start request makes a core run at all.
 */
#include <linux/debugfs.h>
#include <linux/init.h>
#include <linux/initrd.h>
#include <linux/io.h>
#include <linux/kernel.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/of_reserved_mem.h>
#include <linux/seq_file.h>
#include <linux/sizes.h>
#include <linux/uaccess.h>
#include <asm/cacheflush.h>
#include <asm/sections.h>
#include <asm/sysreg.h>

/* Apple fast IPI request registers (as drivers/irqchip/irq-apple-aic.c) */
#define J714C_IPI_RR_LOCAL	sys_reg(3, 5, 15, 0, 0)
#define J714C_IPI_RR_GLOBAL	sys_reg(3, 5, 15, 0, 1)

#define J714C_CPU0_IMPL		0x210050000ULL
#define J714C_STUB_SIZE		SZ_16K
#define J714C_MARK_OFF		0x100
#define J714C_SLOTS		64

/* stub.S: mrs mpidr/CurrentEL, slot = Aff1 * 8 + Aff0, store, dsb, wfe loop */
static const u32 j714c_stub[] = {
	0xd53800a0, 0xd5384244, 0x92400802, 0xd3482803,
	0x8b030c42, 0x10000761, 0x8b021021, 0xf9000020,
	0xd2ab4b45, 0xaa0400a5, 0xf9000425, 0xd5033f9f,
	0xd503205f, 0x17ffffff,
};

static DEFINE_MUTEX(j714c_smp_lock);
static char j714c_smp_out[2048];
static void *j714c_stub_va;
static phys_addr_t j714c_stub_pa;
static struct debugfs_blob_wrapper j714c_adt;
/* phys_initrd_* are __initdata: copied at init time */
static phys_addr_t j714c_initrd_start, j714c_initrd_size;

static bool j714c_overlaps(phys_addr_t a, phys_addr_t len, phys_addr_t b, phys_addr_t blen)
{
	return blen && a < b + blen && b < a + len;
}

static int j714c_smp_stub(void)
{
	struct device_node *np;
	struct reserved_mem *rmem;
	void __iomem *impl;
	phys_addr_t pa;
	u64 rvbar;
	void *va;
	u32 old[4], now[4];

	impl = ioremap_np(J714C_CPU0_IMPL, 8);
	if (!impl)
		return -ENOMEM;
	rvbar = readl(impl) | (u64)readl(impl + 4) << 32;
	iounmap(impl);
	pa = rvbar & GENMASK_ULL(47, 14);

	np = of_find_node_by_path("/reserved-memory/j714c-rvbar@10004000000");
	rmem = np ? of_reserved_mem_lookup(np) : NULL;
	of_node_put(np);
	if (!rmem || pa < rmem->base || pa + J714C_STUB_SIZE > rmem->base + rmem->size) {
		scnprintf(j714c_smp_out, sizeof(j714c_smp_out),
			  "RVBAR %016llx: page %pa outside the reserved range, not touched\n",
			  rvbar, &pa);
		return 0;
	}
	if (j714c_overlaps(pa, J714C_STUB_SIZE, __pa_symbol(_text),
			   __pa_symbol(_end) - __pa_symbol(_text)) ||
	    j714c_overlaps(pa, J714C_STUB_SIZE, j714c_initrd_start, j714c_initrd_size)) {
		scnprintf(j714c_smp_out, sizeof(j714c_smp_out),
			  "RVBAR %016llx: page %pa overlaps the kernel or initramfs, not touched\n",
			  rvbar, &pa);
		return 0;
	}

	va = memremap(pa, J714C_STUB_SIZE, MEMREMAP_WB);
	if (!va)
		return -ENOMEM;
	/* what was there (stage 1 m1n1), as seen in DRAM */
	dcache_inval_poc((unsigned long)va, (unsigned long)va + 16);
	memcpy(old, va, sizeof(old));
	memset(va, 0, J714C_STUB_SIZE);
	memcpy(va, j714c_stub, sizeof(j714c_stub));
	dcache_clean_inval_poc((unsigned long)va, (unsigned long)va + J714C_STUB_SIZE);
	/* read back from DRAM: a write-protected range (AMCC/CTRR) drops the stub */
	memcpy(now, va, sizeof(now));
	if (j714c_stub_va)
		memunmap(j714c_stub_va);
	j714c_stub_va = va;
	j714c_stub_pa = pa;
	scnprintf(j714c_smp_out, sizeof(j714c_smp_out),
		  "RVBAR %016llx: stub written at %pa (reserved %pa+%pa)\n"
		  "before: %08x %08x %08x %08x\n"
		  "after:  %08x %08x %08x %08x (%s)\n",
		  rvbar, &pa, &rmem->base, &rmem->size,
		  old[0], old[1], old[2], old[3], now[0], now[1], now[2], now[3],
		  memcmp(now, j714c_stub, sizeof(now)) ? "STUB NOT IN DRAM" : "stub in DRAM");
	return 0;
}

/* MMIO marker (smp-try15): clear bit 17 of the W1C start mask 0x280688004, then loop */
static const u32 j714c_marker[] = {
	0xd2800081, 0xf2b00d01, 0xf2c00041, 0x52a00042, 0xb9000022, 0xd5033f9f, 0x14000000,
};

/* map [pa, pa + len) of the reserved range, refusing the kernel image and the initramfs */
static void *j714c_smp_map(phys_addr_t pa, size_t len)
{
	struct device_node *np;
	struct reserved_mem *rmem;

	np = of_find_node_by_path("/reserved-memory/j714c-rvbar@10004000000");
	rmem = np ? of_reserved_mem_lookup(np) : NULL;
	of_node_put(np);
	if (!rmem || !len || (pa & 3) || pa < rmem->base || pa + len > rmem->base + rmem->size ||
	    j714c_overlaps(pa, len, __pa_symbol(_text), __pa_symbol(_end) - __pa_symbol(_text)) ||
	    j714c_overlaps(pa, len, j714c_initrd_start, j714c_initrd_size))
		return NULL;
	return memremap(pa, len, MEMREMAP_WB);
}

static int j714c_smp_fill(phys_addr_t pa, size_t len)
{
	size_t n = len / 4, m = ARRAY_SIZE(j714c_marker);
	u32 *p;

	if (n < m || len > SZ_1M)
		return -EINVAL;
	p = j714c_smp_map(pa, len);
	if (!p)
		return -EPERM;
	for (size_t i = 0; i < n - m; i++)
		p[i] = 0xd503201f;	/* nop */
	memcpy(p + n - m, j714c_marker, sizeof(j714c_marker));
	dcache_clean_inval_poc((unsigned long)p, (unsigned long)p + len);
	scnprintf(j714c_smp_out, sizeof(j714c_smp_out),
		  "%pa..+%zx: %zu nops + marker, first %08x last %08x\n", &pa, len, n - m, p[0],
		  p[n - 1]);
	memunmap(p);
	return 0;
}

static int j714c_smp_rphys(phys_addr_t pa, size_t n)
{
	size_t o = 0;
	u32 *p;

	p = j714c_smp_map(pa, n * 4);
	if (!p)
		return -EPERM;
	dcache_inval_poc((unsigned long)p, (unsigned long)(p + n));
	for (size_t i = 0; i < n; i++) {
		if (i % 8 == 0)
			o += scnprintf(j714c_smp_out + o, sizeof(j714c_smp_out) - o, "%s%llx:",
				       i ? "\n" : "", (unsigned long long)pa + i * 4);
		o += scnprintf(j714c_smp_out + o, sizeof(j714c_smp_out) - o, " %08x", p[i]);
	}
	scnprintf(j714c_smp_out + o, sizeof(j714c_smp_out) - o, "\n");
	memunmap(p);
	return 0;
}

static void j714c_smp_show(void)
{
	u64 *mark;
	size_t n;
	int found = 0;

	if (!j714c_stub_va) {
		scnprintf(j714c_smp_out, sizeof(j714c_smp_out), "no stub (echo stub first)\n");
		return;
	}
	mark = j714c_stub_va + J714C_MARK_OFF;
	dcache_inval_poc((unsigned long)mark, (unsigned long)(mark + 2 * J714C_SLOTS));
	n = scnprintf(j714c_smp_out, sizeof(j714c_smp_out), "stub at %pa\n", &j714c_stub_pa);
	for (int i = 0; i < J714C_SLOTS; i++) {
		if (!mark[2 * i] && !mark[2 * i + 1])
			continue;
		found++;
		n += scnprintf(j714c_smp_out + n, sizeof(j714c_smp_out) - n,
			       "slot %2d (cluster %d core %d): MPIDR %016llx  EL%llu  tag %08llx\n",
			       i, i / 8, i % 8, mark[2 * i], (mark[2 * i + 1] >> 2) & 3,
			       mark[2 * i + 1] >> 16);
	}
	scnprintf(j714c_smp_out + n, sizeof(j714c_smp_out) - n, "%d core(s) reached the stub\n",
		  found);
}

static ssize_t j714c_smp_write(struct file *f, const char __user *ubuf, size_t len,
			       loff_t *ppos)
{
	char buf[32];
	unsigned long long v, w;
	int ret = 0;

	if (len >= sizeof(buf))
		return -EINVAL;
	if (copy_from_user(buf, ubuf, len))
		return -EFAULT;
	buf[len] = 0;

	mutex_lock(&j714c_smp_lock);
	j714c_smp_out[0] = 0;
	if (sysfs_streq(buf, "stub"))
		ret = j714c_smp_stub();
	else if (sysfs_streq(buf, "show"))
		j714c_smp_show();
	else if (sscanf(buf, "poke %llx %llx", &v, &w) == 2) {
		/* replace one 32-bit word of the stub page (e.g. other code at the reset vector) */
		if (!j714c_stub_va || v >= J714C_STUB_SIZE || (v & 3)) {
			ret = -EINVAL;
		} else {
			u32 *p = j714c_stub_va + v;

			*p = w;
			dcache_clean_inval_poc((unsigned long)p, (unsigned long)(p + 1));
			scnprintf(j714c_smp_out, sizeof(j714c_smp_out), "stub+%llx = %08x\n", v, *p);
		}
	} else if (sscanf(buf, "peek %llx %llx", &v, &w) >= 1) {
		/* dump 32-bit words of the stub page as seen in DRAM */
		size_t n = 0;

		if (sscanf(buf, "peek %llx %llx", &v, &w) < 2)
			w = 4;
		w = min_t(unsigned long long, w, 64);
		if (!j714c_stub_va || (v & 3) || v + w * 4 > J714C_STUB_SIZE) {
			ret = -EINVAL;
		} else {
			u32 *p = j714c_stub_va + v;

			dcache_inval_poc((unsigned long)p, (unsigned long)(p + w));
			for (unsigned long long i = 0; i < w; i++) {
				if (i % 8 == 0)
					n += scnprintf(j714c_smp_out + n, sizeof(j714c_smp_out) - n,
						       "%sstub+%03llx:", i ? "\n" : "", v + i * 4);
				n += scnprintf(j714c_smp_out + n, sizeof(j714c_smp_out) - n, " %08x", p[i]);
			}
			scnprintf(j714c_smp_out + n, sizeof(j714c_smp_out) - n, "\n");
		}
	} else if (sscanf(buf, "fill %llx %llx", &v, &w) == 2) {
		/*
		 * Fill [v, v + w) of the reserved range with NOPs (a slide) and put the MMIO
		 * marker at its end: a core that starts anywhere in the range slides into it.
		 */
		ret = j714c_smp_fill(v, w);
	} else if (sscanf(buf, "rphys %llx %llx", &v, &w) >= 1) {
		if (sscanf(buf, "rphys %llx %llx", &v, &w) < 2)
			w = 4;
		ret = j714c_smp_rphys(v, min_t(unsigned long long, w, 64));
	} else if (sysfs_streq(buf, "sev")) {
		dsb(sy);
		sev();
		scnprintf(j714c_smp_out, sizeof(j714c_smp_out), "sev sent\n");
	} else if (sscanf(buf, "ipig %llx", &v) == 1) {
		/* fast IPI: bits 7:0 core, 23:16 cluster */
		write_sysreg_s(v, J714C_IPI_RR_GLOBAL);
		isb();
		scnprintf(j714c_smp_out, sizeof(j714c_smp_out), "global IPI %llx sent (my MPIDR %llx)\n",
			  v, read_cpuid_mpidr());
	} else if (sscanf(buf, "ipil %llx", &v) == 1) {
		write_sysreg_s(v, J714C_IPI_RR_LOCAL);
		isb();
		scnprintf(j714c_smp_out, sizeof(j714c_smp_out), "local IPI %llx sent (my MPIDR %llx)\n",
			  v, read_cpuid_mpidr());
	}
	else
		ret = -EINVAL;
	mutex_unlock(&j714c_smp_lock);
	return ret ? ret : len;
}

/*
 * Read-only access to system registers of the boot core: the architectural
 * RVBAR_EL2 and Apple's CTRR/CTXR (read-only/execute-only region) registers
 * (encodings from m1n1 cpu_regs.h). One register per write, without a lock: an
 * encoding this core does not implement traps as UNDEF and oopses only the
 * writing process.
 */
static const char *const j714c_sysregs[] = {
/*SYSREG_TABLE*/
};
static char j714c_sysreg_out[128];

/* mrs needs the encoding at build time: one case per table entry */
static u64 j714c_read_sysreg(int i)
{
	switch (i) {
/*SYSREG_CASES*/
	default: return 0;
	}
}

static ssize_t j714c_sysreg_write(struct file *f, const char __user *ubuf, size_t len,
				  loff_t *ppos)
{
	char buf[16];
	unsigned int i;

	if (len >= sizeof(buf) || copy_from_user(buf, ubuf, len))
		return -EINVAL;
	buf[len] = 0;
	if (kstrtouint(strim(buf), 0, &i))
		return -EINVAL;
	if (i >= ARRAY_SIZE(j714c_sysregs)) {
		scnprintf(j714c_sysreg_out, sizeof(j714c_sysreg_out), "end\n");
		return len;
	}
	/* mark first: if the read traps, cat shows which register it was */
	scnprintf(j714c_sysreg_out, sizeof(j714c_sysreg_out), "%2u %-34s TRAPPED\n", i,
		  j714c_sysregs[i]);
	scnprintf(j714c_sysreg_out, sizeof(j714c_sysreg_out), "%2u %-34s %016llx\n", i,
		  j714c_sysregs[i], j714c_read_sysreg(i));
	return len;
}

static ssize_t j714c_sysreg_read(struct file *f, char __user *ubuf, size_t len, loff_t *ppos)
{
	return simple_read_from_buffer(ubuf, len, ppos, j714c_sysreg_out, strlen(j714c_sysreg_out));
}

static const struct file_operations j714c_sysreg_fops = {
	.write = j714c_sysreg_write,
	.read = j714c_sysreg_read,
	.llseek = default_llseek,
};

static int j714c_smp_seq_show(struct seq_file *s, void *unused)
{
	mutex_lock(&j714c_smp_lock);
	seq_puts(s, j714c_smp_out);
	mutex_unlock(&j714c_smp_lock);
	return 0;
}

static int j714c_smp_open(struct inode *inode, struct file *file)
{
	return single_open(file, j714c_smp_seq_show, NULL);
}

static const struct file_operations j714c_smp_fops = {
	.open = j714c_smp_open,
	.read = seq_read,
	.write = j714c_smp_write,
	.llseek = seq_lseek,
	.release = single_release,
};

static int __init j714c_smp_init(void)
{
	struct dentry *dir = debugfs_create_dir("j714c_smp", NULL);
	struct reserved_mem *rmem;
	struct device_node *np;
	u64 adt_pa, adt_size;

	j714c_initrd_start = phys_initrd_start;
	j714c_initrd_size = phys_initrd_size;

	debugfs_create_file("ctl", 0600, dir, NULL, &j714c_smp_fops);
	debugfs_create_file("sysreg", 0600, dir, NULL, &j714c_sysreg_fops);

	/*
	 * Read-only copy of the ADT that iBoot handed over in raw boot mode (m1n1
	 * passes its place in /chosen "j714c,adt"), to compare it with macOS. Only
	 * when it lies in the reserved range: other parts of low RAM hang the bus.
	 */
	np = of_find_node_by_path("/reserved-memory/j714c-rvbar@10004000000");
	rmem = np ? of_reserved_mem_lookup(np) : NULL;
	of_node_put(np);
	np = of_find_node_by_path("/chosen");
	if (rmem && np && !of_property_read_u64_index(np, "j714c,adt", 0, &adt_pa) &&
	    !of_property_read_u64_index(np, "j714c,adt", 1, &adt_size) && adt_size &&
	    adt_size <= SZ_4M && adt_pa >= rmem->base &&
	    adt_pa + adt_size <= rmem->base + rmem->size) {
		j714c_adt.data = phys_to_virt(adt_pa);
		j714c_adt.size = adt_size;
		debugfs_create_blob("adt", 0400, dir, &j714c_adt);
		pr_info("j714c-smp: iBoot ADT at %llx size %llx\n", adt_pa, adt_size);
	} else {
		pr_info("j714c-smp: no usable /chosen j714c,adt\n");
	}
	of_node_put(np);
	return 0;
}
late_initcall(j714c_smp_init);
'''

REGS = [
    ("RVBAR_EL2", 3, 4, 12, 0, 1),
    ("CTRR_LOCK/B_CTL_EL1 s3_4_c15_c2_2", 3, 4, 15, 2, 2),
    ("CTRR_A_LWR_EL1 s3_4_c15_c2_3", 3, 4, 15, 2, 3),
    ("CTRR_A_UPR_EL1 s3_4_c15_c2_4", 3, 4, 15, 2, 4),
    ("CTRR_A_CTL_EL1 s3_4_c15_c2_5", 3, 4, 15, 2, 5),
    ("CTRR_C_LWR_EL1", 3, 0, 11, 0, 0),
    ("CTRR_C_UPR_EL1", 3, 0, 11, 0, 1),
    ("CTRR_D_LWR_EL1", 3, 0, 11, 0, 2),
    ("CTRR_D_UPR_EL1", 3, 0, 11, 0, 3),
    ("CTRR_C_CTL_EL1", 3, 0, 11, 1, 4),
    ("CTRR_D_CTL_EL1", 3, 0, 11, 1, 5),
    ("CTRR_C_LWR_EL2", 3, 0, 11, 1, 0),
    ("CTRR_C_UPR_EL2", 3, 0, 11, 1, 1),
    ("CTRR_D_LWR_EL2", 3, 0, 11, 1, 2),
    ("CTRR_D_UPR_EL2", 3, 0, 11, 1, 3),
    ("CTRR_C_LWR_EL12", 3, 0, 11, 0, 4),
    ("CTRR_C_UPR_EL12", 3, 0, 11, 0, 5),
    ("CTRR_C_CTL_EL12", 3, 0, 11, 1, 6),
    ("CTXR_A_LWR_EL1", 3, 0, 11, 2, 2),
    ("CTXR_A_UPR_EL1", 3, 0, 11, 2, 3),
    ("CTXR_B_LWR_EL1", 3, 0, 11, 2, 4),
    ("CTXR_B_UPR_EL1", 3, 0, 11, 2, 5),
    ("CTXR_C_LWR_EL1", 3, 0, 11, 2, 6),
    ("CTXR_C_UPR_EL1", 3, 0, 11, 2, 7),
    ("CTXR_D_LWR_EL1", 3, 0, 11, 3, 0),
    ("CTXR_D_UPR_EL1", 3, 0, 11, 3, 1),
    ("CTXR_A_CTL_EL1", 3, 0, 11, 5, 2),
    ("CTXR_B_CTL_EL1", 3, 0, 11, 5, 3),
    ("CTXR_C_CTL_EL1", 3, 0, 11, 5, 4),
    ("CTXR_D_CTL_EL1", 3, 0, 11, 5, 5),
    ("ACC_CTRR_A_CTL_EL2", 3, 4, 15, 11, 4),
    ("ACC_CTRR_B_CTL_EL2", 3, 4, 15, 11, 5),
    ("ACC_CTRR_C_LWR_EL2", 3, 0, 11, 6, 6),
    ("ACC_CTRR_C_UPR_EL2", 3, 0, 11, 6, 7),
    ("ACC_CTRR_D_LWR_EL2", 3, 0, 11, 7, 0),
    ("ACC_CTRR_D_UPR_EL2", 3, 0, 11, 7, 1),
    ("ACC_CTRR_C_CTL_EL2", 3, 0, 11, 8, 2),
    ("ACC_CTRR_D_CTL_EL2", 3, 0, 11, 8, 3),
    ("ACC_CTXR_A_LWR_EL2", 3, 0, 11, 7, 2),
    ("ACC_CTXR_A_UPR_EL2", 3, 0, 11, 7, 3),
    ("ACC_CTXR_B_LWR_EL2", 3, 0, 11, 7, 4),
    ("ACC_CTXR_B_UPR_EL2", 3, 0, 11, 7, 5),
    ("ACC_CTXR_C_LWR_EL2", 3, 0, 11, 7, 6),
    ("ACC_CTXR_C_UPR_EL2", 3, 0, 11, 7, 7),
    ("ACC_CTXR_D_LWR_EL2", 3, 0, 11, 8, 0),
    ("ACC_CTXR_D_UPR_EL2", 3, 0, 11, 8, 1),
    ("ACC_CTXR_A_CTL_EL2", 3, 0, 11, 8, 4),
    ("ACC_CTXR_B_CTL_EL2", 3, 0, 11, 8, 5),
    ("ACC_CTXR_C_CTL_EL2", 3, 0, 11, 8, 6),
    ("ACC_CTXR_D_CTL_EL2", 3, 0, 11, 8, 7),
]
SRC = SRC.replace("/*SYSREG_TABLE*/", "".join('\t"%s",\n' % r[0] for r in REGS))
SRC = SRC.replace("/*SYSREG_CASES*/", "".join(
    "\tcase %d: return read_sysreg_s(sys_reg(%d, %d, %d, %d, %d));\n" % ((i,) + r[1:])
    for i, r in enumerate(REGS)))
src = pathlib.Path("drivers/soc/apple/j714c-smp.c")
src.write_text(SRC)
mk = pathlib.Path("drivers/soc/apple/Makefile")
m = mk.read_text()
if "j714c-smp" not in m:
    mk.write_text(m + "obj-$(CONFIG_DEBUG_FS) += j714c-smp.o\n")
print("written", src)
