#!/usr/bin/env python3
"""Compare Gravity's G17G first-compute graph with a macOS AGXG17X capture of the same job (add64).

Usage: agx_compute_diff.py PYLIB FW_DIR REGIONS_DIR [REPORT.txt]
  PYLIB        Gravity proxyclient (e.g. /Volumes/J714CESP/j714c/agx/pylib)
  FW_DIR       agx_dump_parse.py output of agx-compute-fw.d (fsc1_*.bin, late_*.bin)
  REGIONS_DIR  add64 --scan DIR output (r<cpu>-<size>.bin, GPU-tagged user regions)

Prints a field-by-field report. Values that are addresses, sequence numbers or identities differ by
nature: each differing word is classified (both firmware VAs / both low DVAs / both zero-high counters
...) so constant/flag differences stand out. Captures and the report are local only (they hold
values from this machine's kernel and firmware): never commit or publish them.

Caveat: the macOS host runs its own firmware version; Linux runs the 27.3 firmware Gravity targets.
Firmware-object layout differences may be version differences, not G17X ones. Register program,
CDM record, shader and pipeline records are hardware/user-space content and compare directly.
"""
import glob
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import py39_pylib  # noqa: E402

OUT = []


def say(s=""):
    OUT.append(s)
    print(s)


def u32(d, o):
    return struct.unpack_from("<I", d, o)[0]


def u64(d, o):
    return struct.unpack_from("<Q", d, o)[0]


def kind(v):
    if v == 0:
        return "zero"
    if v >> 40 == 0xFFFFFC:
        return "fwVA"
    if 0x1000000000 <= v < 0x8000000000:
        return "lowDVA"
    if 0x10000000000 <= v < 0x20000000000:
        return "gpuVA"
    if v == 0xFFFFFFFF or v == 0xFFFFFFFFFFFFFFFF:
        return "ones"
    return "value"


def word_diff(name, g, m, size=None, step=4, note=None, labels=("gravity", "macOS")):
    size = size or min(len(g), len(m))
    rows = []
    for o in range(0, size - step + 1, step):
        a = int.from_bytes(g[o:o + step], "little")
        b = int.from_bytes(m[o:o + step], "little")
        if a != b:
            rows.append((o, a, b))
    say(f"## {name}: {len(rows)} differing {step * 8}-bit word(s) in {size:#x} bytes" + (f"  ({note})" if note else ""))
    for o, a, b in rows:
        tag = "same kind" if kind(a) == kind(b) and kind(a) not in ("value",) else "DIFF"
        say(f"   +{o:#05x}  {labels[0]} {a:#0{step * 2 + 2}x}  {labels[1]} {b:#0{step * 2 + 2}x}  [{kind(a)}/{kind(b)}] {tag}")
    return rows


def load(path):
    return open(path, "rb").read() if os.path.exists(path) else None


def regions(dirpath):
    out = []
    for f in sorted(glob.glob(os.path.join(dirpath, "r*.bin"))):
        base = int(os.path.basename(f)[1:].split("-")[0], 16)
        out.append((base, f, open(f, "rb").read()))
    return out


def main():
    pylib, fw, regdir = sys.argv[1:4]
    report = sys.argv[4] if len(sys.argv) > 4 else None
    py39_pylib.install(pylib)
    from m1n1.drm_shim import g17g_backend as gb, g17g_compute as gc
    g = gb.build_add_compute_graph()
    fo = {k: bytes(v) for k, v in g["firmware_objects"].items()}
    cw = {k: bytes(v) for k, v in g["context1_writes"].items()}
    regs = regions(regdir)
    say("# Gravity G17G first compute vs macOS AGXG17X capture (local only)")
    say(f"# gravity graph: {len(fo)} firmware objects, {len(cw)} context-1 writes; macOS: {len(regs)} user regions")
    say()

    # 1. work item (selector-3 descriptor)
    gd = fo["descriptor"]
    md = load(os.path.join(fw, "fsc1_work.bin"))
    if md:
        say("# 1. selector-3 work item")
        say(f"   header: gravity sel {u32(gd, 0)} ctx {u32(gd, 0xc)} u16 {struct.unpack_from('<4H', gd, 0x18)}; "
            f"macOS sel {u32(md, 0)} ctx {u32(md, 0xc)} u16 {struct.unpack_from('<4H', md, 0x18)}")
        say(f"   0x748 count word: gravity {u32(gd, 0x748):#x} macOS {u32(md, 0x748):#x}; "
            f"0xE68: gravity {u32(gd, 0xE68):#x} macOS {u32(md, 0xE68):#x}")
        gr = [struct.unpack_from("<IQ", gd, 0x40 + 12 * i) for i in range(40)]
        mr = [struct.unpack_from("<IQ", md, 0x40 + 12 * i) for i in range(40)]
        gs = dict(gr)[0x0A5C1] - 5
        ms = dict(mr)[0x0A5C1] - 5
        say(f"   register program: scratch base gravity {gs:#x}, macOS {ms:#x}")
        for i, ((ra, va), (rb, vb)) in enumerate(zip(gr, mr)):
            if ra != rb:
                say(f"   [{i:2}] REGISTER ORDER: gravity {ra:#x} macOS {rb:#x}")
            elif va != vb:
                if va - gs < 0x100000 and vb - ms < 0x100000 and va >= gs and vb >= ms:
                    say(f"   [{i:2}] {ra:#07x} scratch+{va - gs:#x} vs scratch+{vb - ms:#x}")
                else:
                    say(f"   [{i:2}] {ra:#07x} gravity {va:#x} macOS {vb:#x}  [{kind(va)}/{kind(vb)}]")
        word_diff("work item tail 0xE80..0x1000 (gravity field map: 0xED8 resource, 0xEE0 CDM end, 0xF08, 0xF20 id>>32, "
                  "0xF40/48 dispatch, 0xF50.. ordinals, 0xF7C/84 status, 0xFB2 shared control, 0xFBA, 0xFCB zero page)",
                  gd[0xE80:0x1000], md[0xE80:0x1000], note="offsets relative to 0xE80")
        say()
        late = load(os.path.join(fw, "late_work.bin"))
        if late:
            say("# 1b. work item after completion (what the macOS firmware wrote)")
            word_diff("submit -> late", md[:0x1000], late[:0x1000], labels=("submit", "late"))
            for n in ("dispatch_a", "dispatch_b", "status_a", "status_b"):
                a, b = load(os.path.join(fw, f"fsc1_{n}.bin")), load(os.path.join(fw, f"late_{n}.bin"))
                if a and b:
                    word_diff(f"{n} (0x80 around the pointer)", a, b, labels=("submit", "late"))
            say()

    # 2. CDM record
    say("# 2. CDM dispatch record")
    gcdm = cw.get(g["cdm_addresses"][0])
    mcdm = next((d for _, _, d in regs if len(d) > 0x30 and u32(d, 0x2C) == 0x40000000), None)
    if gcdm and mcdm:
        names = ("config", "constant", "shader lo", "shader hi", "grid x", "grid y", "grid z", "tg x", "tg y", "tg z",
                 "tail", "terminator")
        for i, n in enumerate(names):
            a, b = u32(gcdm, 4 * i), u32(mcdm, 4 * i)
            say(f"   {n:10} gravity {a:#010x} macOS {b:#010x}" + ("" if a == b else "   <-- differs"))
        say(f"   shader VA (decoded): gravity {decode_shader(u64(gcdm, 8)):#x} macOS {decode_shader(u64(mcdm, 8)):#x}")
    else:
        say("   (CDM record not found)")
    say()

    # 3. shader
    say("# 3. shader binary")
    msh = next(((b, d) for b, _, d in regs if d[:4] == gc.G17G_ADD_SHADER[:4]), None)
    if msh:
        gsh, m = gc.G17G_ADD_SHADER, msh[1]
        diff = [i for i in range(len(gsh)) if gsh[i] != m[i]]
        say(f"   length gravity {len(gsh):#x}; macOS nonzero up to {max(i for i in range(0x400) if m[i]) + 1:#x}; "
            f"{len(diff)} differing byte(s)")
        say("   (same instruction stream; differing bytes are register/uniform numbers: argument layout)")
    say()

    # 4. pipeline records
    say("# 4. pipeline records (Gravity: page 0x10000000000)")
    for nm, rec, goff in (("pipeline", gc.COMPUTE_PIPELINE_RECORD, gc.COMPUTE_PIPELINE_RECORD_OFFSET),
                          ("pipeline aux", gc.COMPUTE_PIPELINE_AUX_RECORD, gc.COMPUTE_PIPELINE_AUX_RECORD_OFFSET)):
        hit = None
        for b, f, d in regs:
            i = d.find(rec)
            if i >= 0:
                hit = (b, i)
                break
        if hit:
            say(f"   {nm}: identical {len(rec):#x} bytes in macOS region {hit[0]:#x} at +{hit[1]:#x} (gravity +{goff:#x})")
        else:
            part = None
            for b, f, d in regs:
                i = d.find(rec[:8])
                if i >= 0:
                    part = (b, i, d[i:i + len(rec)])
                    break
            say(f"   {nm}: no identical copy" + (f"; first 8 bytes at region {part[0]:#x}+{part[1]:#x}: "
                                                 f"gravity {rec.hex()} macOS {part[2].hex()}" if part else ""))
    say()

    # 5. resource table
    say("# 5. resource table")
    va = tuple(g["first_dispatch_buffers"])
    for b, f, d in regs:
        for i in range(0, len(d) - 24, 8):
            if (u64(d, i), u64(d, i + 8), u64(d, i + 16)) == va:
                say(f"   macOS: buffers at resource +{i:#x} (region {b:#x}); gravity RESOURCE_TABLE_OFFSET {gc.RESOURCE_TABLE_OFFSET:#x}")
    if md:
        r = dict(struct.unpack_from("<IQ", md, 0x40 + 12 * i) for i in range(40))
        rg = dict(struct.unpack_from("<IQ", gd, 0x40 + 12 * i) for i in range(40))
        say(f"   0x1A4D0 - 0x1A510: gravity +{rg[0x1A4D0] - rg[0x1A510]:#x} macOS +{r[0x1A4D0] - r[0x1A510]:#x}")
    say()

    # 6. firmware objects
    say("# 6. firmware objects (layout may differ by firmware version)")
    pairs = (("optional (selector 15)", "optional", "fsc1_obj430.bin", 0xC0),
             ("event (selector 14)", "event", "fsc1_obj420s.bin", 0x40),
             ("queue record", "queue", "fsc1_chan58.bin", 0xC0),
             ("pointers", "pointers", "fsc1_chan60.bin", 0x80))
    for title, gname, mfile, size in pairs:
        m = load(os.path.join(fw, mfile))
        if m is None or not any(m):
            say(f"## {title}: macOS dump missing ({mfile})")
            continue
        word_diff(f"{title}: gravity {gname} vs macOS {mfile}", fo[gname], m, size=size)
    for extra in ("fsc1_obj440.bin", "fsc1_obj7a0.bin", "fsc1_obj190.bin", "fsc1_obj198.bin", "fsc1_chan68.bin"):
        m = load(os.path.join(fw, extra))
        if m:
            words = [(o, u32(m, o)) for o in range(0, len(m), 4) if u32(m, o)]
            say(f"## macOS-only (no Gravity counterpart matched yet) {extra}: {len(words)} nonzero words; first: "
                + " ".join(f"+{o:#x}={v:#x}" for o, v in words[:12]))
    if report:
        open(report, "w").write("\n".join(OUT) + "\n")
        print(f"\nreport: {report}")


def decode_shader(q):
    low, hi = q & 0xFFFFFFFF, q >> 32
    return (low << 6) | ((hi & 0xFFFF) << 40)


if __name__ == "__main__":
    main()
