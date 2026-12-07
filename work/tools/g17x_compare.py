#!/usr/bin/env python3
"""Stage 2 check (G17X_COMPUTE_PLAN.md): our work 1 against the macOS G17X reference (g17x_reference.py).

Usage: g17x_compare.py PYLIB AGX_LOCAL REF_DIR [shader-mode]
Builds the work exactly as t6050_boot.run_compute does (Gravity graph + g17x_compute finish, default
v58 options) and compares, role by role, with the reference. Every difference is printed with its class:
  same        identical
  reloc       same offset from the corresponding base (scratch / resource / CDM): explained
  DIFF        unexplained: must be fixed or given a rule before a device run
Local only.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import py39_pylib  # noqa: E402

REG_BASE, REG_STRIDE, REG_COUNT = 0x40, 12, 40
COUNTS = {"same": 0, "reloc": 0, "DIFF": 0}


def say(s=""):
    print(s)


def cls(kind):
    COUNTS[kind] += 1
    return kind


def regs_of(work):
    return [struct.unpack_from("<IQ", work, REG_BASE + REG_STRIDE * i) for i in range(REG_COUNT)]


def bases(regs):
    r = dict(regs)
    return {"scratch": r[0x0A5C1] - 5, "resource": r[0x1A510], "cdm": r[0x1A420]}


def rel(val, b):
    for name, base in b.items():
        if base <= val < base + 0x100000:
            return name, val - base
    return None


def main():
    pylib, local, ref = sys.argv[1:4]
    shader_mode = sys.argv[4] if len(sys.argv) > 4 else "wrap"
    py39_pylib.install(pylib)
    sys.path.insert(0, local)
    import g17x_compute
    from m1n1.drm_shim.g17g_backend import build_add_compute_graph
    finish = g17x_compute.install("scratch", tail=True, hwbuf_id=0, hwq_regs=37, shader=shader_mode)
    try:
        graph = build_add_compute_graph()
    finally:
        g17x_compute.uninstall()
    graph = finish(graph)
    ours = bytes(graph["firmware_objects"]["descriptor"])
    theirs = open(os.path.join(ref, "work.bin"), "rb").read()

    say(f"# our work 1 (v58 options, shader {shader_mode}) vs macOS G17X reference ({ref})")
    say(f"header: ours selector {struct.unpack_from('<I', ours, 0)[0]} ctx {struct.unpack_from('<I', ours, 0xC)[0]}; "
        f"macOS selector {struct.unpack_from('<I', theirs, 0)[0]} ctx {struct.unpack_from('<I', theirs, 0xC)[0]}")

    say("\n## register program")
    ro, rt = regs_of(ours), regs_of(theirs)
    bo, bt = bases(ro), bases(rt)
    for i, ((ra, va), (rb, vb)) in enumerate(zip(ro, rt)):
        if ra != rb:
            say(f"[{i:2}] {cls('DIFF')}: register order ours {ra:#x} macOS {rb:#x}")
            continue
        if va == vb:
            cls("same")
            continue
        a, b = rel(va, bo), rel(vb, bt)
        if a and b and a == b:
            say(f"[{i:2}] {ra:#07x} {cls('reloc')}: {a[0]}+{a[1]:#x}")
        else:
            da = f"{a[0]}+{a[1]:#x}" if a else f"{va:#x}"
            db = f"{b[0]}+{b[1]:#x}" if b else f"{vb:#x}"
            say(f"[{i:2}] {ra:#07x} {cls('DIFF')}: ours {da}  macOS {db}")

    say("\n## shader record (first copy)")
    shader_va = graph["shader_addresses"][0]
    page = bytes(graph["context1_writes"][shader_va])
    off = next(o for o in range(0, len(page), 0xC0) if page[o] == 0x2C)
    s_o = page[off:off + 0xC0]
    s_t = open(os.path.join(ref, "shader.bin"), "rb").read()
    d = [i for i in range(0xC0) if s_o[i] != s_t[i]]
    say(f"{len(d)} differing byte(s): " + " ".join(f"+{i:#x}:{s_o[i]:02x}/{s_t[i]:02x}" for i in d))
    COUNTS["DIFF" if d else "same"] += 1

    say("\n## CDM record")
    cdm_o = bytes(graph["context1_writes"][graph["cdm_addresses"][0]])[:0x30]
    cdm_t = open(os.path.join(ref, "cdm.bin"), "rb").read()
    names = ("config", "constant", "shader lo", "shader hi", "grid x", "grid y", "grid z", "tg x", "tg y", "tg z",
             "tail", "terminator")
    for i, n in enumerate(names):
        a, b = struct.unpack_from("<I", cdm_o, 4 * i)[0], struct.unpack_from("<I", cdm_t, 4 * i)[0]
        if a != b:
            say(f"{n}: {cls('DIFF')} ours {a:#x} macOS {b:#x}")
        else:
            cls("same")

    say("\n## resource table")
    res_va = bo["resource"]
    res = bytes(graph["context1_writes"].get(res_va, b""))
    nz = [o for o in range(0, len(res) - 7, 8) if res[o:o + 8] != bytes(8)]
    rt_page = open(os.path.join(ref, "resource_page.bin"), "rb").read()
    nzt = [o for o in range(0, len(rt_page) - 7, 8) if rt_page[o:o + 8] != bytes(8)]
    say(f"ours: nonzero qwords at {[hex(o) for o in nz][:8]}; macOS: {[hex(o) for o in nzt][:8]}")
    COUNTS["DIFF" if nz != nzt else "same"] += 1

    say("\n## work item outside the register program (0x220..0x1080), 32-bit words")
    n = 0
    for o in range(REG_BASE + REG_STRIDE * REG_COUNT, min(len(ours), len(theirs)), 4):
        a, b = struct.unpack_from("<I", ours, o)[0], struct.unpack_from("<I", theirs, o)[0]
        if a != b:
            n += 1
            if n <= 80:
                say(f"+{o:#05x}: ours {a:#010x} macOS {b:#010x}")
    say(f"{n} differing word(s) (not yet classified: addresses, ordinals, identities need rules)")
    say(f"\nSUMMARY registers/shader/CDM/resource: {COUNTS}; work-item words differing: {n}")


if __name__ == "__main__":
    main()
