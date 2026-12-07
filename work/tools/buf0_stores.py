#!/usr/bin/env python3
"""List stores into a base pointer loaded from [FWREG, #LOADOFF] in one function of a llvm-objdump listing.
Usage: buf0_stores.py FILE [LOADOFF=0x2c8] [CTX=6]
Prints: line, buf offset, store insn, and the previous CTX lines touching the stored register."""
import re
import sys

path = sys.argv[1]
loadoff = sys.argv[2] if len(sys.argv) > 2 else "0x2c8"
ctx = int(sys.argv[3]) if len(sys.argv) > 3 else 6
lines = [l.rstrip("\n") for l in open(path)]
base = {}  # reg (x-name) -> offset added to buf0
RX = re.compile(r"^(\w+):\s+(\S+)\s*(.*)$")


def xname(r):
    return "x" + r[1:] if r[0] in "wx" else r


for i, l in enumerate(lines):
    m = RX.match(l.strip())
    if not m:
        continue
    addr, op, args = m.groups()
    a = [s.strip() for s in re.split(r",(?![^\[]*\])", args.split(";")[0])]
    if op == "ldr" and re.fullmatch(r"\[x\d+, #%s\]" % loadoff, a[1] if len(a) > 1 else ""):
        base[a[0]] = 0
        continue
    if op.startswith("st") and len(a) >= 2:
        mm = re.match(r"\[(x\d+)(?:, #(-?0x[0-9a-f]+|-?\d+))?\]", a[-1])
        if mm and mm.group(1) in base:
            off = base[mm.group(1)] + int(mm.group(2) or "0", 0)
            srcs = [xname(r) for r in a[:-1]]
            back = []
            for j in range(i - 1, max(0, i - 60), -1):
                t = lines[j].strip()
                if any(re.search(r"\b[wxsdq]%s\b" % s[1:], t) for s in srcs if s[0] == "x" and s[1:].isdigit()):
                    back.append(t)
                    if len(back) >= ctx:
                        break
            print("%5d +%#06x  %s %s" % (i + 1, off, op, args.split(";")[0]))
            for t in reversed(back):
                print("              | " + t[:110])
            continue
    if op == "add" and len(a) == 3 and a[1] in base and a[2].startswith("#"):
        imm = a[2][1:].split()[0]
        v = int(imm, 0)
        if "lsl #12" in args:
            v <<= 12
        base[a[0]] = base[a[1]] + v
        continue
    if a and re.fullmatch(r"[wx]\d+", a[0]) and not op.startswith(("st", "cmp", "cb", "tb", "b", "ccmp", "tst")):
        base.pop(xname(a[0]), None)
    if op.startswith("bl"):
        for r in list(base):
            if int(r[1:]) < 19:
                base.pop(r)
