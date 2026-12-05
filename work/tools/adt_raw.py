#!/usr/bin/env python3
"""Parse a binary Apple device tree (ADT) and print nodes as path / prop = hex.

Usage: adt_raw.py FILE [PATH-PREFIX ...]
Node: u32 nprops, u32 nchildren, props, children.
Prop: name[32], u32 size (bit 31 = placeholder flag), value padded to 4 bytes.
"""
import struct
import sys


def parse(buf, off, path, out):
    nprops, nchildren = struct.unpack_from("<II", buf, off)
    off += 8
    props = {}
    for _ in range(nprops):
        name = buf[off:off + 32].split(b"\0", 1)[0].decode("latin-1")
        size = struct.unpack_from("<I", buf, off + 32)[0] & 0x7FFFFFFF
        props[name] = buf[off + 36:off + 36 + size]
        off += 36 + ((size + 3) & ~3)
    name = props.get("name", b"").split(b"\0", 1)[0].decode("latin-1")
    me = path + "/" + name if path else "/" if name == "device-tree" else name
    if me == "/":
        me = ""
    out[me or "/"] = props
    for _ in range(nchildren):
        off = parse(buf, off, me, out)
    return off


def show(v):
    if v and all(32 <= c < 127 for c in v.rstrip(b"\0")) and v.rstrip(b"\0"):
        return '"%s"' % v.rstrip(b"\0").decode()
    return "<" + v.hex() + ">"


def main():
    buf = open(sys.argv[1], "rb").read()
    out = {}
    parse(buf, 0, "", out)
    prefixes = sys.argv[2:] or [""]
    for path in sorted(out):
        if not any(path.startswith(p) for p in prefixes):
            continue
        for k in sorted(out[path]):
            print("%s %s = %s" % (path, k, show(out[path][k])))


if __name__ == "__main__":
    main()
