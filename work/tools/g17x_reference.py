#!/usr/bin/env python3
"""Stage 1 (G17X_COMPUTE_PLAN.md): build the macOS AGXG17X reference set for one add64 submit.

Usage: g17x_reference.py FW_DIR REGIONS_DIR OUT_DIR
  FW_DIR       agx_dump_parse.py output of agx-compute-fw-273.d (fsc1_work.bin, fsc1_obj*.bin, ...)
  REGIONS_DIR  add64 --scan DIR output of the same run (r<cpu>-<size>.bin)
  OUT_DIR      reference directory (local only: holds Apple compiler output and machine values)

Writes one file per role (work item, register program, shader page, CDM, pipeline page, resource page,
buffers) plus manifest.txt: for every role, the GPU VA it is used at, the region/offset it came from,
and how it was identified. Everything is identified by content and by cross-references inside the
capture (CDM -> shader VA, register program -> CDM/resource/scratch VAs, resource table -> buffers),
never by guessing. Nothing here is published.
"""
import glob
import os
import struct
import sys

PAGE = 0x4000
REG_COUNT = 40
REG_BASE, REG_STRIDE = 0x40, 12
CDM_TERMINATOR = 0x40000000
SHADER_STRIDE = 0xC0


def u32(d, o):
    return struct.unpack_from("<I", d, o)[0]


def u64(d, o):
    return struct.unpack_from("<Q", d, o)[0]


def decode_shader(q):
    low, hi = q & 0xFFFFFFFF, q >> 32
    return (low << 6) | ((hi & 0xFFFF) << 40)


def load_regions(path):
    out = []
    for f in sorted(glob.glob(os.path.join(path, "r*.bin"))):
        base = int(os.path.basename(f)[1:].split("-")[0], 16)
        out.append((base, open(f, "rb").read()))
    return out


def find_qwords(regions, values):
    """Region/offset where the consecutive qwords `values` appear (8-byte aligned)."""
    pat = b"".join(struct.pack("<Q", v) for v in values)
    for base, d in regions:
        i = d.find(pat)
        while i >= 0 and i % 8:
            i = d.find(pat, i + 1)
        if i >= 0:
            return base, i
    return None


def main():
    fw, regdir, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    regions = load_regions(regdir)
    work = open(os.path.join(fw, "fsc1_work.bin"), "rb").read()
    man = []

    def note(s):
        man.append(s)
        print(s)

    def save(name, data):
        open(os.path.join(out, name), "wb").write(data)

    note("# G17X add64 reference (macOS AGXG17X, submit 1). Local only.")
    note(f"# sources: {fw} ; {regdir}")
    save("work.bin", work)
    note(f"work.bin: selector {u32(work, 0)} ctx {u32(work, 0xC)}, {len(work):#x} bytes (fsc1_work.bin)")

    regs = [struct.unpack_from("<IQ", work, REG_BASE + REG_STRIDE * i) for i in range(REG_COUNT)]
    r = dict(regs)
    scratch = r[0x0A5C1] - 5
    cdm_va, res_va = r[0x1A420], r[0x1A510]
    with open(os.path.join(out, "regs.txt"), "w") as f:
        for i, (reg, val) in enumerate(regs):
            if scratch <= val < scratch + 0x100000:
                cls = f"scratch+{val - scratch:#x}"
            elif res_va <= val < res_va + 0x10000:
                cls = f"resource+{val - res_va:#x}"
            elif cdm_va <= val < cdm_va + 0x10000:
                cls = f"cdm+{val - cdm_va:#x}"
            else:
                cls = "value"
            f.write(f"[{i:2}] {reg:#07x} {val:#018x} {cls}\n")
    note(f"regs.txt: {REG_COUNT} registers; scratch base {scratch:#x} (0x0A5C1 - 5), CDM {cdm_va:#x} (0x1A420), "
         f"resource {res_va:#x} (0x1A510)")

    # CDM: the region holding the record that ends with the terminator; its shader word gives the shader VA
    cdm = None
    for base, d in regions:
        for o in range(0, len(d) - 0x30, 4):
            if u32(d, o + 0x2C) == CDM_TERMINATOR and u32(d, o + 0x0C) >> 28 == 4 and u32(d, o + 0x10):
                cdm = (base, o, d[o:o + 0x30])
                break
        if cdm:
            break
    if not cdm:
        sys.exit("CDM record not found")
    save("cdm.bin", cdm[2])
    shader_va = decode_shader(u64(cdm[2], 8))
    note(f"cdm.bin: record at region {cdm[0]:#x}+{cdm[1]:#x}, used at GPU VA {cdm_va:#x} (register 0x1A420); "
         f"grid {u32(cdm[2], 0x10)}x{u32(cdm[2], 0x14)}x{u32(cdm[2], 0x18)}, "
         f"threadgroup {u32(cdm[2], 0x1C)}x{u32(cdm[2], 0x20)}x{u32(cdm[2], 0x24)}; shader VA {shader_va:#x}")

    # shader: region whose page offset of the shader VA holds a 0x2C-led record (one 0xC0 copy per dispatch)
    sh = None
    for base, d in regions:
        o = shader_va & (PAGE - 1)
        if o < len(d) and d[o] == 0x2C:
            copies = 0
            while o + copies * SHADER_STRIDE < len(d) and d[o + copies * SHADER_STRIDE] == 0x2C:
                copies += 1
            sh = (base, o, d, copies)
            break
    if not sh:
        sys.exit("shader not found")
    save("shader_page.bin", sh[2][:PAGE])
    rec = sh[2][sh[1]:sh[1] + SHADER_STRIDE]
    save("shader.bin", rec)
    imm = (u16 := struct.unpack_from("<H", rec, 6)[0]) << 13
    imm += (rec[1] & 0x7F) + ((rec[4] >> 1) & 0xF) * 0x80 + ((rec[5] >> 2) & 0x3) * 0x800
    note(f"shader.bin: {sh[3]} copy(ies) at region {sh[0]:#x}+{sh[1]:#x}; resource immediate low bits {imm:#x} "
         f"(resource {res_va:#x} low {res_va & 0xFFFFF:#x} + {imm - (res_va & 0xFFFFF):#x}); "
         f"bytes +0x41={rec[0x41]:#04x} +0x68={rec[0x68]:#04x}")

    # resource table: the buffer triple at resource + (0x1A4D0 - resource) + 0x20
    tab = None
    for base, d in regions:
        for o in range(0, len(d) - 24, 8):
            a, b, c = u64(d, o), u64(d, o + 8), u64(d, o + 16)
            if a and b and c and b - a == c - b and 0 < b - a <= 0x10000 and (o & 0xFFF) == ((r[0x1A4D0] + 0x20) & 0xFFF):
                tab = (base, o, (a, b, c))
                break
        if tab:
            break
    if tab:
        page = next(d for base, d in regions if base == tab[0])
        save("resource_page.bin", page[(tab[1] & ~(PAGE - 1)):(tab[1] & ~(PAGE - 1)) + PAGE])
        note(f"resource_page.bin: table at region {tab[0]:#x}+{tab[1]:#x} (page offset {tab[1] & (PAGE - 1):#x}); "
             f"buffers a {tab[2][0]:#x} b {tab[2][1]:#x} out {tab[2][2]:#x}; 0x1A4D0 = resource+{r[0x1A4D0] - res_va:#x}")
    else:
        note("resource table: NOT FOUND")

    # buffers by content: a[i] = 1000 + i (float), b[i] = 0.25 i, out = a + b
    want = {"a": [1000.0 + i for i in range(64)], "b": [0.25 * i for i in range(64)]}
    want["out"] = [x + y for x, y in zip(want["a"], want["b"])]
    for name, vals in want.items():
        pat = struct.pack("<64f", *vals)
        hit = next(((base, d.find(pat)) for base, d in regions if d.find(pat) >= 0), None)
        note(f"buffer {name}: " + (f"region {hit[0]:#x}+{hit[1]:#x}" if hit else "not found with the 1-dispatch values"))
        if hit:
            save(f"buffer_{name}.bin", pat)

    # pipeline records (Gravity's page 0x10000000000 records): region holding the pipeline/aux records
    note(f"regions: {len(regions)}; unidentified regions are listed for the next step:")
    used = {cdm[0], sh[0]} | ({tab[0]} if tab else set())
    for base, d in regions:
        if base in used:
            continue
        nz = sum(1 for o in range(0, len(d), 8) if d[o:o + 8] != bytes(8))
        note(f"  region {base:#x} size {len(d):#x}: {nz} nonzero qwords, head {d[:16].hex()}")
    open(os.path.join(out, "manifest.txt"), "w").write("\n".join(man) + "\n")


if __name__ == "__main__":
    main()
