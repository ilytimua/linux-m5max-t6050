#!/usr/bin/env python3
"""Print all properties of ADT nodes whose path ends with the given suffix.

Usage: adt_node.py adt.plist <path-suffix> [...]
Example: adt_node.py adt.plist /chosen /cpus/cpu0 /arm-io/aic
"""
import plistlib
import sys


def fmt(v):
    if isinstance(v, bytes):
        s = v.rstrip(b"\0")
        if s and all(32 <= c < 127 or c == 0 for c in s):
            return repr(s.replace(b"\0", b"|").decode())
        return v.hex() if len(v) <= 64 else v[:64].hex() + f"... ({len(v)} bytes)"
    if isinstance(v, (list, dict)):
        return f"<{type(v).__name__} {len(v)}>"
    return repr(v)


def walk(node, path, wanted):
    name = node.get("IORegistryEntryName", "?")
    path = f"{path}/{name}"
    if any(path.endswith(w) for w in wanted):
        print(f"== {path}")
        for k in sorted(node):
            if k != "IORegistryEntryChildren":
                print(f"  {k} = {fmt(node[k])}")
    for c in node.get("IORegistryEntryChildren", []):
        walk(c, path, wanted)


root = plistlib.load(open(sys.argv[1], "rb"))
for c in root.get("IORegistryEntryChildren", []):
    walk(c, "", sys.argv[2:])
