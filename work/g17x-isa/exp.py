# SPDX-License-Identifier: MIT
"""Vary one parameter of a Metal kernel and report how the compiled bytes change.

    from exp import vary
    vary("kernel void k(device uint *o [[buffer(0)]], uint i [[thread_position_in_grid]]) { o[i] = i + %du; }",
         range(64))

Strips the bytes common to all samples at both ends, groups the middles by length and, for each group,
maps parameter bits onto instruction bits (bitmap.fields).
"""
import os
from collections import defaultdict

from bitmap import fields, bitmap
from corpus import compile_kernel


def _common_prefix(bs):
    n = min(len(b) for b in bs)
    i = 0
    while i < n and all(b[i] == bs[0][i] for b in bs):
        i += 1
    return i


def samples(template, values, part="main"):
    return [(v, getattr(compile_kernel(template % v), part)) for v in values]


def vary(template, values, part="main", pbits=32, show_bytes=4, quiet=False):
    s = samples(template, values, part)
    bs = [b for _, b in s]
    pre = _common_prefix(bs)
    suf = _common_prefix([b[::-1] for b in bs])
    if not quiet:
        print(f"prefix {bs[0][:pre].hex(' ')} | suffix {bs[0][len(bs[0]) - suf:].hex(' ') if suf else ''}")
    groups = defaultdict(list)
    for v, b in s:
        groups[len(b)].append((v, b[pre:len(b) - suf]))
    out = {}
    for n, g in sorted(groups.items()):
        if quiet:
            continue
        print(f"length {n}: {len(g)} samples, e.g.")
        for v, b in g[:show_bytes]:
            print(f"   {v!r:>12}: {b.hex(' ')}")
        if len({len(b) for _, b in g}) == 1 and len(g) > 1:
            f = fields(g, pbits)
            m = bitmap(g, pbits)
            unk = [i for i, d in m.items() if d.startswith("varies")]
            for p in sorted(f):
                print(f"   p[{p}] -> " + ", ".join(f"b{B}.{b}{'~' if inv else ''}" for B, b, inv in f[p]))
            if unk:
                print("   unexplained bits: " + ", ".join(f"b{i // 8}.{i % 8}" for i in unk))
        out[n] = g
    return out
