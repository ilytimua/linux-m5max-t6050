#!/usr/bin/env python3
"""Lay out what the macOS driver builds for N compute encoders in one command buffer (add64 --encoders N).

Usage: agx_multi_parse.py DIR [DIR...]
  DIR = add64 --scan DIR --manifest DIR/manifest.txt output (r<cpu>-<size>.bin GPU-tagged regions).
Prints, per capture: shader copies (first 8 bytes of each 0xC0-stride copy), CDM records (words around each
dispatch-size triple), and where each encoder's (a, b, out) VA triple sits (resource records).
Captures and output are local only (values from this machine): never commit or publish them.
"""
import glob
import os
import struct
import sys

SHADER_MAGIC = bytes.fromhex("2ca00200")


def regions(d):
    out = []
    for f in sorted(glob.glob(os.path.join(d, "r*.bin"))):
        base = int(os.path.basename(f)[1:].split("-")[0], 16)
        out.append((base, open(f, "rb").read()))
    return out


def manifest(d):
    rows = []
    for line in open(os.path.join(d, "manifest.txt")):
        k, a, b, o = line.split()
        rows.append((int(k), int(a, 16), int(b, 16), int(o, 16)))
    return rows


def find_all(data, needle, step=1):
    i = data.find(needle)
    while i >= 0:
        if i % step == 0:
            yield i
        i = data.find(needle, i + 1)


def main():
    for d in sys.argv[1:]:
        regs, man = regions(d), manifest(d)
        n = len(man)
        print(f"=== {d}: {n} encoder(s), {len(regs)} regions")
        # shader copies
        for base, data in regs:
            hits = list(find_all(data, SHADER_MAGIC, 4))
            if not hits:
                continue
            print(f"  shader region {base:#x}: {len(hits)} copies at " + " ".join(f"+{h:#x}" for h in hits[:6])
                  + (" ..." if len(hits) > 6 else ""))
            for h in hits[:n + 2]:
                print(f"    +{h:#06x}: {data[h:h + 8].hex()}  (+0x40: {data[h + 0x40:h + 0x44].hex()} +0x68: {data[h + 0x68:h + 0x6c].hex()})")
        # CDM records: look for the (64, 1, 1) threads-per-group triple
        trip = struct.pack("<3I", 64, 1, 1)
        for base, data in regs:
            hits = [h for h in find_all(data, trip, 4)]
            if not hits or len(hits) > 4 * n + 8:
                continue
            print(f"  CDM-like region {base:#x}: {len(hits)} triple(s)")
            for h in hits[:n + 2]:
                s = max(0, h - 0x1c)
                words = struct.unpack_from(f"<{(min(len(data), h + 0x18) - s) // 4}I", data, s)
                print(f"    +{s:#06x}: " + " ".join(f"{w:08x}" for w in words))
        # resource records: where each encoder's (a, b, out) appears
        locs = []
        for k, a, b, o in man:
            pat = struct.pack("<3Q", a, b, o)
            where = [(base, h) for base, data in regs for h in find_all(data, pat, 8)]
            locs.append((k, where))
        print("  resource triples (a, b, out):")
        prev = None
        for k, where in locs[:n]:
            desc = ", ".join(f"{base:#x}+{h:#x}" for base, h in where) or "not found"
            delta = ""
            if where and prev:
                if where[0][0] == prev[0]:
                    delta = f"  (+{where[0][1] - prev[1]:#x} from previous)"
            print(f"    k={k:2}: {desc}{delta}")
            prev = where[0] if where else None
        # the 0x20-stride record containing triple 0: dump the bytes around it
        if locs and locs[0][1]:
            base, h = locs[0][1][0]
            data = dict(regs)[base]
            s = max(0, h - 0x40)
            print(f"  around triple 0 ({base:#x}+{h:#x}), from +{s:#x}:")
            for o in range(s, min(len(data), h + 0x20 * min(n, 4) + 0x20), 0x20):
                print(f"    +{o:#06x}: {data[o:o + 0x20].hex()}")


if __name__ == "__main__":
    main()
