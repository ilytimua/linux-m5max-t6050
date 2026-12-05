#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Helpers for reading the G17 GFX firmware disassembly (work/fw/gfx-fw.dis, not in git).

Make the disassembly first (LLVM from BacktoMacos/tools):
  llvm-objcopy -I binary -O elf64-littleaarch64 \
      --rename-section .data=.text,alloc,load,readonly,code gfx-fw.bin gfx-fw.o
  llvm-objdump -d --no-show-raw-insn --adjust-vma=0xfffffc0000000000 gfx-fw.o > gfx-fw.dis

Use: python3 -I -c 'import sys; sys.path.insert(0, "work/tools"); from fwlib import *; show(0x126e0, 0x12790)'
Addresses are offsets from the firmware base 0xfffffc0000000000.
"""
import os
import pickle
import re

HERE = os.path.dirname(os.path.abspath(__file__))
FW_DIR = os.path.join(HERE, "..", "fw")
DIS = os.path.join(FW_DIR, "gfx-fw.dis")
CACHE = os.path.join(FW_DIR, "gfx-fw.dis.pkl")

if os.path.exists(CACHE) and os.path.getmtime(CACHE) >= os.path.getmtime(DIS):
    with open(CACHE, "rb") as f:
        ad, ins = pickle.load(f)
else:
    ad, ins = [], []
    with open(DIS) as f:
        for line in f:
            m = re.match(r"fffffc0000([0-9a-f]+):\s+(.*)", line)
            if m:
                ad.append(int(m.group(1), 16))
                ins.append(m.group(2).replace("<_binary_gfx_fw_bin_start+", "<").replace("\t", " ").strip())
    with open(CACHE, "wb") as f:
        pickle.dump((ad, ins), f)
idx = {a: i for i, a in enumerate(ad)}


def fstart_i(i):
    """Index of the function start (nearest pacibsp at or before i)."""
    while i > 0 and not ins[i].startswith("pacibsp"):
        i -= 1
    return i


def fstart(a):
    return ad[fstart_i(idx[a])]


def fend_i(i):
    i += 1
    while i < len(ins) and not ins[i].startswith("pacibsp"):
        i += 1
    return i


def callers(t):
    """Addresses of direct bl/b to offset t."""
    out = []
    for a, s in zip(ad, ins):
        if re.match(r"bl? 0x", s) and int(s.split()[1], 16) & 0xFFFFFF == t:
            out.append(a)
    return out


def branches_to(t, lo=None, hi=None):
    """Addresses of any branch (b, b.cond, cbz, tbz, ...) to offset t, optionally within [lo, hi)."""
    key = f"0xfffffc{t:010x}"
    i0 = idx[lo] if lo is not None else 0
    i1 = idx[hi] if hi is not None else len(ins)
    return [ad[k] for k in range(i0, i1) if key in ins[k] and not ins[k].startswith(("adrp", "bl "))]


def show(a, b):
    for k in range(idx[a], idx[b] + 1):
        print(f"{ad[k]:05x}: {ins[k]}")
