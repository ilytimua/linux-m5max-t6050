#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run one Metal compute kernel through the macOS driver (work/agx-macos/oracle.m) and return the program
the GPU actually ran: the driver-linked prolog plus the compiled body, as the CDM record points at it.

Black-box decoding aid (docs/t6050/gpu-isa.md). Apple driver output: cached in work/g17x-isa/corpus/
(git-ignored), never published. Build the oracle with:
    clang -fobjc-arc -framework Metal -framework Foundation work/agx-macos/oracle.m -o work/g17x-isa/bin/oracle
"""
import glob
import hashlib
import os
import shutil
import struct
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "corpus")
ORACLE = os.path.join(HERE, "bin", "oracle")
PAGE = 0x4000
PRELUDE = "#include <metal_stdlib>\nusing namespace metal;\n"


def _regions(path):
    out = []
    for f in sorted(glob.glob(os.path.join(path, "r*.bin"))):
        out.append((int(os.path.basename(f)[1:].split("-")[0], 16), open(f, "rb").read()))
    return out


def _find_program(regions):
    """(GPU VA, region bytes, offset) of the shader the dispatch's CDM record points at."""
    for _base, d in regions:
        for o in range(0, len(d) - 0x30, 4):
            if struct.unpack_from("<I", d, o + 0x2C)[0] == 0x40000000 and d[o + 0x0F] >> 4 == 4 \
                    and struct.unpack_from("<I", d, o + 0x10)[0]:
                q = struct.unpack_from("<Q", d, o + 8)[0]
                va = ((q & 0xFFFFFFFF) << 6) | (((q >> 32) & 0xFFFF) << 40)
                return va
    raise RuntimeError("no CDM record")


def run_kernel(src, func="k", nbuf=3, threads=64, prelude=True, keep=False):
    """Return (program bytes up to the next 0xC0 copy, GPU VA, oracle stdout)."""
    if prelude:
        src = PRELUDE + src
    os.makedirs(CACHE, exist_ok=True)
    key = "rt-" + hashlib.sha256(f"{func}/{nbuf}/{threads}/{src}".encode()).hexdigest()[:20]
    out = os.path.join(CACHE, key + ".prog")
    if not os.path.exists(out):
        msrc = os.path.join(CACHE, key + ".metal")
        ddir = os.path.join(CACHE, key + ".dump")
        open(msrc, "w").write(src)
        shutil.rmtree(ddir, ignore_errors=True)
        r = subprocess.run([ORACLE, msrc, func, str(nbuf), str(threads), ddir], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("oracle failed:\n" + r.stdout + r.stderr)
        regions = _regions(ddir)
        va = _find_program(regions)
        prog = None
        for _base, d in regions:
            o = va & (PAGE - 1)
            # the shader page: same page offset, holding a program that starts like every compiled one
            if o + 0xC0 <= len(d) and d[o] in (0x2C,) and d[o + 1] & 0x80:
                prog = d[o:o + 0xC0 * 4]
                break
        if prog is None:
            raise RuntimeError(f"program at {va:#x} not found")
        with open(out, "wb") as f:
            f.write(struct.pack("<Q", va) + prog)
        open(out + ".txt", "w").write(r.stdout)
        if not keep:
            shutil.rmtree(ddir, ignore_errors=True)
    d = open(out, "rb").read()
    return d[8:], struct.unpack_from("<Q", d, 0)[0], open(out + ".txt").read()
