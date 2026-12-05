#!/usr/bin/env python3
"""Print the PMGR power-state chain for ADT device ids (clock-gates values).
Usage: pmgr_dev.py adt-raw.bin 0xbb [...]"""
import struct, sys, os
exec(open(os.path.join(os.path.dirname(__file__), "adt_raw.py")).read().split("if __name__")[0])
buf = open(sys.argv[1], "rb").read()
out = {}; parse(buf, 0, "", out)
pm = out["arm-io/pmgr"]; base = 0x200000000
R = [struct.unpack_from("<QQ", pm["reg"], i) for i in range(0, len(pm["reg"]), 16)]
G = [struct.unpack_from("<III", pm["ps-groups"], i) for i in range(0, len(pm["ps-groups"]), 12)]
byid = {}
for i in range(0, len(pm["devices"]), 48):
    d = pm["devices"][i:i + 48]
    byid[struct.unpack_from("<H", d, 0x1a)[0]] = (d[0x20:0x30].split(b"\0")[0].decode(),
        struct.unpack_from("<H", d, 4)[0], (struct.unpack_from("<I", d, 0x10)[0] >> 3) & 0x1fffff, d[0x13])
for a in sys.argv[2:]:
    n = int(a, 0)
    while n in byid and n:
        name, parent, idx, grp = byid[n]
        regi, off = G[grp][0], G[grp][1]
        print("%#x %-16s grp %d addr %#x parent %#x" % (n, name, grp, R[regi][0] + base + off + idx * 8, parent))
        n = parent
    print()
