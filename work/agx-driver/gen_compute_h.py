#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Generate agx_compute_tab.h (and the host-test agx_compute_golden.h) from Gravity's compute builders.

Derived from Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only): the tables
are the outputs of its pure object builders (first_compute_graph with an empty transport, post-control pages,
service records, context-0 aliases), with the G17X changes of work/agx-local/g17x_compute.py applied exactly as
the validated strict-chain run used them (scratch registers at 0x7201C00000, G17X work-item tail, shared
support/UMA descriptor, hwbuf 0, 37 KSM registers, shared-support +0x00 constant, +0x40 write dropped,
event-ring pages kept mapped). No Apple data, no per-machine data.

usage: gen_compute_h.py <agx-local dir> <out dir>
"""
import hashlib
import os
import struct
import sys

A, OUT = sys.argv[1], sys.argv[2]
sys.path.insert(0, A)
sys.path.insert(0, A + "/.offline/pyl")
# GRAVITY_PROXYCLIENT: a Gravity m1n1 checkout's proxyclient dir (Python >= 3.10, `pip install construct`)
if os.environ.get("GRAVITY_PROXYCLIENT"):
    sys.path.insert(0, os.environ["GRAVITY_PROXYCLIENT"])
from m1n1.drm_shim import (g17g, g17g_backend as backend, g17g_compute as compute,  # noqa: E402
                           g17g_defaults as gd, g17g_initdata as gi, g17g_postcontrol as pc, g17g_uat as gu)
from m1n1.drm_shim.g17g_compute_queue import PREEMPT_ARENA, compute_wave  # noqa: E402
from m1n1.drm_shim.g17g_submit import first_compute_graph  # noqa: E402
import g17x_compute as gx  # noqa: E402

PAGE = 0x4000
HWBUF = 0
SCRATCH = gx.G17X_SUITE_SCRATCH_VA
ROBUSTNESS = 0x7201E00000
PRIV_LO, PRIV_HI = 0x7200000000, 0x7300000000
gx.SS0 = 0x18

FLAG_CLASS = {id(gu.FLAGS_SHARED_EXECUTABLE): 0, id(gu.FLAGS_SHARED_UXN): 1, id(gu.FLAGS_NORMAL_UXN): 2}


def flag_class(flags):
    for ref, cls in ((gu.FLAGS_SHARED_EXECUTABLE, 0), (gu.FLAGS_SHARED_UXN, 1), (gu.FLAGS_NORMAL_UXN, 2)):
        if dict(flags) == dict(ref):
            return cls
    raise ValueError(f"unknown flag set {flags}")


# ---------------------------------------------------------------- event rings stay mapped (spec 6.3)
rings = [(int(a), int(a) + 0x800 * 0x40) for a in gd.CANONICAL_REGION_ADDRESSES]
backend.COMPUTE_SOURCE_RETIRED_GLOBAL_PAGES = tuple(
    d for d in backend.COMPUTE_SOURCE_RETIRED_GLOBAL_PAGES if not any(lo <= d < hi for lo, hi in rings))
retired = tuple(backend.COMPUTE_SOURCE_RETIRED_GLOBAL_PAGES)
assert len(retired) == 21, len(retired)

# ---------------------------------------------------------------- empty first graph, G17X form
gx.install("scratch", scratch_va=SCRATCH, tail=True, hwbuf_id=HWBUF, hwq_regs=37)
try:
    fg = first_compute_graph(None, None, empty=True)
finally:
    gx.uninstall()
fg = gx.g17x_shared_objects(fg, HWBUF)
fg["context1_writes"][SCRATCH] = bytes(gx.G17X_SCRATCH_PAGES * PAGE)
addresses = dict(fg["addresses"])
priv = set(fg["private_dvas"]) - {backend.COMPUTE_ROBUSTNESS}
priv |= {SCRATCH + i * PAGE for i in range(gx.G17X_SCRATCH_PAGES)}
assert all(PRIV_LO <= d < PRIV_HI for d in priv)
assert not set(fg["context1_read_only_dvas"]) & priv
assert not fg["fresh_firmware_page_flags"]


def runs(pages):
    out, pages = [], sorted(pages)
    for p in pages:
        if out and out[-1][0] + out[-1][1] * PAGE == p:
            out[-1][1] += 1
        else:
            out.append([p, 1])
    return out


# ---------------------------------------------------------------- blob writer
blob = bytearray()


def wr(va, body):
    """(va, len, nz_off, nz_len, blob_off): body = zeros except body[nz_off:nz_off+nz_len] from the blob."""
    body = bytes(body)
    s = len(body) - len(body.lstrip(b"\0"))
    e = len(body.rstrip(b"\0"))
    if e <= s:
        return (va, len(body), 0, 0, 0)
    off = len(blob)
    blob.extend(body[s:e])
    return (va, len(body), s, e - s, off)


def c_writes(name, items):
    rows = "\n".join(f"    {{ {va:#x}ULL, {ln:#x}U, {s:#x}U, {n:#x}U, {o:#x}U }}," for va, ln, s, n, o in items)
    return f"static const struct agx_cw_write {name}[] = {{\n{rows}\n}};\n"


# post-control
pcq = [(a + o, v) for a, entries in pc.build_existing_postcontrol_qwords(0, 0x1a).items() for o, v in entries]
pcp = pc.build_postcontrol_pages(0xb4)
pc_class = {0: None}
pc_pages = []
for a, body in pcp.items():
    cls = pc.flag_class_for_address(a)
    flags = {pc.FLAG_CLASS_SHARED_UXN: gu.FLAGS_SHARED_UXN, pc.FLAG_CLASS_SHARED_EXECUTABLE: gu.FLAGS_SHARED_EXECUTABLE,
             pc.FLAG_CLASS_NORMAL_UXN: gu.FLAGS_NORMAL_UXN}[cls]
    pc_pages.append((a, flag_class(flags), wr(a, body)))
ctx0 = sorted(pc.build_context0_aliases().items())
uma = wr(gx.UMA_DESC_BASE + HWBUF * gx.UMA_DESC_STRIDE, fg["g17x_uma_desc"])

# prepare_firmware
fresh = [(addresses[n], 1) for n in ("class2_support", "class2_state")]
fresh += [(d, 2) for d in backend.COMPUTE_SOURCE_NEW_ZERO_GLOBAL_PAGES]
fw = [wr(d, b) for d, b in fg["source_global_pages"].items()]
fw += [wr(addresses[n], b) for n, b in fg["firmware_objects"].items()]
fw += [wr(addresses[n] + o, b) for n, p in fg["firmware_patches"].items() for o, b in p]
chan_entry = g17g.build_channel_entry(tuple(
    addresses["state"] + compute.COMPUTE_CHANNEL_STATE_OFFSET + o for o in (0, 0x10, 0x20)),
    addresses["channel_ring"] + compute.COMPUTE_CHANNEL_RING_SLOT_OFFSET)
fw.append(wr(gi.PRIMARY_MAIN_ADDRESS + g17g.CHANNEL_TABLE_OFFSET + 8 * g17g.CHANNEL_ENTRY_SIZE, chan_entry))

# context 1
ctx_runs = runs(priv)
ctx_w = [wr(va, b) for va, b in sorted(fg["context1_writes"].items())]

# service records (27.3 grouping: slot zero already carries the initial opcode 0x15)
svc = g17g.build_first_compute_service_records()[2:]
svc_w = [wr(0, b) for b in svc]
ch = {name: gd.PRIMARY_CHANNELS[i] for name, i in (("ch8", 8), ("ch12", 12))}

# ---------------------------------------------------------------- waves (one command each), golden vectors
CMD = lambda n: (0x10001010000 + (n % 7) * 0x100000, 0x10001010000 + (n % 7) * 0x100000 + 0x30)  # noqa: E731


def wave_for(completed, addrs):
    gx.install("scratch", scratch_va=SCRATCH, tail=True, hwbuf_id=HWBUF, hwq_regs=37)
    try:
        w = compute_wave([CMD(completed)], completed, addrs, robustness_base=ROBUSTNESS)
    finally:
        gx.uninstall()
    return gx.g17x_wave(w, hwbuf_id=HWBUF, ss40="drop")


def serialize(w):
    out = bytearray()
    for tag, seq in ((1, w["high"]), (2, w["low"]), (3, w["release"])):
        for va, body in seq:
            body = bytes(body)
            out += struct.pack("<BQI", tag, va, len(body)) + body
    for va, flags in sorted(w["page_flags"].items()):
        out += struct.pack("<BQI", 4, va, flag_class(flags))
    out += struct.pack("<BQI", 5, w["final"], (w["epoch"] << 1) | int(w["recreate"]))
    rb, ra = w["retirement_before"], w["retirement_after"]
    out += struct.pack("<B7I", 6, *rb["channel"], rb["pointers"][0], rb["queue_limit"], ra["pointers"][0],
                       ra["queue_limit"])
    return bytes(out)


def fnv64(b):
    h = 0xcbf29ce484222325
    for x in b:
        h = ((h ^ x) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


N = 4200
hashes, full, high_pages, low_pages = [], {}, set(), set()
addrs = dict(addresses)
FULL_AT = (0, 1, 2, 126, 127, 128, 147, 253, 254, 4096)
for n in range(N):
    w = wave_for(n, addrs)
    s = serialize(w)
    hashes.append(fnv64(hashlib.sha256(s).digest()) if False else fnv64(s))
    if n in FULL_AT:
        full[n] = s
    high_pages |= {va & ~(PAGE - 1) for va, b in w["high"]} | {(va + len(b) - 1) & ~(PAGE - 1) for va, b in w["high"]}
    for va, b in w["low"]:
        assert PRIV_LO <= va and va + len(b) <= PRIV_HI, hex(va)
        low_pages |= {(va + o) & ~(PAGE - 1) for o in range(0, len(b), PAGE)}
    addrs = dict(w["addresses"])

base_rows = "\n".join(f"#define AGX_CW_{k.upper():<16} {v:#x}ULL" for k, v in sorted(addresses.items()))
hdr = f"""/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * GENERATED by gen_compute_h.py - do not edit.
 * Derived from Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only) object
 * builders with the validated G17X changes. Contains no Apple data and no per-machine data.
 */
#ifndef AGX_COMPUTE_TAB_H
#define AGX_COMPUTE_TAB_H

struct agx_cw_write {{ u64 va; u32 len; u32 nz_off; u32 nz_len; u32 blob_off; }};
struct agx_cw_qword {{ u64 va; u64 val; }};
struct agx_cw_page {{ u64 va; u32 flag_class; struct agx_cw_write body; }};
struct agx_cw_alias {{ u64 low; u64 high; }};
struct agx_cw_run {{ u64 va; u32 pages; }};

{base_rows}
#define AGX_CW_SCRATCH          {SCRATCH:#x}ULL
#define AGX_CW_ROBUSTNESS       {ROBUSTNESS:#x}ULL
#define AGX_CW_PREEMPT_ARENA    {PREEMPT_ARENA:#x}ULL
#define AGX_CW_HWBUF            {HWBUF}U
#define AGX_CW_CH8_STATE0       {ch['ch8'][0][0]:#x}ULL
#define AGX_CW_CH8_STATE1       {ch['ch8'][0][1]:#x}ULL
#define AGX_CW_CH8_STATE2       {ch['ch8'][0][2]:#x}ULL
#define AGX_CW_CH12_STATE0      {ch['ch12'][0][0]:#x}ULL
#define AGX_CW_CH12_STATE1      {ch['ch12'][0][1]:#x}ULL
#define AGX_CW_CH12_STATE2      {ch['ch12'][0][2]:#x}ULL
#define AGX_CW_CH12_RING        {ch['ch12'][1]:#x}ULL
#define AGX_CW_SERVICE_RECORD_SIZE {g17g.SERVICE_RECORD_SIZE:#x}U
#define AGX_CW_CH13_STATE0      {gd.PRIMARY_CHANNELS[13][0][0]:#x}ULL  /* report consumer; producer at +0x20 */
#define AGX_CW_CH13_REPORTS     {gd.PRIMARY_CHANNELS[13][0][1]:#x}ULL  /* 256 x 0x48 report records */
#define AGX_CW_REPORT_SIZE      0x48U
#define AGX_CW_PRIV_START       {PRIV_LO:#x}ULL
#define AGX_CW_PRIV_END         {PRIV_HI:#x}ULL

/* report credit pairs (host word, firmware peer = host + 0x20): channels 13/14, states 0 and 2, both mains */
static const u64 agx_cw_report_ack[] = {{
{chr(10).join(f"    {gd_ch[c][0][i]:#x}ULL," for gd_ch in (gd.PRIMARY_CHANNELS, gd.SECONDARY_CHANNELS) for c in (13, 14) for i in (0, 2))}
}};

static const struct agx_cw_qword agx_cw_pc_qwords[] = {{
{chr(10).join(f"    {{ {a:#x}ULL, {v:#x}ULL }}," for a, v in pcq)}
}};

static const struct agx_cw_page agx_cw_pc_pages[] = {{
{chr(10).join(f"    {{ {a:#x}ULL, {c}U, {{ {w[0]:#x}ULL, {w[1]:#x}U, {w[2]:#x}U, {w[3]:#x}U, {w[4]:#x}U }} }}," for a, c, w in pc_pages)}
}};

static const struct agx_cw_alias agx_cw_ctx0_aliases[] = {{
{chr(10).join(f"    {{ {lo:#x}ULL, {hi:#x}ULL }}," for lo, hi in ctx0)}
}};

static const struct {{ u64 va; u32 flag_class; }} agx_cw_fresh[] = {{
{chr(10).join(f"    {{ {a:#x}ULL, {c}U }}," for a, c in fresh)}
}};

static const u64 agx_cw_retired[] = {{
{chr(10).join(f"    {a:#x}ULL," for a in retired)}
}};

static const struct agx_cw_run agx_cw_ctx_runs[] = {{
{chr(10).join(f"    {{ {a:#x}ULL, {n}U }}," for a, n in ctx_runs)}
}};

{c_writes("agx_cw_uma", [uma])}
{c_writes("agx_cw_fw_writes", fw)}
{c_writes("agx_cw_ctx_writes", ctx_w)}
{c_writes("agx_cw_service", svc_w)}
static const u8 agx_cw_blob[{max(len(blob), 1)}] = {{
{chr(10).join("    " + ", ".join(f"0x{x:02x}" for x in blob[i:i + 16]) + "," for i in range(0, len(blob), 16))}
}};

#endif /* AGX_COMPUTE_TAB_H */
"""
open(f"{OUT}/agx_compute_tab.h", "w").write(hdr)

gold = ["/* GENERATED by gen_compute_h.py for test_host_compute.c - do not edit. GPL-2.0-only. */",
        "#define AGX_GOLD_N %d" % N,
        "static const unsigned long long agx_gold_hash[%d] = {" % N]
gold += ["    " + ", ".join(f"{h:#018x}ULL" for h in hashes[i:i + 4]) + "," for i in range(0, N, 4)]
gold.append("};")
gold.append("static const struct { unsigned n; unsigned len; const unsigned char *data; } agx_gold_full[] = {")
for n, s in full.items():
    gold.append(f'    {{ {n}, {len(s)}, (const unsigned char *)"' + "".join(f"\\x{x:02x}" for x in s) + '" },')
gold.append("};")
open(f"{OUT}/agx_compute_golden.h", "w").write("\n".join(gold) + "\n")

print(f"setup: pc_qwords {len(pcq)}, pc_pages {len(pc_pages)}, ctx0 aliases {len(ctx0)}, fresh {len(fresh)}, "
      f"fw writes {len(fw)}, ctx runs {len(ctx_runs)} ({len(priv)} pages), ctx writes {len(ctx_w)}, service "
      f"{len(svc_w)}, retired {len(retired)}, blob {len(blob)} bytes")
print(f"waves: {N} hashed, {len(full)} full; distinct high pages {len(high_pages)}, low pages {len(low_pages)}, "
      f"low pages outside setup {len(low_pages - priv)}")
