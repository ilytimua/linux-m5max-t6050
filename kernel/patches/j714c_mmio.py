#!/usr/bin/env python3
"""soc/apple: j714c-mmio, a debugfs register peek/poke tool for bring-up.

/sys/kernel/debug/j714c/mmio:
  echo "r ADDR [COUNT]" > mmio; cat mmio    read COUNT 32-bit words
  echo "w ADDR VALUE"   > mmio; cat mmio    write one 32-bit word, read back
  echo "q ADDR [COUNT]" > mmio; cat mmio    read COUNT 64-bit words (8-byte aligned)
  echo "Q ADDR VALUE"   > mmio; cat mmio    write one 64-bit word, read back
Only physical ranges in the allow list (PMGR blocks) are accepted.
Usage (from the kernel tree root): python3 j714c_mmio.py
"""
import pathlib

SRC = r'''// SPDX-License-Identifier: GPL-2.0
/*
 * j714c bring-up: peek/poke a few known register blocks from user space
 * (/sys/kernel/debug/j714c/mmio). Only allow-listed ranges.
 */
#include <linux/debugfs.h>
#include <linux/init.h>
#include <linux/io.h>
#include <linux/kernel.h>
#include <linux/mutex.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <linux/uaccess.h>

static const struct {
	phys_addr_t start, end;
} j714c_mmio_allow[] = {
	{ 0x280600000, 0x2807fc000 },	/* PMGR reg[0]: PS group 0, clusters, CPU start */
	{ 0x280900000, 0x280958000 },	/* PMGR reg[1] */
	{ 0x288300000, 0x288384000 },	/* PMGR reg[9]: AON PS group 2 */
	{ 0x210000000, 0x213000000 },	/* CPU clusters: cpu/acc/cpm-impl-reg (ADT /cpus) */
	{ 0x284e00000, 0x284e10000 },	/* PMP0 ASC: CPU control, mailbox (ADT arm-io/pmp0 reg[0]) */
	{ 0x284850000, 0x284854000 },	/* PMP0 reg[1]: IORVBAR at +0 */
	{ 0x28c600000, 0x28c610000 },	/* SMC ASC (running), for comparison */
};

static DEFINE_MUTEX(j714c_mmio_lock);
static char j714c_mmio_out[4096];

static bool j714c_mmio_allowed(phys_addr_t a, size_t len)
{
	for (int i = 0; i < ARRAY_SIZE(j714c_mmio_allow); i++)
		if (a >= j714c_mmio_allow[i].start &&
		    a + len <= j714c_mmio_allow[i].end)
			return true;
	return false;
}

static ssize_t j714c_mmio_write(struct file *f, const char __user *ubuf,
				size_t len, loff_t *ppos)
{
	char buf[96], op;
	unsigned long long addr, arg = 1;
	void __iomem *p;
	size_t n = 0;
	int args;

	if (len >= sizeof(buf))
		return -EINVAL;
	if (copy_from_user(buf, ubuf, len))
		return -EFAULT;
	buf[len] = 0;

	args = sscanf(buf, "%c %llx %llx", &op, &addr, &arg);
	if (args < 2 || (addr & 3))
		return -EINVAL;

	mutex_lock(&j714c_mmio_lock);
	j714c_mmio_out[0] = 0;
	if (op == 'r') {
		if (args < 3)
			arg = 1;
		arg = min_t(unsigned long long, arg, 64);
		if (!j714c_mmio_allowed(addr, arg * 4)) {
			mutex_unlock(&j714c_mmio_lock);
			return -EPERM;
		}
		p = ioremap_np(addr, arg * 4);
		if (!p) {
			mutex_unlock(&j714c_mmio_lock);
			return -ENOMEM;
		}
		for (unsigned long long i = 0; i < arg; i++) {
			if (i % 4 == 0)
				n += scnprintf(j714c_mmio_out + n, sizeof(j714c_mmio_out) - n,
					       "%s%llx:", i ? "\n" : "", addr + i * 4);
			n += scnprintf(j714c_mmio_out + n, sizeof(j714c_mmio_out) - n,
				       " %08x", readl(p + i * 4));
		}
		scnprintf(j714c_mmio_out + n, sizeof(j714c_mmio_out) - n, "\n");
		iounmap(p);
	} else if (op == 'q' && !(addr & 7)) {
		if (args < 3)
			arg = 1;
		arg = min_t(unsigned long long, arg, 32);
		if (!j714c_mmio_allowed(addr, arg * 8)) {
			mutex_unlock(&j714c_mmio_lock);
			return -EPERM;
		}
		p = ioremap_np(addr, arg * 8);
		if (!p) {
			mutex_unlock(&j714c_mmio_lock);
			return -ENOMEM;
		}
		for (unsigned long long i = 0; i < arg; i++)
			n += scnprintf(j714c_mmio_out + n, sizeof(j714c_mmio_out) - n,
				       "%llx: %016llx\n", addr + i * 8, readq(p + i * 8));
		iounmap(p);
	} else if (op == 'Q' && args == 3 && !(addr & 7)) {
		if (!j714c_mmio_allowed(addr, 8)) {
			mutex_unlock(&j714c_mmio_lock);
			return -EPERM;
		}
		p = ioremap_np(addr, 8);
		if (!p) {
			mutex_unlock(&j714c_mmio_lock);
			return -ENOMEM;
		}
		writeq(arg, p);
		scnprintf(j714c_mmio_out, sizeof(j714c_mmio_out), "%llx: wrote %016llx, now %016llx\n",
			  addr, arg, readq(p));
		iounmap(p);
	} else if (op == 'w' && args == 3) {
		if (!j714c_mmio_allowed(addr, 4)) {
			mutex_unlock(&j714c_mmio_lock);
			return -EPERM;
		}
		p = ioremap_np(addr, 4);
		if (!p) {
			mutex_unlock(&j714c_mmio_lock);
			return -ENOMEM;
		}
		writel(arg, p);
		scnprintf(j714c_mmio_out, sizeof(j714c_mmio_out), "%llx: wrote %08llx, now %08x\n",
			  addr, arg, readl(p));
		iounmap(p);
	} else {
		mutex_unlock(&j714c_mmio_lock);
		return -EINVAL;
	}
	mutex_unlock(&j714c_mmio_lock);
	return len;
}

static int j714c_mmio_show(struct seq_file *s, void *unused)
{
	mutex_lock(&j714c_mmio_lock);
	seq_puts(s, j714c_mmio_out);
	mutex_unlock(&j714c_mmio_lock);
	return 0;
}

static int j714c_mmio_open(struct inode *inode, struct file *file)
{
	return single_open(file, j714c_mmio_show, NULL);
}

static const struct file_operations j714c_mmio_fops = {
	.open = j714c_mmio_open,
	.read = seq_read,
	.write = j714c_mmio_write,
	.llseek = seq_lseek,
	.release = single_release,
};

static int __init j714c_mmio_init(void)
{
	struct dentry *dir = debugfs_create_dir("j714c", NULL);

	debugfs_create_file("mmio", 0600, dir, NULL, &j714c_mmio_fops);
	return 0;
}
late_initcall(j714c_mmio_init);
'''

src = pathlib.Path("drivers/soc/apple/j714c-mmio.c")
src.write_text(SRC)
mk = pathlib.Path("drivers/soc/apple/Makefile")
m = mk.read_text()
if "j714c-mmio" not in m:
    mk.write_text(m + "\n# j714c bring-up register tool\nobj-$(CONFIG_DEBUG_FS) += j714c-mmio.o\n")
print("written", src)
