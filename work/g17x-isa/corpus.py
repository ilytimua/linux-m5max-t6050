#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compile Metal compute kernels with the local macOS compiler and return the G17X machine code.

Black-box decoding aid for the G17X instruction set (docs/t6050/gpu-isa.md). It uses the compile and
archive-extract tools of Dougall Johnson's applegpu (BSD-3-Clause), built into work/g17x-isa/bin:

    make -C work/ext/applegpu/compiler_explorer_tools && cp work/ext/applegpu/compiler_explorer_tools/metal-{compile-tool,archive-extractor} work/g17x-isa/bin/

Compiler output is Apple's: it is cached in work/g17x-isa/corpus/ (git-ignored) and never published.

    from corpus import compile_kernel
    k = compile_kernel(src)      # -> Kernel(main=bytes, const=bytes, symbols=dict)
"""
import hashlib
import os
import struct
import subprocess
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, "bin")
CACHE = os.path.join(HERE, "corpus")

Kernel = namedtuple("Kernel", "main const text symbols")

PRELUDE = "#include <metal_stdlib>\nusing namespace metal;\n"


def _macho_text(d):
    """(__text bytes, {symbol: offset in __text}) of the AGX Mach-O the extractor returns."""
    if struct.unpack_from("<I", d, 0)[0] != 0xFEEDFACF:
        raise ValueError("not a Mach-O")
    ncmds = struct.unpack_from("<I", d, 16)[0]
    off, text, text_addr, syms = 32, None, 0, {}
    for _ in range(ncmds):
        cmd, cs = struct.unpack_from("<II", d, off)
        if cmd == 0x19:
            nsect = struct.unpack_from("<I", d, off + 64)[0]
            for j in range(nsect):
                so = off + 72 + j * 80
                if d[so:so + 16].rstrip(b"\0") == b"__text":
                    text_addr, size, fo = struct.unpack_from("<QQI", d, so + 32)
                    text = d[fo:fo + size]
        elif cmd == 2:
            symoff, nsyms, stroff, _ = struct.unpack_from("<IIII", d, off + 8)
            for k in range(nsyms):
                nx, _ty, _se, _de, val = struct.unpack_from("<IBBHQ", d, symoff + 16 * k)
                name = d[stroff + nx:d.index(b"\0", stroff + nx)].decode()
                syms[name] = val - text_addr
        off += cs
    if text is None:
        raise ValueError("no __text")
    return text, syms


def compile_kernel(src, prelude=True):
    """Compile one kernel (the source's only kernel function) and return its code."""
    if prelude:
        src = PRELUDE + src
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.sha256(src.encode()).hexdigest()[:20]
    out = os.path.join(CACHE, key + ".macho")
    if not os.path.exists(out):
        msrc = os.path.join(CACHE, key + ".metal")
        arc = os.path.join(CACHE, key + ".arc")
        with open(msrc, "w") as f:
            f.write(src)
        r = subprocess.run([os.path.join(BIN, "metal-compile-tool"), "-o", arc, msrc], capture_output=True, text=True)
        if r.returncode or not os.path.exists(arc):
            raise RuntimeError("compile failed:\n" + r.stdout + r.stderr)
        d = subprocess.run([os.path.join(BIN, "metal-archive-extractor"), "--extract-compute", "-", arc],
                           capture_output=True).stdout
        with open(out, "wb") as f:
            f.write(d)
    d = open(out, "rb").read()
    text, syms = _macho_text(d)
    m = syms.get("_agc.main")
    if m is None:
        raise ValueError("no _agc.main")
    c = syms.get("_agc.main.constant_program")
    ends = sorted(v for v in syms.values()) + [len(text)]
    def span(start):
        end = min(e for e in ends if e > start)
        return text[start:end]
    main = span(m).rstrip(b"\0")
    const = span(c).rstrip(b"\0") if c is not None else b""
    return Kernel(main, const, text, syms)


if __name__ == "__main__":
    import sys
    k = compile_kernel(open(sys.argv[1]).read(), prelude=False)
    print("main ", k.main.hex())
    print("const", k.const.hex())
