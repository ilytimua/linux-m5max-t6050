"""G17X (M5 Max, 4 clusters) changes to Gravity's G17G first-compute register program.

Source: macOS 27.3 (26C5035r) AGXG17X driver analysis + live 64-float add capture
(results/agx-compute-diff-273.txt, local only). Gravity's 40-write register program matches AGXG17X
write for write, with these verified differences:

  * the six scratch-relative registers sit at offsets about 4x larger (the per-cluster arrays scale with
    the cluster count: 0xF000 -> 0x3C000, 0x1E000 -> 0x78000), so the scratch area needs 32 pages,
    not Gravity's 8;
  * HardwareBufferID coupling (AGXCLChannelSKSM::generateRegisterList / submitBuffer and
    AGXUSCPrivMemFList::populateInitialFirmwareState): register 0x14028, shared_support +0x08
    (and class2_support +0x08), and selector-15 optional +0x46 must all carry the same HardwareBufferID
    (previously mode "full" forced 0x14028 and shared_support +0x08 to 0xB while optional +0x46 was 0);
  * registers 0x10201 / 0x10428 encode (context_id << 8) | low6 (0x800 on macOS because ctx=8; 0x100
    in Gravity matches ctx=1 and must not be overwritten);
  * the first 0x0A731 register write is 1 on G17X (applied in mode "full");
  * selector 0x10 (KSMKickQueueEntrySignal) is optional in submitBuffer and omitted when +0x460 is NULL.

The work item's unaligned final support structure (Gravity: shared-control pointer at 0xFB2, 0xB1000001
at 0xFBA, 0x80/0x66 at 0xFC4, zero-page pointer at 0xFCB, 2 at 0xFD3, u16 4 at 0xFDA) sits 6 bytes
earlier on G17X, the same on macOS 26.6 and 27.3 (verified in AGXCLChannelSKSM::submitBuffer):
pointer 0xFAC, 0x03000001 at 0xFB4, 3 at 0xFB8, 0xD9/0x01 at 0xFBF, pointer 0xFC5, then 2 at 0xFCD
and u16 0x20 at 0xFD4 (macOS 27.3 values). g17x_tail() rewrites it (install(tail=True)).

The scratch moves to a fresh, zeroed 32-page window that the G17G graph does not use (Gravity's 8-page
scratch also holds the queue context low page, which stays where it is). Values are register numbers and
offsets only; no Apple data. GPL-2.0, works on Gravity's GPL-2.0 drm-shim.
"""

import struct

PAGE = 0x4000
G17X_SCRATCH_PAGES = 32
G17X_SCRATCH_VA = 0x7201B00000  # free 0x80000 window in the G17G first-compute context-1 topology
G17X_SUITE_SCRATCH_VA = 0x7201C00000  # free 0x80000 window clear of PREEMPT_BASE (0x7201B00000) and PREEMPT_ARENA

# register: (G17G offset in Gravity, G17X offset seen on macOS)
SCRATCH_REGS = {
    0x10229: (0x1E800, 0x78800),
    0x140A8: (0x1F000, 0x7A800),
    0x10099: (0x0F405, 0x3C405),
    0x10091: (0x1E400, 0x78400),
    0x0A5C1: (0x00005, 0x00005),
    0x0A5C9: (0x0F000, 0x3C000),
}
MODES = ("scratch", "full", "off")
HWQ_REG_COUNTS = (37, 39, 40)
HWQ_REG_COUNT_OFF = 0x350
HWQ_REG_COUNT_SHIFT = 43
HWQ_REG_COUNT_MASK = 0x7F


def _check_hwq_regs(hwq_regs):
    val = int(hwq_regs)
    if val not in HWQ_REG_COUNTS:
        raise ValueError(f"hwq_regs {val} must be one of {HWQ_REG_COUNTS}")
    return val


def g17x_hwq_reg_count(queue_context, count):
    """Set the 7-bit KSM initial register count in queue_context +0x350 bits [49:43]."""
    count = _check_hwq_regs(count)
    d = bytearray(queue_context)
    if len(d) < HWQ_REG_COUNT_OFF + 8:
        raise ValueError("queue_context is too short")
    w = struct.unpack_from("<Q", d, HWQ_REG_COUNT_OFF)[0]
    old_count = (w >> HWQ_REG_COUNT_SHIFT) & HWQ_REG_COUNT_MASK
    if old_count != 37:
        raise ValueError(f"unexpected queue_context +0x350 register count {old_count}")
    w = (w & ~(HWQ_REG_COUNT_MASK << HWQ_REG_COUNT_SHIFT)) | (count << HWQ_REG_COUNT_SHIFT)
    struct.pack_into("<Q", d, HWQ_REG_COUNT_OFF, w)
    return bytes(d)


def _check_hwbuf_id(hwbuf_id):
    val = int(hwbuf_id)
    if not 0 <= val < 256:
        raise ValueError(f"hwbuf_id {val} must fit in 0..255")
    return val


# Resource area (register 0x1A510): the GPU keeps per-cluster state in front of the resource table.
# G17G (Gravity): 0x1A4D0..0x1A4E8 = resource + 0x1480..0x1498, table at +0x14A0.
# G17X (macOS 27.3 capture): resource + 0x2980..0x2998, table at +0x29A0 (same 3-page area). With
# Gravity's offsets a job that reaches a second cluster overwrites the table (run 23: UAT fault).
RES_REGS = (0x1A4D0, 0x1A4D8, 0x1A4E0, 0x1A4E8)
RES_G17G_BASE, RES_G17X_BASE = 0x1480, 0x2980
RES_SHIFT = RES_G17X_BASE - RES_G17G_BASE


def g17x_resource_page(body):
    """Move a Gravity resource area (table records from +0x1480) to the G17X offset +0x2980."""
    b = bytes(body)
    if any(b[:RES_G17G_BASE]):
        raise ValueError("resource area has data before the G17G table base")
    tail = b[RES_G17G_BASE:].rstrip(b"\0")
    out = bytearray(max(len(b), RES_G17X_BASE + len(tail)))
    out[RES_G17X_BASE:RES_G17X_BASE + len(tail)] = tail
    return bytes(out)


# Add-shader copies (0xC0 stride, one per dispatch). Compared with the macOS AGXG17X compiler output for the
# same kernel (add64, 26.6 and 27.3 captures, 1/4/16 encoders), Gravity's G17G program differs in four
# non-address bytes; the resource-record selector uses the same split encoding on both (byte +1 low seven
# bits, +2 on byte +4 per carry). Bytes +0x41/+0x68 are 4x Gravity's (cluster-count scaling, as scratch).
# The +4 field is four bits wide (bits [4:1]) and carries into byte +5 (+4); Gravity's builder ignores that
# wrap, so its copies from dispatch 27 on corrupt byte +4 (runs 22-24/29: UAT fault at VA 0x40).
SHADER_STRIDE = 0xC0
SHADER_MAGIC = bytes.fromhex("2ca00200")[:1]
G17G_SHADER_BYTES = {0x05: 0x08, 0x41: 0x03, 0x68: 0x04}
G17X_SHADER_CLUSTER_BYTES = {0x41: 0x0C, 0x68: 0x10}
G17X_SHADER_BYTES = {0x05: 0x04, **G17X_SHADER_CLUSTER_BYTES}
G17G_SEL_BASE, G17X_SEL_BASE = 0x12, 0x06
SHADER_MODES = ("wrap", "cluster", "macos", "nocall")
# "nocall" (v64 experiment): "macos" with the helper branch removed. The 8 bytes at +0x40 (`c7 0C 40 0e 00 00 00 00`,
# G17G `c7 03 ...`) are replaced by 4 x `06 00`, the filler the macOS compiler/driver pads code with (support region
# gaps, after the epilogue). Hypothesis under test: simple kernels need no support-region helper at all.
NOCALL_AT, NOCALL_LEN, NOCALL_FILL = 0x40, 8, bytes.fromhex("0600") * 4
ABSOLUTE_TABLE_MODES = ("macos", "nocall")       # shader immediate = table at +0x29A0 (absolute address)
G17X_HELPER_MODES = ("cluster", "macos", "nocall")


def g17x_shader_page(body, mode="wrap"):
    """Rewrite every Gravity add-shader copy in a program page.

    mode "wrap": keep Gravity's +0x14A0 resource base and +0x41/+0x68 bytes, carrying byte +4 [4:1] into +5.
    mode "cluster": keep Gravity's +0x14A0 resource base, apply the 4-cluster +0x41/+0x68 scaling (0x0C/0x10),
    and carry byte +4 into +5.
    mode "macos": relocate the full resource immediate by +RES_SHIFT (+0x1500, shifting +0x14A0 to +0x29A0
    across bytes +1/+4/+5 and u16 +6) and apply the 4-cluster +0x41/+0x68 scaling.
    """
    if mode not in SHADER_MODES:
        raise ValueError(f"shader mode {mode!r} must be one of {SHADER_MODES}")
    d = bytearray(body)
    copies = 0
    for k in range(0, len(d) - SHADER_STRIDE + 1, SHADER_STRIDE):
        if d[k] != 0x2C or not any(d[k:k + SHADER_STRIDE]):
            continue
        if any(d[k + o] != v for o, v in G17G_SHADER_BYTES.items()) or (d[k + 4] - G17G_SEL_BASE) % 2 \
                or d[k + 4] < G17G_SEL_BASE:
            raise ValueError(f"shader copy at +{k:#x} is not Gravity's G17G add shader")
        u16 = struct.unpack_from("<H", d, k + 6)[0]
        carry = (d[k + 4] - G17G_SEL_BASE) // 2
        imm = (u16 << 13) + RES_G17G_BASE + (d[k + 1] & 0x7F) + carry * 0x80
        if mode in ABSOLUTE_TABLE_MODES:
            imm += RES_SHIFT
        d[k + 1] = 0x80 | (imm & 0x7F)
        d[k + 4] = ((imm >> 7) & 0xF) << 1
        d[k + 5] = ((imm >> 11) & 0x3) << 2
        struct.pack_into("<H", d, k + 6, imm >> 13)
        if mode in G17X_HELPER_MODES:
            for o, v in G17X_SHADER_CLUSTER_BYTES.items():
                d[k + o] = v
        if mode == "nocall":
            call = bytes(d[k + NOCALL_AT:k + NOCALL_AT + NOCALL_LEN])
            if call != bytes.fromhex("c70c400e00000000"):
                raise ValueError(f"shader copy at +{k:#x}: helper branch not at +{NOCALL_AT:#x} ({call.hex()})")
            d[k + NOCALL_AT:k + NOCALL_AT + NOCALL_LEN] = NOCALL_FILL
        copies += 1
    if not copies:
        raise ValueError("no add-shader copy in page")
    return bytes(d)


def g17x_registers(registers, scratch, new_scratch, mode, hwbuf_id=0, res=False):
    """Rewrite a G17G register tuple (from build_compute_registers) for G17X."""
    hwbuf_id = _check_hwbuf_id(hwbuf_id)
    out, seen_a731 = [], False
    resource = dict(registers).get(0x1A510)
    for reg, val in registers:
        if res and reg in RES_REGS:
            want = resource + RES_G17G_BASE + 8 * RES_REGS.index(reg)
            if val != want:
                raise ValueError(f"register {reg:#x} is not resource+{want - resource:#x}")
            val += RES_SHIFT
        elif reg in SCRATCH_REGS:
            g_off, x_off = SCRATCH_REGS[reg]
            if val != scratch + g_off:
                raise ValueError(f"register {reg:#x} is not scratch+{g_off:#x}")
            val = new_scratch + x_off
        elif reg == 0x14028:
            val = hwbuf_id
        elif mode == "full" and reg == 0x0A731 and not seen_a731:
            val, seen_a731 = 1, True
        out.append((reg, val))
    return tuple(out)


G17G_TAIL = {"shared": 0xFB2, "word": 0xFBA, "zero": 0xFCB}
G17X_TAIL = {"shared": 0xFAC, "word": 0xFB4, "zero": 0xFC5}
TAIL_START, TAIL_END = 0xFA0, 0x1000


def g17x_tail(descriptor):
    """Move the G17G work-item tail (Gravity's build_compute_descriptor) to the G17X layout."""
    d = bytearray(descriptor)
    shared = int.from_bytes(d[0xFB2:0xFBA], "little")
    zero = int.from_bytes(d[0xFCB:0xFD3], "little")
    if (int.from_bytes(d[0xFBA:0xFBE], "little") != 0xB1000001 or d[0xFC4] != 0x80 or d[0xFC5] != 0x66
            or d[0xFD3] != 2 or int.from_bytes(d[0xFDA:0xFDC], "little") != 4 or any(d[TAIL_START:0xFB2])):
        raise ValueError("descriptor tail is not Gravity's G17G layout")
    d[TAIL_START:TAIL_END] = bytes(TAIL_END - TAIL_START)
    d[0xFAC:0xFB4] = shared.to_bytes(8, "little")
    d[0xFB4:0xFB8] = (0x03000001).to_bytes(4, "little")
    d[0xFB8] = 0x03
    d[0xFBF] = 0xD9
    d[0xFC0] = 0x01
    d[0xFC5:0xFCD] = zero.to_bytes(8, "little")
    d[0xFCD] = 0x02
    d[0xFD4:0xFD6] = (0x20).to_bytes(2, "little")
    return bytes(d)


# Shared-support object (the work item's tail points at it; class2_support has the same layout).
# G17G (Gravity graph): 0x00 ordinal, 0x10 1, 0x14 u64 address-list base, 0x1C size 0x80000,
# 0x24/0x2C 0x1600 (or 0x1A00), 0x30 u64 client state, 0x48 0x58/0x68, 0x4C u64 firmware state, 0x60 2.
# G17X (macOS 26.6 and 27.3 layout): 0x00 ordinal/constant, 0x08 = register 0x14028's value,
# 0x0C 2, 0x10 2, 0x14 page-list VA, 0x1C page-list entry capacity, 0x20 head, 0x24 tail, 0x28 empty,
# 0x2C populated 4 KiB entries, 0x30 backup block list VA, 0x38/0x3C/0x68 block count,
# 0x40 4 KiB pages per backing block, 0x50 backup list VA again, 0x6C firmware state, 0x7C 1, 0x80 2.
# Note: parameters at +0x1C/+0x24/+0x2C/+0x40 must match the actual mapped pool size (Gravity populates
# 11 * 2 MiB = 0x1600 4 KiB entries inside a 0x80000-entry ring, 0x200 4 KiB pages per block).
# --g17x-ss0: G17X shared support +0x00. Default 0x18 keeps +0x00 constant across submits while
# firmware tracks completion at +0x74; None restores Gravity's per-work ordinal writes.
UMA_DESC_BASE = 0xFFFFFC20015F0000
UMA_DESC_STRIDE = 0x40
BACKUP_LIST_VA = 0x7200408000
G17X_FLIST_CAP = 0x80000
G17X_FLIST_COUNT = 0x1600
G17X_BLOCK_4K_PAGES = 0x200
G17X_BLOCK_COUNT = 0xB
SS0 = 0x18


def g17x_shared_support(body, reg_14028=0):
    g = bytes(body)
    u32 = lambda o: struct.unpack_from("<I", g, o)[0]  # noqa: E731
    u64 = lambda o: struct.unpack_from("<Q", g, o)[0]  # noqa: E731
    if u32(0x1C) != 0x80000 or u32(0x48) not in (0x58, 0x68) or u32(0x60) != 2 or not u64(0x14) or not u64(0x4C):
        raise ValueError("shared support is not Gravity's G17G layout")
    d = bytearray(len(g))
    struct.pack_into("<I", d, 0x00, u32(0x00) if SS0 is None else SS0)
    struct.pack_into("<I", d, 0x08, reg_14028)
    struct.pack_into("<I", d, 0x0C, 2)
    struct.pack_into("<I", d, 0x10, 2)
    struct.pack_into("<Q", d, 0x14, u64(0x14))
    struct.pack_into("<I", d, 0x1C, G17X_FLIST_CAP)
    struct.pack_into("<I", d, 0x24, G17X_FLIST_COUNT)
    struct.pack_into("<I", d, 0x2C, G17X_FLIST_COUNT)
    struct.pack_into("<Q", d, 0x30, u64(0x30))
    struct.pack_into("<I", d, 0x38, G17X_BLOCK_COUNT)
    struct.pack_into("<I", d, 0x3C, G17X_BLOCK_COUNT)
    struct.pack_into("<I", d, 0x40, G17X_BLOCK_4K_PAGES)
    struct.pack_into("<Q", d, 0x50, u64(0x30))
    struct.pack_into("<I", d, 0x68, G17X_BLOCK_COUNT)
    struct.pack_into("<Q", d, 0x6C, u64(0x4C))
    struct.pack_into("<I", d, 0x7C, 1)
    struct.pack_into("<I", d, 0x80, 2)
    if any(g[0x84:0x400]):
        raise ValueError("shared support has data past 0x84")
    d[0x400:] = g[0x400:]
    return bytes(d)


def g17x_uma_descriptor(shared_support):
    """Build the 64-byte G17X UMA page-pool descriptor from a converted shared_support object."""
    s = bytes(shared_support)
    if len(s) < 0x84:
        raise ValueError("shared_support object too short for UMA descriptor")
    u32 = lambda o: struct.unpack_from("<I", s, o)[0]  # noqa: E731
    u64 = lambda o: struct.unpack_from("<Q", s, o)[0]  # noqa: E731
    q0 = (u64(0x14) >> 7) | (u32(0x28) << 61)
    q1 = u64(0x20)
    q2 = (u32(0x1C) << 32) | u32(0x2C)
    q3 = 0
    q4 = (u32(0x40) << 44) | (u64(0x30) >> 6)
    q5 = u32(0x3C) | (u32(0x44) << 31)
    q6 = u32(0x48)
    q7 = u32(0x38) | (u32(0x4C) << 32)
    return struct.pack("<8Q", q0, q1, q2, q3, q4, q5, q6, q7)


def g17x_backup_page_list(body):
    """Convert Gravity's stride-0x40 tagged operand table to G17X's dense stride-8 block VA list."""
    src = bytes(body)
    if len(src) < G17X_BLOCK_COUNT * 0x40:
        raise ValueError("backup page list buffer too short")
    out = bytearray(len(src))
    for i in range(G17X_BLOCK_COUNT):
        entry = struct.unpack_from("<Q", src, i * 0x40)[0]
        va = entry & 0xFFFFFFFFF000
        if not va or (entry & 0xFFFFFFFFFFFF) != va:
            raise ValueError(f"backup page list entry {i} ({entry:#x}) is not Gravity's stride-0x40 layout")
        struct.pack_into("<Q", out, i * 8, va)
    if any(src[G17X_BLOCK_COUNT * 0x40:]):
        raise ValueError("backup page list has unexpected trailing entries")
    return bytes(out)


def g17x_optional(body, hwbuf_id=0):
    """Patch selector-15 optional record +0x46 to match the HardwareBufferID in 0x14028 and shared_support +0x08."""
    hwbuf_id = _check_hwbuf_id(hwbuf_id)
    d = bytearray(body)
    if len(d) < 0x4A or struct.unpack_from("<I", d, 0)[0] != 0x0F:
        raise ValueError("optional object is not selector 15")
    struct.pack_into("<I", d, 0x46, hwbuf_id)
    return bytes(d)


def g17x_shared_objects(graph, hwbuf_id=0):
    """Convert shared_support, class2_support, optional +0x46, backup list, and build the G17X UMA descriptor."""
    hwbuf_id = _check_hwbuf_id(hwbuf_id)
    va = graph["addresses"]["shared_support"]
    page = va & ~(PAGE - 1)
    sg = graph["source_global_pages"]
    body = bytes(sg[page])
    off = va - page
    ss_bytes = g17x_shared_support(body[off:off + 0x400], hwbuf_id)
    sg[page] = body[:off] + ss_bytes + body[off + 0x400:]
    fo = graph["firmware_objects"]
    fo["class2_support"] = g17x_shared_support(fo["class2_support"], hwbuf_id)
    if "optional" in fo:
        fo["optional"] = g17x_optional(fo["optional"], hwbuf_id)
    cw = graph.get("context1_writes")
    if cw is not None and BACKUP_LIST_VA in cw:
        cw[BACKUP_LIST_VA] = g17x_backup_page_list(cw[BACKUP_LIST_VA])
    graph["g17x_uma_desc"] = g17x_uma_descriptor(ss_bytes)
    return graph

# Pipeline-support page (context 1, read-only, 0x10000000000). The add shader branches to a compiler
# helper program on this page; the second byte of its `c7 XX ...` instruction is the helper's offset
# bits [15:8] (low byte 0xC0). Gravity's G17G shader has c7 03 -> helper at +0x3C0 (the 48-byte record
# Gravity places there). The macOS AGXG17X compiler emits c7 0C for every kernel (oracle-266: add2..add9,
# regs, tgmem, tgdyn; and 27.3 add64), and the macOS support region holds the same 48-byte helper at
# +0xCC0. Our page had zeros there: the G17X shader ran zeros up to the end of the 4 mapped pages and
# faulted at 0x10000010000 (runs 30, 63, 64). "reloc" copies Gravity's helper to +0xCC0 as well.
SUPPORT_DVA = 0x10000000000
SUPPORT_HELPER_G17G, SUPPORT_HELPER_G17X, SUPPORT_HELPER_LEN = 0x3C0, 0xCC0, 0x30


def g17x_support_page(body):
    """Copy the G17G helper program (+0x3C0) to the G17X offset (+0xCC0); keep everything else."""
    d = bytearray(body)
    helper = bytes(d[SUPPORT_HELPER_G17G:SUPPORT_HELPER_G17G + SUPPORT_HELPER_LEN])
    if len(d) < SUPPORT_HELPER_G17X + SUPPORT_HELPER_LEN or not any(helper) or helper[-2:] != bytes.fromhex("0e00"):
        raise ValueError("pipeline-support page has no G17G helper at +0x3C0")
    tgt = d[SUPPORT_HELPER_G17X:SUPPORT_HELPER_G17X + SUPPORT_HELPER_LEN]
    if any(tgt) and bytes(tgt) != helper:
        raise ValueError("pipeline-support page +0xCC0 is already used")
    d[SUPPORT_HELPER_G17X:SUPPORT_HELPER_G17X + SUPPORT_HELPER_LEN] = helper
    return bytes(d)


SUPPORT_MODES = ("reloc", "blocks", "macos", "zero")
SUPPORT_REC_G17G, SUPPORT_REC_LEN = 0x2A0, 0x10
# macOS G17X region: eight 0x100 blocks at +0x400..+0xB00, each ending with two copies of Gravity's
# 16-byte record at block +0xA0/+0xB0 (Gravity's G17G page keeps one at +0x2A0).
SUPPORT_G17X_RECS = tuple(0x400 + 0x100 * b + o for b in range(8) for o in (0xA0, 0xB0))
SUPPORT_PAGES = 4


def g17x_support_blocks(body):
    """reloc plus Gravity's record at every G17X block position (+0x4A0/+0x4B0 .. +0xBA0/+0xBB0)."""
    d = bytearray(g17x_support_page(body))
    rec = bytes(d[SUPPORT_REC_G17G:SUPPORT_REC_G17G + SUPPORT_REC_LEN])
    if not any(rec):
        raise ValueError("pipeline-support page has no G17G record at +0x2A0")
    for o in SUPPORT_G17X_RECS:
        if any(d[o:o + SUPPORT_REC_LEN]):
            raise ValueError(f"pipeline-support page +{o:#x} is already used")
        d[o:o + SUPPORT_REC_LEN] = rec
    return bytes(d)


def g17x_support_image_pages(body, image):
    """The full macOS G17X support region (local file, 4 pages) after checking it holds Gravity's records."""
    image = bytes(image)
    if len(image) != SUPPORT_PAGES * PAGE:
        raise ValueError(f"support image must be {SUPPORT_PAGES * PAGE:#x} bytes")
    g = bytes(body)
    helper = g[SUPPORT_HELPER_G17G:SUPPORT_HELPER_G17G + SUPPORT_HELPER_LEN]
    rec = g[SUPPORT_REC_G17G:SUPPORT_REC_G17G + SUPPORT_REC_LEN]
    if image[SUPPORT_HELPER_G17X:SUPPORT_HELPER_G17X + SUPPORT_HELPER_LEN] != helper or \
            any(image[o:o + SUPPORT_REC_LEN] != rec for o in SUPPORT_G17X_RECS):
        raise ValueError("support image is not the G17X layout of Gravity's records")
    return [image[i * PAGE:(i + 1) * PAGE] for i in range(SUPPORT_PAGES)]


def g17x_support_writes(writes, shader_mode, support="reloc", image=None):
    """Apply the G17X pipeline-support layout to a context1_writes dict when the shader uses c7 0C.

    support "reloc": helper copied to +0xCC0; "blocks": also the record at the 16 G17X block positions;
    "macos": all 4 pages from `image` (the macOS region, local only). Returns the mode applied or False."""
    if support not in SUPPORT_MODES:
        raise ValueError(f"support mode {support!r} must be one of {SUPPORT_MODES}")
    if shader_mode not in G17X_HELPER_MODES or SUPPORT_DVA not in writes:
        return False
    if support == "zero":
        # v64: the whole region empty (all 4 pages mapped, zero): no Apple or Gravity bytes at all
        for i in range(SUPPORT_PAGES):
            writes[SUPPORT_DVA + i * PAGE] = bytes(PAGE)
    elif support == "macos":
        if image is None:
            raise ValueError("support mode macos needs the region image")
        for i, page in enumerate(g17x_support_image_pages(writes[SUPPORT_DVA], image)):
            writes[SUPPORT_DVA + i * PAGE] = page
    elif support == "blocks":
        writes[SUPPORT_DVA] = g17x_support_blocks(writes[SUPPORT_DVA])
    else:
        writes[SUPPORT_DVA] = g17x_support_page(writes[SUPPORT_DVA])
    return support


def install(mode="scratch", scratch_va=G17X_SCRATCH_VA, tail=True, hwbuf_id=0, hwq_regs=37, res=True,
            shader=True, support="reloc", support_image=None):
    """Patch Gravity's builder; returns finish(graph) to call on the built graph (or None for "off")."""
    if mode not in MODES:
        raise ValueError(mode)
    hwbuf_id = _check_hwbuf_id(hwbuf_id)
    hwq_regs = _check_hwq_regs(hwq_regs)
    if mode == "off":
        if not tail and hwq_regs == 37:
            return None

        def finish_tail_only(graph):
            if tail:
                graph["firmware_objects"]["descriptor"] = g17x_tail(graph["firmware_objects"]["descriptor"])
                g17x_shared_objects(graph, hwbuf_id)
            if hwq_regs != 37:
                fo = graph["firmware_objects"]
                fo["queue_context"] = g17x_hwq_reg_count(fo["queue_context"], hwq_regs)
            graph["g17x_tail"] = bool(tail)
            graph["g17x_hwbuf_id"] = hwbuf_id
            graph["g17x_hwq_regs"] = hwq_regs
            return graph
        return finish_tail_only
    from m1n1.drm_shim import g17g_compute
    orig = getattr(g17g_compute.build_compute_registers, "_g17x_orig", g17g_compute.build_compute_registers)

    def build(*args, **kw):
        regs = orig(*args, **kw)
        scratch = kw["scratch"] if "scratch" in kw else args[3]
        return g17x_registers(regs, scratch, scratch_va, mode, hwbuf_id=hwbuf_id, res=res)
    build._g17x_orig = orig
    g17g_compute.build_compute_registers = build

    def finish(graph):
        pages = [scratch_va + i * PAGE for i in range(G17X_SCRATCH_PAGES)]
        dvas = set(map(int, graph["context1_dvas"]))
        if dvas & set(pages):
            raise ValueError("G17X scratch window overlaps the graph topology")
        graph["context1_dvas"] = tuple(sorted(dvas | set(pages)))
        if "private_dvas" in graph:
            graph["private_dvas"] = tuple(sorted(set(map(int, graph["private_dvas"])) | set(pages)))
        graph["context1_writes"][scratch_va] = bytes(G17X_SCRATCH_PAGES * PAGE)
        graph["g17x_scratch"] = (scratch_va, G17X_SCRATCH_PAGES, mode)
        graph["g17x_res"] = bool(res)
        graph["g17x_shader"] = (shader if isinstance(shader, str) else "wrap") if shader else False
        if shader:
            smode = shader if isinstance(shader, str) else "wrap"
            for addr in graph.get("shader_addresses", ()):
                if addr in graph["context1_writes"]:
                    graph["context1_writes"][addr] = g17x_shader_page(graph["context1_writes"][addr], smode)
            graph["g17x_support"] = g17x_support_writes(graph["context1_writes"], smode, support, support_image)
        if res:
            cw = graph["context1_writes"]
            for addr in graph.get("resource_addresses", ()):
                if addr not in cw:
                    raise ValueError(f"resource area {addr:#x} not in context1_writes")
                cw[addr] = g17x_resource_page(cw[addr])
        if tail:
            graph["firmware_objects"]["descriptor"] = g17x_tail(graph["firmware_objects"]["descriptor"])
            g17x_shared_objects(graph, hwbuf_id)
        if hwq_regs != 37:
            fo = graph["firmware_objects"]
            fo["queue_context"] = g17x_hwq_reg_count(fo["queue_context"], hwq_regs)
        graph["g17x_tail"] = bool(tail)
        graph["g17x_hwbuf_id"] = hwbuf_id
        graph["g17x_hwq_regs"] = hwq_regs
        return graph
    return finish


def uninstall():
    from m1n1.drm_shim import g17g_compute
    orig = getattr(g17g_compute.build_compute_registers, "_g17x_orig", None)
    if orig:
        g17g_compute.build_compute_registers = orig


SS40_MODES = ("drop", "shift", "keep")


def g17x_wave(wave, hwbuf_id=0, ss40="drop"):
    """Patch a compute_wave dict for G17X (descriptor tails, shared_support updates, queue_support)."""
    if ss40 not in SS40_MODES:
        raise ValueError(f"ss40 mode {ss40!r} must be one of {SS40_MODES}")
    hwbuf_id = _check_hwbuf_id(hwbuf_id)
    ss_0 = wave["addresses"]["shared_support"]
    ss_40 = ss_0 + 0x40
    qsup = wave["addresses"].get("queue_support")

    def _patch_writes(writes):
        out = []
        for addr, body in writes:
            if (len(body) == 0x1000 and struct.unpack_from("<I", body, 0)[0] == 3
                    and struct.unpack_from("<4H", body, 0x18) == (0x25, 0x27, 0x27, 0x28)):
                body = g17x_tail(body)
            elif addr == ss_0 and len(body) == 8 and SS0 is not None:
                continue  # keep shared_support +0x00 constant across submits
            elif addr == ss_40 and len(body) == 8:
                # Gravity's continuation writes G17G shared_support +0x40 (u64; +0x44 = published).
                # On G17X +0x40 holds block_4k_pages and +0x64 is a firmware-owned state enum;
                # "drop" (default) omits this write so host never overwrites +0x40 or +0x64.
                if ss40 == "drop":
                    continue
                if ss40 == "shift":
                    addr = ss_40 + 0x20
                else:
                    val = struct.unpack("<Q", body)[0]
                    body = struct.pack("<II", G17X_BLOCK_4K_PAGES, val >> 32)
            elif qsup is not None and addr == qsup and len(body) >= 0x400 and any(body[:0x400]):
                # (a recreated queue first zero-fills the whole page; only the built object is converted)
                body = g17x_shared_support(body, hwbuf_id)
            out.append((addr, body))
        return tuple(out)

    patched = dict(wave)
    patched["high"] = _patch_writes(wave["high"])
    patched["low"] = _patch_writes(wave["low"])
    return patched
