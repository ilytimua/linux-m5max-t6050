#!/usr/bin/env python3
"""Build the probe's InitData on fake memory (no /dev/mem) and compare it with a macOS dump.
Usage: initdata_offline_check.py TEMPLATE_DIR [macos|legacy] [notpl]
TEMPLATE_DIR holds hwdata0.bin / hwd_gfx1_481.bin (this machine's dump; never commit it).
Prints only offsets and counts, no values."""
import mmap
import os
import struct
import sys
import types
from collections import Counter

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
src = open(os.path.join(ROOT, "kernel/rootfs/bin/gpu-init-probe"), encoding="utf-8").read()
m = types.ModuleType("probe")
exec(compile(src, "gpu-init-probe", "exec"), m.__dict__)


class Ram(m.LockedRamPages):
    def __init__(self, n, page_size=m.PAGE_SIZE_16K):
        self.n_pages, self.page_size, self.size = n, page_size, n * page_size
        self.mm = mmap.mmap(-1, self.size)
        self.base_va, self.locked = 0, False
        self.pas = [0x10800000000 + i * page_size for i in range(n)]

    def page_pa(self, idx):
        return self.pas[idx]

    def close(self):
        pass


class Dev:
    def __getattr__(self, n):
        if n.startswith("write") or n == "zero_page":
            return lambda *a: None
        if n == "read_page_bytes":
            return lambda a: bytes(16384)
        if n.startswith("read"):
            return lambda a: 0
        raise AttributeError(n)


class Log:
    def __init__(self):
        self.lines = []

    def write(self, msg="", **k):
        self.lines.append(msg)


tdir = sys.argv[1]
iomap = sys.argv[2] if len(sys.argv) > 2 else "macos"
use_tpl = not (len(sys.argv) > 3 and sys.argv[3] == "notpl")
log, ram = Log(), Ram(m.TOTAL_RAM_PAGES)
sgx = m.adt_parse_nodes(open(os.path.join(ROOT, "work/adt/adt-raw.bin"), "rb").read())[m.ADT_SGX_PATH]
perf = m.build_perf_table(sgx)
mac = {k: open(os.path.join(tdir, n), "rb").read() for k, (n, _) in m.TEMPLATE_FILES.items()}
tpl = m.load_template(log, tdir) if use_tpl else None
va, exp, _ = m.setup_handoff_uat_and_initdata(Dev(), ram, log, 2, False, perf=perf, template=tpl, iomap=iomap)
for l in log.lines:
    if "TEMPLATE" in l or "IOMAP:" in l or "=== 4" in l:
        print(l)
h0 = m.RAM_REGIONS_MAP["HWDATA_0"][0]
g1 = m.RAM_REGIONS_MAP["HWD_GFX1_481"][0]
ours = bytes(ram.mm[h0 * 16384 : h0 * 16384 + 0x2850])
mh = mac["hwdata0"]


def cls(o):
    if 0x640 <= o < 0xFA0:
        return "iomap"
    if 0x2740 <= o < 0x27C0:
        return "ksm-queues"
    if o in (0x28, 0x2C, 0xFA0, 0xFA4, 0x27D8, 0x27DC, 0x27E0, 0x27E4):
        return "pointer"
    if 0x30 <= o < 0x640:
        return "fw-runtime"
    return "OTHER"


d = [o for o in range(0, 0x2850, 4) if ours[o : o + 4] != mh[o : o + 4]]
print("HWDATA_0 differing words:", dict(Counter(cls(o) for o in d)))
print("  OTHER:", [hex(o) for o in d if cls(o) == "OTHER"][:40])
bad = []
for s in range(60):
    o = 0x640 + s * 0x28
    a, b = struct.unpack_from("<QQQQQ", ours, o), struct.unpack_from("<QQQQQ", mh, o)
    if (a[0], a[2], a[3], a[4]) != (b[0], b[2], b[3], b[4]) or bool(a[1]) != bool(b[1]):
        bad.append(s)
print("io_mappings slots differing (VA value ignored):", bad)
g = bytes(ram.mm[g1 * 16384 : g1 * 16384 + len(mac["gfx1_481"])])
gd = [o for o in range(0, len(g), 4) if g[o : o + 4] != mac["gfx1_481"][o : o + 4]]
print("HWD_GFX1_481 differing words:", [hex(o) for o in gd][:20])
