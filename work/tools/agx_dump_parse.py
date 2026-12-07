#!/usr/bin/env python3
"""Turn the output of agx-initdata-dump.d into binary files.
Usage: agx_dump_parse.py DUMP.txt OUTDIR
Writes OUTDIR/<name>.bin for every BEGIN <name> <hexsize> ... END block and prints the header lines.
Pieces named <name>@<hexoff> (agx-compute-capture v3) are put together into <name>.bin, unread
holes zero-filled, and the read ranges are printed: they show how far each object was readable."""
import os
import re
import sys

src, outdir = sys.argv[1], sys.argv[2]
os.makedirs(outdir, exist_ok=True)
pieces = {}
HEX = re.compile(r"^\s*([0-9a-f]+):((?: [0-9a-f]{2}){1,16})")
cur = None
for line in open(src, errors="replace"):
    line = line.rstrip("\n")
    if line.startswith("BEGIN "):
        _, name, size = line.split()
        cur = (name, int(size, 16), bytearray())
        continue
    if line == "END" and cur:
        name, size, data = cur
        if "@" in name and len(data) == size:
            base, off = name.split("@")
            pieces.setdefault(base, {})[int(off, 16)] = bytes(data)
            cur = None
            continue
        ok = "ok" if len(data) == size else f"SIZE MISMATCH (got {len(data):#x})"
        open(os.path.join(outdir, name + ".bin"), "wb").write(data)
        print(f"{name}: {size:#x} bytes {ok}")
        cur = None
        continue
    if cur:
        m = HEX.match(line)
        if m:
            off = int(m.group(1), 16)
            if off != len(cur[2]):
                print(f"{cur[0]}: gap at {off:#x} (have {len(cur[2]):#x})")
            cur[2].extend(bytes.fromhex(m.group(2).replace(" ", "")))
        continue
    if line.strip():
        print(line)

for base, got in pieces.items():
    end = max(o + len(d) for o, d in got.items())
    buf = bytearray(end)
    for o, d in got.items():
        buf[o:o + len(d)] = d
    open(os.path.join(outdir, base + ".bin"), "wb").write(buf)
    runs, start, prev = [], None, None
    for o in sorted(got):
        if start is None or o != prev:
            if start is not None:
                runs.append((start, prev))
            start = o
        prev = o + len(got[o])
    runs.append((start, prev))
    print(f"{base}: {len(got)} piece(s), read " + ", ".join(f"{a:#x}-{b:#x}" for a, b in runs))
