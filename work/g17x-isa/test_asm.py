#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check asm.py against the local macOS Metal compiler (work/g17x-isa/corpus.py).

Each case is a Metal kernel and our assembly for (part of) its compiled `_agc.main`. The compiler output
stays local; this file holds only our sources. Run: python3 test_asm.py
"""
import sys

from asm import assemble
from corpus import compile_kernel

A3 = ("device const float *a [[buffer(0)]], device const float *b [[buffer(1)]], device float *c [[buffer(2)]], "
      "uint i [[thread_position_in_grid]]")
A2 = "device const float *a [[buffer(0)]], device float *c [[buffer(1)]], uint i [[thread_position_in_grid]]"
V3 = ("device const float4 *a [[buffer(0)]], device const float4 *b [[buffer(1)]], device float4 *c [[buffer(2)]], "
      "uint i [[thread_position_in_grid]]")
F4 = ("device const float *a [[buffer(0)]], device const float *b [[buffer(1)]], device float4 *c [[buffer(2)]], "
      "uint i [[thread_position_in_grid]]")

# The add kernel, whole program.
ADD_MAIN = """
    tid    r1
    ld     r0, base=0, idx=2, slot=3, flags=0x22, h=1, scale=2
    ld     r2, base=4, idx=2, slot=3, flags=0x02, h=1, scale=2, ext=410080000000
    fadd.l r0, r0, r2
    st     r0, base=8, idx=2, flags=0x06, h=1, scale=2
    end
"""

CASES = []      # (name, signature, body, asm, where): where = "all" or "find" (asm must occur in main)


def case(name, sig, body, src, where="find"):
    CASES.append((name, sig, body, src, where))


case("add", A3, "c[i] = a[i] + b[i];", ADD_MAIN, "all")
case("sub", A3, "c[i] = a[i] - b[i];", "fadd.l r0, r2, r0, neg_a=1")
case("neg+", A3, "c[i] = -a[i] + b[i];", "fadd.l r0, r0, r2, neg_a=1")
case("abs+", A3, "c[i] = fabs(a[i]) + b[i];", "fadd.l r0, r0, r2, abs_a=1")
for pos, (a, dst) in enumerate(((0, 0), (1, 1), (1, 2), (1, 3))):
    comps = ["1.0f"] * 4
    comps[pos] = "a[i]+b[i]"
    case(f"dst r{dst}", F4, f"c[i] = float4({', '.join(comps)});", f"fadd.l r{dst}, r{a}, r2")
# c.x = v.X + w.Y with v.* and w.* used again by the multiplies of c.y..c.w: registers per compiled layout.
# (X, Y): (a reg, b reg, a reused next, b reused next)
LAYOUT = {
    "xx": (0, 5, 0, 1), "xy": (0, 6, 0, 1), "xz": (0, 7, 0, 1), "xw": (0, 9, 0, 0),
    "yx": (1, 5, 1, 1), "yy": (1, 6, 1, 1), "yz": (1, 7, 1, 1), "yw": (5, 4, 1, 0),
    "zx": (2, 6, 1, 1), "zy": (2, 6, 1, 1), "zz": (2, 7, 1, 1), "zw": (6, 4, 1, 0),
    "wx": (3, 5, 1, 1), "wy": (3, 7, 1, 1), "wz": (3, 7, 1, 1), "ww": (8, 4, 1, 0),
}
for xy, (ra, rb, ca, cb) in LAYOUT.items():
    x, y = xy
    case(f"v.{x}+w.{y}", V3, f"float4 v=a[i], w=b[i]; c[i] = float4(v.{x}+w.{y}, v.y*w.x, v.z*w.y, v.w*w.z);",
         f"fadd.l r0, r{ra}, r{rb}, cache_a={ca}, discard_a={1 - ca}, cache_b={cb}, discard_b={1 - cb}")
for k in ("1.0", "2.0", "0.5", "0.25", "4.0", "8.0", "16.0", "3.0", "1.5", "1.25", "1.125", "1.0625", "31.0",
          "0.125", "0.0625", "0.03125", "15.5", "-1.0", "-2.0"):
    case(f"a+{k}", A2, f"c[i] = a[i] + {k}f;", f"fadd.l r0, r0, {k}")


# Short float ALU (add4/mul4/fma4/sub4 and an 8-term sum chain).
case("fadd.s", V3, "c[i] = a[i] + b[i];", "fadd r1, r5, r1\nfadd r2, r6, r2\nfadd r3, r7, r3")
case("fmul.s", V3, "c[i] = a[i] * b[i];", "fmul r1, r5, r1\nfmul r2, r6, r2\nfmul r3, r7, r3")
case("ffma.s", V3, "c[i] = fma(a[i], b[i], a[i]);", "ffma r1, r1, r5\nffma r2, r2, r6\nffma r3, r3, r7")
case("fsub.s", V3, "c[i] = a[i] - b[i];", "fadd r1, r1, r5, ext=0008\nfadd r2, r2, r6, ext=0008")
case("chain", V3.replace("device float4 *c", "device float *c"), "float4 v=a[i]; float4 w=b[i]; c[i] = v.x+v.y+v.z+v.w+w.x+w.y+w.z+w.w;",
     "fadd r5, r4, r6, fwd=1\nfadd r4, r5, r7, fwd=1\nfadd r0, r4, r0, fwd=1, ext=0020\n"
     "fadd r0, r0, r1, fwd=1\nfadd r1, r0, r2, fwd=1\nfadd r0, r1, r3")


def launch_cases():
    """The launch program against Gravity's G17G add shader (GPL, in work/ext) and, when present, a local
    macOS G17X capture (path in $G17X_LAUNCH_REF; never committed)."""
    import os
    from launch import launch_program
    out = []
    src = open(os.path.join(os.path.dirname(__file__), "..", "ext", "gravity-m1n1", "proxyclient", "m1n1",
                            "drm_shim", "g17g_compute.py")).read()
    i = src.index("G17G_ADD_SHADER = bytes.fromhex(")
    ref = bytes.fromhex("".join(x.strip().strip('"') for x in src[i:src.index(")", i)].split("(", 1)[1].split()))
    out.append(("launch G17G", ref, 1))
    p = os.environ.get("G17X_LAUNCH_REF")
    if p and os.path.exists(p):
        out.append(("launch G17X", open(p, "rb").read(), 4))
    res = []
    for name, ref, clusters in out:
        b = ref
        table = 0x100_0000_0000 | (b[1] & 0x7F) | ((b[4] >> 1) & 0xF) << 7 | ((b[5] >> 2) & 3) << 11 \
            | b[6] << 13 | (b[7] & 0xF) << 21 | (b[3] >> 1) << 25
        res.append((name, launch_program(table, clusters) == ref))
    return res


def main():
    bad = 0
    for name, sig, body, src, where in CASES:
        main_ = compile_kernel(f"kernel void k({sig}) {{ {body} }}").main
        ours = assemble(src)
        ok = ours == main_ if where == "all" else ours in main_
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name:12} {ours.hex(' ')}")
    n = len(CASES)
    for name, ok in launch_cases():
        n += 1
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
    print(f"{n - bad}/{n} match")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
