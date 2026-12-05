#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Diagnose secondary CPU start on t6050.

For every CPU in the ADT: print reg / cluster / cpu-impl-reg and the locked
RVBAR value next to m1n1's own vector base, then ask m1n1 to start the
secondaries and report which ones came alive and their MPIDR.
"""
import sys, pathlib
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))

from m1n1.setup import *

RVBAR_LOCK = 1 << 0
RVBAR_ADDR = ((1 << 48) - 1) & ~((1 << 12) - 1)

vectors = u.base + 0x10000  # _vectors_start offset in this m1n1 build
print(f"m1n1 base {u.base:#x}, _vectors_start {vectors:#x}")

cpus = []
for node in u.adt["/cpus"]:
    if not node.name.startswith("cpu"):
        continue
    cpu_id = getattr(node, "cpu_id", None)
    impl = node.cpu_impl_reg[0]
    cpus.append((cpu_id, node, impl))
cpus.sort(key=lambda c: c[0])

print("\nid  reg    type cluster core  impl_reg        RVBAR             lock  match")
for cpu_id, node, impl in cpus:
    try:
        rvbar = p.read64(impl)
        rv = f"{rvbar:#018x}"
        lock = "yes" if rvbar & RVBAR_LOCK else "no"
        match = "yes" if (rvbar & RVBAR_ADDR) == vectors else "NO"
    except Exception as e:
        rv, lock, match = f"read failed ({e})", "?", "?"
    print(f"{cpu_id:2d}  {node.reg:#06x} {node.cluster_type:>4} {node.cluster_id:7d} "
          f"{node.cluster_core_id:4d}  {impl:#014x}  {rv}  {lock:4}  {match}")

print("\nStarting secondaries (see TTY lines above for per-core result)...")
p.smp_start_secondaries()

print("\nid  alive  MPIDR")
for cpu_id, node, impl in cpus:
    alive = p.smp_is_alive(cpu_id)
    mpidr = ""
    if alive:
        try:
            mpidr = f"{u.mrs(MPIDR_EL1, call=lambda addr, *a: p.smp_call_sync(cpu_id, addr & ~REGION_RX_EL1, *a)):#x}"
        except Exception as e:
            mpidr = f"(read failed: {e})"
    elif cpu_id == 0:
        mpidr = f"{u.mrs(MPIDR_EL1):#x} (boot CPU)"
    print(f"{cpu_id:2d}  {'yes' if alive else 'no ':5}  {mpidr}")
