#!/usr/bin/env python3
"""Find the CDM record and the shader record (0x2C-led, at the CDM's shader VA page offset) in each
oracle dump directory and print them as 8-byte groups. Local only (Apple compiler output)."""
import glob, os, struct, sys
def u32(d, o): return struct.unpack_from("<I", d, o)[0]
def u64(d, o): return struct.unpack_from("<Q", d, o)[0]
def regions(p):
    return [(int(os.path.basename(f)[1:].split("-")[0], 16), open(f, "rb").read()) for f in sorted(glob.glob(os.path.join(p, "r*.bin")))]
def find(p):
    regs = regions(p)
    cdm = None
    for base, d in regs:
        for o in range(0, len(d) - 0x30, 4):
            if u32(d, o + 0x2C) == 0x40000000 and u32(d, o + 0xC) >> 28 == 4 and u32(d, o + 0x10):
                cdm = d[o:o + 0x30]; break
        if cdm: break
    q = u64(cdm, 8); sva = ((q & 0xFFFFFFFF) << 6) | (((q >> 32) & 0xFFFF) << 40)
    off = sva & 0x3FFF
    for base, d in regs:
        if off < len(d) and d[off] == 0x2C and d[off + 2] == 0x02:
            end = off + 0x200
            rec = d[off:end]
            # trim trailing zeros
            n = len(rec.rstrip(b"\0"))
            return cdm, sva, rec[:max(n, 0x10)]
    return cdm, sva, None
for p in sorted(sys.argv[1:]):
    cdm, sva, rec = find(p)
    tg = struct.unpack_from("<3I", cdm, 0x1C)
    print(f"== {os.path.basename(p)}: shader VA {sva:#x}, CDM tg {tg}, record {len(rec) if rec else 0:#x} bytes")
    if rec:
        for o in range(0, len(rec), 16):
            print(f"  +{o:03x}: " + " ".join(rec[i:i + 2].hex() for i in range(o, min(o + 16, len(rec)), 2)))
