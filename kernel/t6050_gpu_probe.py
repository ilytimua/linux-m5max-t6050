#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Read-only GPU / ASC / PMGR hardware probe for t6050 (M5 Max).

Inspects /arm-io/sgx, /arm-io/gfx-asc, /arm-io/gfx1-asc, /arm-io/mapper-gfx-asc,
/arm-io/sapt, and GPU-related /chosen/carveout-memory-map entries from the live
ADT, reads PMGR power-state registers for the GPU domains without writing to
hardware, and only reads ASC / SGX MMIO registers if their PMGR domains are
already powered on.
"""
import pathlib
import struct
import sys

sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))

from m1n1.hw.asc import R_CPU_CONTROL, R_CPU_STATUS, R_MBOX_CTRL
from m1n1.hw.pmgr import R_PSTATE
from m1n1.setup import *

EXPECTED_REGS = {
    "/arm-io/sgx": [(0x2300000000, 0x3FDC000), (0x2300D00000, 0x177000)],
    "/arm-io/gfx-asc": [(0x2302600000, 0x88000), (0x2302050000, 0x8)],
    "/arm-io/gfx1-asc": [(0x2302E00000, 0x88000), (0x2302850000, 0x60000)],
}

EXPECTED_POWER_GATES = {
    "/arm-io/sgx": [0x268, 0x267],
    "/arm-io/gfx-asc": [0x266],
    "/arm-io/gfx1-asc": [0x291],
}

# Offsets from AsahiLinux drivers/gpu/drm/asahi/regs.rs (G13/G14/G14X; unverified on G17/t6050)
SGX_ID_REGS = [
    ("ID_VERSION", 0xD04000),
    ("ID_UNK08", 0xD04008),
    ("ID_COUNTS_1", 0xD04010),
    ("ID_COUNTS_2", 0xD04014),
    ("ID_UNK18", 0xD04018),
    ("ID_CLUSTERS", 0xD0401C),
    ("CORE_MASK_0 (G13/G14G)", 0xD01500),
    ("CORE_MASK_1 (G13/G14G)", 0xD01514),
    ("CORE_MASKS_G14X[0]", 0xE01500),
    ("CORE_MASKS_G14X[1]", 0xE01504),
    ("CORE_MASKS_G14X[2]", 0xE01508),
]

# Read-only ASC status/control registers from m1n1/hw/asc.py (avoid OUTBOX0/1 which pop FIFO)
ASC_READ_REGS = [
    ("CPU_CONTROL", 0x0044, R_CPU_CONTROL),
    ("CPU_STATUS", 0x0048, R_CPU_STATUS),
    ("INBOX_CTRL", 0x8110, R_MBOX_CTRL),
    ("OUTBOX_CTRL", 0x8114, R_MBOX_CTRL),
]


def safe_read32(addr):
    try:
        return p.read32(addr), None
    except Exception as e:
        return None, str(e)


def fmt_prop(val):
    if isinstance(val, (bytes, bytearray)):
        if len(val) == 4:
            return f"{struct.unpack('<I', val)[0]:#x}"
        if len(val) == 8:
            return f"{struct.unpack('<Q', val)[0]:#x}"
        return f"<{len(val)} bytes>"
    if isinstance(val, list):
        return "[" + ", ".join(hex(x) if isinstance(x, int) else str(x) for x in val) + "]"
    return repr(val)


def build_pmgr_map(adt_root):
    pmgr = adt_root[adt_root._pmgr_path]
    by_id = {}
    for dev in pmgr.devices:
        did = adt_root.pmgr_dev_get_id(dev)
        parents = [x for x in adt_root.pmgr_dev_get_parents(dev) if x]
        is_virt = bool(dev.flags.no_ps)
        addr = None if is_virt else adt_root.pmgr_dev_get_addr(dev)
        by_id[did] = (dev.name, is_virt, parents, addr)
    return by_id


def check_domain_chain(by_id, root_id, seen_reads):
    """Read PS state for root_id and all parents without writing. Return True if all real PS domains are active."""
    all_on = True
    visited = set()

    def walk(did, indent=0):
        nonlocal all_on
        if did == 0:
            return
        if did not in by_id:
            print(f"{'  ' * indent}- {did:#x}: NOT FOUND in pmgr/devices")
            all_on = False
            return
        name, is_virt, parents, addr = by_id[did]
        prefix = "  " * indent
        if is_virt:
            print(f"{prefix}- {did:#05x} {name:16s} VIRTUAL (no PS reg)")
        else:
            if addr not in seen_reads:
                seen_reads[addr] = safe_read32(addr)
            val, err = seen_reads[addr]
            if err is not None:
                print(f"{prefix}- {did:#05x} {name:16s} @ {addr:#x}: READ ERROR ({err})")
                all_on = False
            else:
                ps = R_PSTATE(val)
                state_ok = (ps.ACTUAL != 0) and (not ps.RESET) and (not ps.DEV_DISABLE)
                if not state_ok:
                    all_on = False
                print(
                    f"{prefix}- {did:#05x} {name:16s} @ {addr:#x}: raw={val:#010x} "
                    f"desired={ps.DESIRED:#x} actual={ps.ACTUAL:#x} "
                    f"reset={int(ps.RESET)} dis={int(ps.DEV_DISABLE)} "
                    f"parent_miss={int(ps.PARENT_MISSING)}"
                )
        if did in visited:
            return
        visited.add(did)
        for pid in parents:
            walk(pid, indent + 1)

    walk(root_id)
    return all_on


def dump_adt_gpu():
    print("=== 1. ADT GPU nodes ===")
    paths = [
        "/arm-io/sgx",
        "/arm-io/gfx-asc",
        "/arm-io/gfx-asc/iop-gfx-nub",
        "/arm-io/gfx1-asc",
        "/arm-io/gfx1-asc/iop-gfx1-nub",
        "/arm-io/mapper-gfx-asc",
        "/arm-io/sapt",
    ]
    regs_out = {}
    pgates_out = {}

    for path in paths:
        try:
            node = u.adt[path]
        except Exception as e:
            print(f"\n[{path}] MISSING: {e}")
            continue

        print(f"\n[{path}]")
        if hasattr(node, "compatible"):
            print(f"  compatible: {node.compatible}")
        if hasattr(node, "role"):
            print(f"  role: {fmt_prop(node.role)}")
        if hasattr(node, "firmware_name"):
            print(f"  firmware-name: {fmt_prop(node.firmware_name)}")
        if hasattr(node, "pre_loaded"):
            print(f"  pre-loaded: {fmt_prop(node.pre_loaded)}")

        if "reg" in node._properties:
            regs = []
            for idx in range(len(node.reg)):
                addr, sz = node.get_reg(idx)
                regs.append((addr, sz))
                print(f"  reg[{idx}]: {addr:#x} size={sz:#x}")
            regs_out[path] = regs
            if path in EXPECTED_REGS and regs != EXPECTED_REGS[path]:
                print(f"  WARNING: reg mismatch vs expected {[ (hex(a), hex(s)) for a, s in EXPECTED_REGS[path] ]}")

        if "power-gates" in node._properties:
            pg = list(node.power_gates)
            pgates_out[path] = pg
            print(f"  power-gates: {[hex(x) for x in pg]}")
            if path in EXPECTED_POWER_GATES and pg != EXPECTED_POWER_GATES[path]:
                print(f"  WARNING: power-gates mismatch vs expected {[hex(x) for x in EXPECTED_POWER_GATES[path]]}")

        if "interrupts" in node._properties:
            ints = [struct.unpack_from("<I", node.interrupts, i)[0] for i in range(0, len(node.interrupts), 4)]
            print(f"  interrupts: {[hex(x) for x in ints]}")

        if "segment-ranges" in node._properties:
            raw = node.segment_ranges
            names = getattr(node, "segment_names", b"").rstrip(b"\0").decode(errors="replace")
            print(f"  segment-names: {names!r}")
            for i in range(0, len(raw), 32):
                phys, iova, remap, sz, fl = struct.unpack_from("<QQQII", raw, i)
                print(f"  segment[{i // 32}]: phys={phys:#x} iova={iova:#x} remap={remap:#x} size={sz:#x} flags={fl:#x}")

        for prop in (
            "gfx-handoff-base",
            "gfx-handoff-size",
            "gfx-shared-l2-region-base",
            "gfx-shared-l2-region-size",
            "gfx-shared-region-base",
            "gfx-shared-region-size",
            "gpu-region-base",
            "gpu-region-size",
            "gfx-data-base",
            "gfx-data-size",
            "gfx1-data-base",
            "gfx1-data-size",
            "rtkit-private-vm-region-base",
            "rtkit-private-vm-region-size",
            "agx-address-space-mgmt-mode",
            "gptbat-ready",
            "ttbat-phys-addr-base",
            "perf-state-count",
            "perf-state-table-count",
            "table-address",
            "n-entries",
            "policy",
        ):
            if prop in node._properties:
                print(f"  {prop}: {fmt_prop(node._properties[prop])}")

    return regs_out, pgates_out


def dump_pmgr_and_mmio(regs_out, pgates_out):
    print("\n=== 2. PMGR power domain states (read-only) ===")
    by_id = build_pmgr_map(u.adt)
    seen_reads = {}

    all_ids = []
    for path in ("/arm-io/gfx-asc", "/arm-io/gfx1-asc", "/arm-io/sgx"):
        for pid in pgates_out.get(path, EXPECTED_POWER_GATES.get(path, [])):
            if pid not in all_ids:
                all_ids.append(pid)

    domain_on = {}
    for pid in all_ids:
        print(f"\nDomain {pid:#x}:")
        domain_on[pid] = check_domain_chain(by_id, pid, seen_reads)

    print("\n=== 3. GFX ASC / GFX1 ASC registers (single 32-bit reads, only if domain ON) ===")
    for path, pg_id in (("/arm-io/gfx-asc", 0x266), ("/arm-io/gfx1-asc", 0x291)):
        pgs = pgates_out.get(path, [pg_id])
        asc_on = all(domain_on.get(x, False) for x in pgs)
        regs = regs_out.get(path, [])
        if not regs:
            print(f"\n[{path}] skipped (no reg[0])")
            continue
        base = regs[0][0]
        if not asc_on:
            print(f"\n[{path}] @ {base:#x}: SKIPPED (PMGR domain { [hex(x) for x in pgs] } is OFF)")
            continue
        print(f"\n[{path}] @ {base:#x} (PMGR ON; mailbox at +0x8000 is assumed):")
        for name, off, reg_cls in ASC_READ_REGS:
            val, err = safe_read32(base + off)
            if err is not None:
                print(f"  {name:12s} (+{off:#06x}): ERROR ({err})")
            else:
                print(f"  {name:12s} (+{off:#06x}): {val:#010x} ({reg_cls(val)})")

    print("\n=== 4. SGX ID registers (only if SGX domains ON; t602x/G14 offsets, unverified on G17/t6050) ===")
    sgx_pgs = pgates_out.get("/arm-io/sgx", [0x268, 0x267])
    sgx_on = all(domain_on.get(x, False) for x in sgx_pgs)
    sgx_regs = regs_out.get("/arm-io/sgx", [])
    if not sgx_regs:
        print("  skipped (no /arm-io/sgx reg[0])")
    elif not sgx_on:
        print(f"  SKIPPED (PMGR domains {[hex(x) for x in sgx_pgs]} are not all ON)")
    else:
        base = sgx_regs[0][0]
        print(f"  SGX reg[0] @ {base:#x} (t602x offsets, unverified on t6050):")
        for name, off in SGX_ID_REGS:
            val, err = safe_read32(base + off)
            if err is not None:
                print(f"    {name:24s} (+{off:#08x}): ERROR ({err})")
            else:
                print(f"    {name:24s} (+{off:#08x}): {val:#010x}")


def dump_carveouts(regs_out):
    print("\n=== 5. /chosen/carveout-memory-map GPU-related regions ===")
    try:
        cm = u.adt["/chosen/carveout-memory-map"]
        sgx = u.adt["/arm-io/sgx"]
        sapt = u.adt["/arm-io/sapt"]
    except Exception as e:
        print(f"  ERROR accessing carveout-memory-map/sgx/sapt: {e}")
        return

    known_addrs = {}
    for prop in (
        "gfx-handoff-base",
        "gfx-shared-l2-region-base",
        "gfx-shared-region-base",
        "gpu-region-base",
        "gfx-data-base",
        "gfx1-data-base",
    ):
        if prop in sgx._properties:
            val = struct.unpack("<Q", sgx._properties[prop])[0] if isinstance(sgx._properties[prop], (bytes, bytearray)) else sgx._properties[prop]
            known_addrs[val] = prop
    if "table-address" in sapt._properties:
        val = struct.unpack("<Q", sapt._properties["table-address"])[0] if isinstance(sapt._properties["table-address"], (bytes, bytearray)) else sapt._properties["table-address"]
        known_addrs[val] = "sapt.table-address"

    for k, v in sorted(cm._properties.items()):
        if not k.startswith("region-id-") or not isinstance(v, (bytes, bytearray)) or len(v) != 16:
            continue
        rid = k[len("region-id-"):]
        addr, sz = struct.unpack("<QQ", v)
        name_prop = cm._properties.get(f"region-name-id-{rid}", b"")
        rname = name_prop.rstrip(b"\0").decode(errors="replace") if isinstance(name_prop, (bytes, bytearray)) else str(name_prop)
        match = known_addrs.get(addr, "")
        if match or any(w in rname.lower() for w in ("gfx", "gpu", "sgx", "uat", "sapt")):
            print(f"  region-id-{rid:>3s}: addr={addr:#014x} size={sz:#010x} name={rname!r} match={match}")


def main():
    regs_out, pgates_out = dump_adt_gpu()
    dump_pmgr_and_mmio(regs_out, pgates_out)
    dump_carveouts(regs_out)


main()
