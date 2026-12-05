#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Try alternative CPU start encodings on t6050.

AppleT6050PMGR uses RegGroup 8 = (RegMap 0, offset 0x88000), the same block
m1n1 uses, but writes a per-cluster bit to +0x4 instead of m1n1's
1 << (4 * cluster + core). With the reset-vector marker stub installed,
dump the start block, then try to start core 1 of cluster 0 by hand with
several +0x4 encodings and see whether it reaches the stub.
"""
import sys, time, pathlib
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))

from m1n1.setup import *

NOP = 0xd503201f
ORIG0, ORIG4, BRANCH = 0xd2800609, 0x1400023e, 0x14000002
STUB = [0x58000140, 0xd53800a1, 0xd3482422, 0x92400823, 0x8b020c62,
        0xf8227801, 0xd5033f9f, 0xd2800609, 0x14000235]
NSLOTS = 32

base = u.base
words = [p.read32(base + 4 * i) for i in range(0x80 // 4)]
if words[0] != ORIG0 or words[1] != ORIG4 or any(w != NOP for w in words[2:]):
    print("Unexpected reset vector contents, not patching:", [hex(w) for w in words[:4]])
    sys.exit(1)

slots = u.malloc(8 * NSLOTS)
for i in range(NSLOTS):
    p.write64(slots + 8 * i, 0)
p.dc_civac(slots, 8 * NSLOTS)
alias = base | REGION_RW_EL0
for i, insn in enumerate(STUB):
    p.write32(alias + 0x8 + 4 * i, insn)
p.write64(alias + 0x30, slots)
p.write32(alias, BRANCH)
p.dc_civac(base, 0x80)
p.ic_ialluis()
if p.read32(base) != BRANCH or p.read32(base + 0x8) != STUB[0]:
    print("Stub not installed, stopping.")
    sys.exit(1)
print(f"Stub installed, slots at {slots:#x}")

pmgr = u.adt["/arm-io/pmgr"].get_reg(0)[0]
start = pmgr + 0x88000
print(f"PMGR reg0 {pmgr:#x}, CPU start block {start:#x}")


def dump(tag):
    vals = [p.read32(start + 4 * i) for i in range(16)]
    print(f"{tag:>14}: " + " ".join(f"{v:08x}" for v in vals))


def hits():
    p.dc_civac(slots, 8 * NSLOTS)
    return {(i // 8, i % 8): p.read64(slots + 8 * i)
            for i in range(NSLOTS) if p.read64(slots + 8 * i)}


dump("initial")

# Manual attempts on cluster 0, core 1 only
attempts = [
    ("sys bit0 (cluster 0)", 1 << 0),
    ("sys 0x3f (6 cores)", 0x3f),
    ("sys 0x7 (3 clusters)", 0x7),
    ("sys 0xffffffff", 0xffffffff),
]
for name, sysval in attempts:
    p.write32(start + 0x4, sysval)
    p.write32(start + 0x8, 1 << 1)
    time.sleep(0.2)
    dump(name)
    h = hits()
    print(f"    stub hits: {h if h else 'none'}")
    if h:
        print(f"==> core started with +0x4 = {sysval:#x}")
        break

print("\nm1n1's own attempt for comparison:")
p.smp_start_secondaries()
dump("after m1n1")
h = hits()
print(f"    stub hits: {h if h else 'none'}")
print("alive in m1n1:", [i for i in range(18) if p.smp_is_alive(i)])
