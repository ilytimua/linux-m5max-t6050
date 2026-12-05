#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Do t6050 secondary cores execute anything at their (locked) RVBAR?

RVBAR points at m1n1.bin offset 0: the first entry of the reset vector table
("mov x9, #0x30; b cpu_reset", then NOP padding up to 0x80). Put a tiny stub
into that padding: every core that reaches it stores its MPIDR into a slot of
a heap buffer, then continues to cpu_reset exactly as before.
Then start the secondaries and read the slots back.
"""
import sys, pathlib
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))

from m1n1.setup import *

NOP = 0xd503201f
ORIG0 = 0xd2800609          # mov x9, #0x30
ORIG4 = 0x1400023e          # b cpu_reset (0x8fc)
BRANCH = 0x14000002         # b 0x8
STUB = [                    # at 0x08, assembled with llvm-mc
    0x58000140,             # ldr  x0, 0x30 (slots pointer)
    0xd53800a1,             # mrs  x1, MPIDR_EL1
    0xd3482422,             # ubfx x2, x1, #8, #2   (cluster)
    0x92400823,             # and  x3, x1, #0x7     (core)
    0x8b020c62,             # add  x2, x3, x2, lsl #3
    0xf8227801,             # str  x1, [x0, x2, lsl #3]
    0xd5033f9f,             # dsb  sy
    0xd2800609,             # mov  x9, #0x30
    0x14000235,             # b    0x8fc (cpu_reset)
]
NSLOTS = 32

base = u.base
print(f"m1n1 base (RVBAR target) {base:#x}")

words = [p.read32(base + 4 * i) for i in range(0x80 // 4)]
if words[0] != ORIG0 or words[1] != ORIG4 or any(w != NOP for w in words[2:]):
    print("Unexpected reset vector contents:", [hex(w) for w in words[:4]])
    print("Not patching.")
    sys.exit(1)

slots = u.malloc(8 * NSLOTS)
for i in range(NSLOTS):
    p.write64(slots + 8 * i, 0)
p.dc_civac(slots, 8 * NSLOTS)

# m1n1 maps its own text read-only; write through the RW alias of RAM instead
installed = False
for region in (REGION_RW_EL0, REGION_RWX_EL0):
    alias = base | region
    try:
        for i, insn in enumerate(STUB):
            p.write32(alias + 0x8 + 4 * i, insn)
        p.write64(alias + 0x30, slots)
        p.write32(alias, BRANCH)
    except Exception as e:
        print(f"write via {alias:#x} failed: {e}")
        continue
    p.dc_civac(base, 0x80)
    p.ic_ialluis()
    check = [p.read32(base + 4 * i) for i in range(0x38 // 4)]
    want = [BRANCH, ORIG4] + STUB + [NOP, slots & 0xffffffff, slots >> 32]
    if check == want:
        print(f"Stub installed via {alias:#x}, slots at {slots:#x}.")
        installed = True
        break
    print(f"readback via {alias:#x} does not match: {[hex(x) for x in check[:4]]}")

if not installed:
    print("Could not install the stub. Not starting secondaries.")
    sys.exit(1)
print("Starting secondaries...")

p.smp_start_secondaries()

p.dc_civac(slots, 8 * NSLOTS)
print("\ncluster:core  MPIDR written by the core")
hit = 0
for cl in range(4):
    for core in range(8):
        v = p.read64(slots + 8 * (cl * 8 + core))
        if v:
            hit += 1
            print(f"  {cl}:{core}  {v:#x}")
print(f"\n{hit} secondary core(s) executed the stub at RVBAR.")
print("alive in m1n1:", [i for i in range(18) if p.smp_is_alive(i)])
