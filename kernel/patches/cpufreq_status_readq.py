#!/usr/bin/env python3
"""cpufreq: apple-soc: use 64-bit readq_relaxed for APPLE_DVFS_STATUS (t6050).

On t6050 several cluster/CPU MMIO blocks under 0x21Xxxxxxx hang the bus on
32-bit reads and require single 64-bit accesses. APPLE_DVFS_STATUS (+0x50) is
64-bit readable on hardware, so read it with readq_relaxed().
Usage (from the kernel tree root): python3 cpufreq_status_readq.py
"""
import pathlib

p = pathlib.Path("drivers/cpufreq/apple-soc-cpufreq.c")
s = p.read_text()
if "readq_relaxed(priv->reg_base + APPLE_DVFS_STATUS)" in s:
    print("already patched")
    raise SystemExit

old = "\t\tu32 reg = readl_relaxed(priv->reg_base + APPLE_DVFS_STATUS);"
new = "\t\tu64 reg = readq_relaxed(priv->reg_base + APPLE_DVFS_STATUS);"
assert s.count(old) == 1, old
s = s.replace(old, new)
p.write_text(s)
print("patched", p)
