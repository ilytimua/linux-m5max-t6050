#!/usr/bin/env python3
"""Summarize the Apple Device Tree dumped by `ioreg -a -l -p IODeviceTree`.

Prints one line per node: path, compatible, MMIO ranges (reg), interrupts.
Usage: adt_summary.py adt.plist > adt_summary.tsv
"""
import plistlib
import struct
import sys

SKIP = {"IORegistryEntryChildren", "IORegistryEntryName", "IOObjectClass",
        "IOObjectRetainCount", "IORegistryEntryID", "IOServiceBusyState",
        "IOServiceState", "IOServiceBusyTime"}


def as_str(v):
    if isinstance(v, bytes):
        parts = [p.decode("ascii", "replace") for p in v.split(b"\0") if p]
        return ",".join(parts)
    return str(v)


def u32s(v):
    if not isinstance(v, bytes) or len(v) % 4:
        return []
    return list(struct.unpack("<%dI" % (len(v) // 4), v))


def walk(node, path, ranges, out):
    name = node.get("IORegistryEntryName", "?")
    path = f"{path}/{name}" if path else name
    compat = as_str(node.get("compatible", b""))
    reg = node.get("reg", b"")
    regs = []
    if isinstance(reg, bytes) and len(reg) % 16 == 0 and reg:
        # arm-io children use 2-cell address + 2-cell size
        for i in range(0, len(reg), 16):
            addr, size = struct.unpack("<QQ", reg[i:i + 16])
            regs.append(f"{addr + ranges:#x}+{size:#x}")
    irqs = u32s(node.get("interrupts", b""))
    out.append("\t".join([path, compat, " ".join(regs),
                          ",".join(hex(i) for i in irqs)]))
    child_base = ranges
    if name == "arm-io":
        r = node.get("ranges", b"")
        if isinstance(r, bytes) and len(r) >= 24:
            child_base = struct.unpack("<QQQ", r[:24])[1]
    for c in node.get("IORegistryEntryChildren", []):
        walk(c, path, child_base, out)


def main():
    root = plistlib.load(open(sys.argv[1], "rb"))
    out = ["path\tcompatible\treg\tinterrupts"]
    for c in root.get("IORegistryEntryChildren", []):
        walk(c, "", 0, out)
    print("\n".join(out))


if __name__ == "__main__":
    main()
