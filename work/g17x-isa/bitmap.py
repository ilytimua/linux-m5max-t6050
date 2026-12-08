# SPDX-License-Identifier: MIT
"""Find how a parameter's bits map onto instruction bits, from (value, instruction bytes) samples.

For each bit of the instruction, report the parameter bit it always equals (or its inverse), or that it is
constant. Used to turn "vary one property, compare bytes" experiments into encoding tables.
"""


def bits(b):
    return [(b[i // 8] >> (i % 8)) & 1 for i in range(len(b) * 8)]


def bitmap(samples, pbits=32):
    """samples: list of (value, bytes) of equal length. Returns {inst bit: description}."""
    n = len(samples[0][1])
    if any(len(s[1]) != n for s in samples):
        raise ValueError("instructions differ in length: " + ", ".join(str(len(s[1])) for s in samples))
    cols = list(zip(*[bits(s[1]) for s in samples]))
    vals = [s[0] for s in samples]
    out = {}
    for i, col in enumerate(cols):
        if len(set(col)) == 1:
            out[i] = f"const {col[0]}"
            continue
        hit = None
        for p in range(pbits):
            pv = tuple((v >> p) & 1 for v in vals)
            if pv == col:
                hit = f"p[{p}]"
                break
            if tuple(1 - x for x in pv) == col:
                hit = f"~p[{p}]"
                break
        out[i] = hit or "varies (no single parameter bit)"
    return out


def show(samples, pbits=32, only_varying=False):
    m = bitmap(samples, pbits)
    for i in sorted(m):
        if only_varying and m[i].startswith("const"):
            continue
        print(f"  byte {i // 8} bit {i % 8}: {m[i]}")


def fields(samples, pbits=32):
    """Compact form: for each parameter bit, the (byte, bit) that carries it."""
    m = bitmap(samples, pbits)
    rev = {}
    for i, d in m.items():
        if d.startswith("p[") or d.startswith("~p["):
            p = int(d[d.index("[") + 1:-1])
            rev.setdefault(p, []).append((i // 8, i % 8, d.startswith("~")))
    return rev
