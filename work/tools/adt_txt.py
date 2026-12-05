#!/usr/bin/env python3
"""Parse ioreg-style ADT text (work/adt/adt.txt) into path / prop = value lines,
in the same shape as adt_raw.py, for diffing. Usage: adt_txt.py FILE [PREFIX ...]"""
import re
import sys

stack = []
out = []
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    m = re.search(r"\+-o ([^ <]+)", line)
    if m:
        depth = m.start()
        name = m.group(1).split("@")[0]
        while stack and stack[-1][0] >= depth:
            stack.pop()
        stack.append((depth, name))
        continue
    m = re.search(r'"([^"]+)" = (.*)$', line)
    if m and stack:
        path = "/".join(n for _, n in stack[2:])
        val = m.group(2).strip()
        mm = re.fullmatch(r"<([0-9a-f]*)>", val)
        if mm:
            val = "<" + mm.group(1) + ">"
        mm = re.fullmatch(r'<"(.*)">', val)
        if mm:
            val = '"' + mm.group(1) + '"'
        out.append((path, m.group(1), val))
pre = sys.argv[2:] or [""]
for p, k, v in sorted(out):
    if any(p.startswith(x) for x in pre):
        print("%s %s = %s" % (p, k, v))
