# SPDX-License-Identifier: GPL-2.0-only
"""G17X (T6050, M5 Max) pre-init data in the Gravity G17G backend's firmware VA layout.

Derived from GravityLinux m1n1 `PUBLIC_m5_drm_shim_27.3` (proxyclient/m1n1/drm_shim/g17g_initdata.py,
g17g_defaults.py, g17g_uat.py): GPL-2.0, attribution kept. Local only (see README.md).

What is the same as G17G (checked against this machine's macOS 26C5035r InitData dump):
  * roots (0xB8/0xC8) and main configs (0x600): same format; only the root version words differ;
  * HWDATA bytes 0x0..0x1088 incl. chip id at +0xFB0, header addresses +0x20/+0x28, register-record
    array at +0x640 (60 x 0x28, VA scheme 0xFFFFFC2180xxxxxx), perf tables at +0x10E0..;
  * firmware VAs: macOS on G17X allocates the same objects at (nearly) the same DVAs.
What differs:
  * HWDATA is 0x2850 bytes (G17G 27.3: 0x3EF4); the tail is 8 bytes later than G17G 27.3: region
    records at +0x273C (G17G +0x2734), the two buffer addresses at +0x27D8/+0x27E0;
  * HWDATA +0xFA0 holds a pointer (0xFFFFFC20001C8000, a page Gravity already maps; G17G: 0);
  * the secondary main config's +0x481 object is 0x12728 bytes (G17G ~0x7180). It no longer fits
    between the address-array objects, so it is relocated to its own run (OBJ481_ADDRESS).

Inputs that are per-machine calibration are never embedded here: the HWDATA and +0x481 images come
from this machine's macOS dump on the ESP (agx-initdata/, local only) and the perf tables from the
live ADT at run time.
"""
import os
import struct

from m1n1.drm_shim import g17g_defaults, g17g_initdata as gi, g17g_uat

GRANULE = gi.GRANULE
ROOT_VERSION_G17X = (0x04C0, 0x8728, 0x4339, 0x0C8E)

TEMPLATE_DIR = os.environ.get("AGX_INITDATA_DIR", "/mnt/esp/j714c/agx-initdata")
TEMPLATE_HWDATA = ("hwdata0.bin", 0x2850)
TEMPLATE_OBJ481 = ("hwd_gfx1_481.bin", 0x12728)

HWDATA_SIZE = 0x2850
HWDATA_HEADER_PA_30 = 0x30          # probe: macOS leaves it 0
HWDATA_FA0 = 0xFA0                  # G17X-only pointer; dedicated page (not dispatch_a 0x1C8000)
HWDATA_FA0_VA = 0xFFFFFC20C0A1C000
HWDATA_KSM_HOST_MODE = 0x2730       # G[0x109e1c]: 0 = tag 15 programs KSM slot directly, 1 = macOS host-programmed
HWDATA_REGION_RECORDS = 0x273C
HWDATA_ADDRESS_27A4 = 0x27D8        # Gravity field names; the buffer + 0x8000
HWDATA_ADDRESS_27AC = 0x27E0        # the buffer
# perf block (offsets as in gpu-init-probe v50 and G17G's HWDATA_FREQUENCY_TABLE/CORE/MEMORY)
PERF_COUNT, PERF_FREQ, PERF_VOLT, PERF_SRAM, PERF_PCT = 0x10E0, 0x10E4, 0x1124, 0x1524, 0x1A24
PERF_MAX = 16

OBJ481_ADDRESS = 0xFFFFFC20C0A00000  # free in Gravity's layout (its runtime uses ..C0904000, C1000000..)
OBJ481_PAGES = (TEMPLATE_OBJ481[1] + GRANULE - 1) // GRANULE
OBJ481_11A4C_VA = 0xFFFFFC20C0A20000  # dedicated 8-page buffer (not dispatch_b 0xFFFFFC20C07D8000)
OBJ481_11A4C_PAGES = 8
OBJ481_TEMPLATE_POINTERS = {0x8284: 0xFFFFFC20001978C0, 0x11A4C: 0xFFFFFC20C07D8000}
OBJ481_POINTERS = {0x8284: 0xFFFFFC20001978C0, 0x11A4C: OBJ481_11A4C_VA}

# G17G closure/auxiliary pages that hold the G17G +0x481 object (C078D380..C0794500). On G17X
# that object lives at OBJ481_ADDRESS, so their G17G constants are not seeded.
G17G_OBJ481_PAGES = (0xFFFFFC20C078C000, 0xFFFFFC20C0790000)
# "AP busy" word for the G17X GFX1 firmware (compute run 4, 2026-12-06): with work pending, the
# secondary sets +0x784 of the object at secondary root +0xB8 and reads the u32 that +0x788 points
# to; nonzero = clear the flag and back off, zero = proceed (branch f278); a NULL pointer faults
# (FAR 0). The kext fills +0x788 on macOS. Run 5 with 1 (busy): no crash, but after the kick the
# secondary looped (event 0x42 every ~1.3 ms) and the work never completed, so the default is 0.
AP_WORD_VA = 0xFFFFFC20C0A18000  # after the relocated +0x481 object (C0A00000..C0A14000)
AP_WORD_POINTER_OFFSET = 0x788
G17G_OBJ481_TAIL = (0xFFFFFC20C0794000, 0x500)  # page, bytes of that page inside the G17G object


class G17XInitDataError(ValueError):
    pass


def load_templates(directory=TEMPLATE_DIR):
    out = {}
    for key, (name, size) in (("hwdata", TEMPLATE_HWDATA), ("obj481", TEMPLATE_OBJ481)):
        path = os.path.join(directory, name)
        with open(path, "rb") as f:
            data = f.read()
        if len(data) != size:
            raise G17XInitDataError(f"{path}: {len(data):#x} bytes, expected {size:#x}")
        out[key] = data
    return out


# --- perf tables from the ADT (gpu-init-probe build_perf_table / perf_hwdata0_bytes) ----------
def perf_from_adt(sgx):
    """{nstates, ntables, freq[16], volt[16][16], sram[16][16]} from the /arm-io/sgx node."""
    nstates = int(sgx.gpu_num_perf_states) + 1
    ntables = int(sgx.perf_state_table_count)
    if not (1 <= nstates <= PERF_MAX and 1 <= ntables <= PERF_MAX):
        raise G17XInitDataError(f"perf table shape {nstates}x{ntables} out of range")
    freq = [0] * PERF_MAX
    volt = [[0] * PERF_MAX for _ in range(PERF_MAX)]
    sram = [[0] * PERF_MAX for _ in range(PERF_MAX)]
    for prop, dst, required in (("perf_states", volt, True), ("perf_states_sram", sram, False)):
        states = getattr(sgx, prop, None)
        if states is None:
            if required:
                raise G17XInitDataError("no perf-states in sgx")
            continue
        if len(states) < nstates * ntables:
            raise G17XInitDataError(f"{prop}: {len(states)} entries < {nstates}x{ntables}")
        for t in range(ntables):
            for st in range(nstates):
                e = states[t * nstates + st]
                freq[st] = int(e.freq)
                dst[st][t] = int(e.volt)
        for st in range(nstates):
            for t in range(PERF_MAX):
                if dst[st][t] == 0:
                    dst[st][t] = dst[st][0]
    return {"nstates": nstates, "ntables": ntables, "freq": freq, "volt": volt, "sram": sram}


def perf_block(perf):
    """HWDATA +0x10E0..+0x1A64 as AGXFirmware::initPowerAndPerformanceData writes it."""
    n, freq = perf["nstates"], perf["freq"]
    blob = bytearray(PERF_PCT + 0x40 - PERF_COUNT)

    def put32(off, val):
        struct.pack_into("<I", blob, off - PERF_COUNT, val & 0xFFFFFFFF)
    put32(PERF_COUNT, n - 1)
    for st in range(PERF_MAX):
        put32(PERF_FREQ + st * 4, (freq[st] * 0x431BDE83) >> 50)  # Hz -> MHz like the kext
        for t in range(PERF_MAX):
            put32(PERF_VOLT + st * 0x40 + t * 4, perf["volt"][st][t])
            put32(PERF_SRAM + st * 0x40 + t * 4, perf["sram"][st][t])
    f0, fmax = freq[0], freq[n - 1]
    for i in range(n - 1):
        pct = (freq[i] - f0) * 100.0 / (fmax - f0) if fmax != f0 else 0.0
        struct.pack_into("<f", blob, PERF_PCT - PERF_COUNT + i * 4, pct)
    struct.pack_into("<f", blob, PERF_PCT - PERF_COUNT + (n - 1) * 4, 100.0)
    return bytes(blob)


# --- HWDATA --------------------------------------------------------------------------------------
def register_records_from_template(hwdata):
    """The 60 T6050 register-map records exactly as macOS wrote them (feed Gravity's I/O recipe)."""
    return tuple(
        gi.parse_register_record(hwdata[gi.HWDATA_REGISTER_ARRAY + i * gi.HWDATA_REGISTER_RECORD_SIZE:
                                        gi.HWDATA_REGISTER_ARRAY + (i + 1) * gi.HWDATA_REGISTER_RECORD_SIZE])
        for i in range(gi.HWDATA_REGISTER_RECORD_COUNT))


def build_hwdata_g17x(template, fields, perf=None, hwd0_2730=0):
    """perf=None keeps the kext's own perf block from the template (default: it is what macOS wrote
    on this machine). A perf dict from perf_from_adt rebuilds it the gpu-init-probe v50 way, which
    differs from the kext in the SRAM table (+0x1524), the scale table (+0x1964) and both relative
    tables (+0x19E4, +0x1A28; the probe writes one percent table at +0x1A24).
    hwd0_2730=0 lets firmware selector 15 program KSM slot 0 directly (macOS template has 1)."""
    if len(template) != HWDATA_SIZE:
        raise G17XInitDataError("G17X HWDATA template has the wrong size")
    if struct.unpack_from("<I", template, gi.HWDATA_CHIP_ID)[0] != 0x6050:
        raise G17XInitDataError("HWDATA template is not from a T6050")
    data = bytearray(template)
    struct.pack_into("<Q", data, gi.HWDATA_HEADER_ADDRESS_20, fields["header_address_20"])
    struct.pack_into("<Q", data, gi.HWDATA_HEADER_ADDRESS_28, fields["header_address_28"])
    struct.pack_into("<Q", data, HWDATA_HEADER_PA_30, 0)
    for i, rec in enumerate(fields["register_records"]):
        off = gi.HWDATA_REGISTER_ARRAY + i * gi.HWDATA_REGISTER_RECORD_SIZE
        data[off:off + gi.HWDATA_REGISTER_RECORD_SIZE] = gi.build_register_record(**rec)
    struct.pack_into("<Q", data, HWDATA_FA0, HWDATA_FA0_VA)
    if perf is not None:
        block = perf_block(perf)
        data[PERF_COUNT:PERF_COUNT + len(block)] = block
    if hwd0_2730 is not None:
        struct.pack_into("<I", data, HWDATA_KSM_HOST_MODE, int(hwd0_2730))
    for i, rec in enumerate(fields["region_records"]):
        off = HWDATA_REGION_RECORDS + i * gi.HWDATA_REGION_RECORD_SIZE
        data[off:off + gi.HWDATA_REGION_RECORD_SIZE] = gi.build_region_record(**rec)
    struct.pack_into("<Q", data, HWDATA_ADDRESS_27A4, fields["address_27a4"])
    struct.pack_into("<Q", data, HWDATA_ADDRESS_27AC, fields["address_27ac"])
    return bytes(data)


def parse_hwdata_g17x(data):
    """The fields build_hwdata_g17x sets (for round-trip checks)."""
    q = lambda off: struct.unpack_from("<Q", data, off)[0]
    return {
        "header_address_20": q(gi.HWDATA_HEADER_ADDRESS_20),
        "header_address_28": q(gi.HWDATA_HEADER_ADDRESS_28),
        "register_records": register_records_from_template(data),
        "region_records": tuple(
            gi.parse_region_record(data[HWDATA_REGION_RECORDS + i * 0x20:HWDATA_REGION_RECORDS + (i + 1) * 0x20])
            for i in range(gi.HWDATA_REGION_RECORD_COUNT)),
        "address_27a4": q(HWDATA_ADDRESS_27A4),
        "address_27ac": q(HWDATA_ADDRESS_27AC),
        "fa0": q(HWDATA_FA0),
        "hwd0_2730": struct.unpack_from("<I", data, HWDATA_KSM_HOST_MODE)[0],
        "chip_id": struct.unpack_from("<I", data, gi.HWDATA_CHIP_ID)[0],
    }


def build_obj481_g17x(template):
    data = bytearray(template)
    for off, want in OBJ481_TEMPLATE_POINTERS.items():
        old = struct.unpack_from("<Q", data, off)[0]
        if old != want:
            raise G17XInitDataError(f"+0x481 template pointer +{off:#x} is not the expected macOS VA")
        struct.pack_into("<Q", data, off, OBJ481_POINTERS[off])
    return bytes(data)


def _build_hwdata_from_rules(fields, templates, builder, hwd0_2730, power=None):
    import g17x_initdata_build as B
    import g17x_initdata_chip as chip

    hw = fields["hwdata_fields"]
    if hwd0_2730 is None:
        if templates is None:
            raise G17XInitDataError("--hwd0-2730 template requires templates")
        ksm_mode = struct.unpack_from("<I", templates["hwdata"], HWDATA_KSM_HOST_MODE)[0]
    else:
        ksm_mode = int(hwd0_2730)
    host = {
        "header_address_20": hw["header_address_20"],
        "header_address_28": hw["header_address_28"],
        "register_records": hw["register_records"],
        "region_records": hw["region_records"],
        "address_27d8": hw["address_27a4"],
        "address_27e0": hw["address_27ac"],
        "fa0": HWDATA_FA0_VA,
        "ksm_host_mode": ksm_mode,
    }
    ref = None if (templates is None or power is not None) else templates["hwdata"]
    return B.build_hwdata(builder["sgx"], host, chip, reference=ref,
                        gravity_constants=gi.HWDATA_CONSTANTS, leakage=builder.get("leakage"),
                        cores_per_cluster=builder.get("cores_per_cluster"), power=power)


def _build_obj481_from_rules(templates, builder, power=None):
    import g17x_initdata_build as B
    import g17x_initdata_chip as chip

    host_ob = {
        "addr_8284": OBJ481_POINTERS[0x8284],
        "addr_11a4c": OBJ481_POINTERS[0x11A4C],
        "boot_time": builder.get("boot_time", 0),
    }
    max_power = power[2] if power is not None else None
    ref = None if (templates is None or (builder.get("zero_runtime") and power is not None)) else templates["obj481"]
    return B.build_obj481(builder["sgx"], host_ob, chip, aon_ptd=builder.get("aon_ptd"),
                        reference=ref, leakage=builder.get("leakage"),
                        cores_per_cluster=builder.get("cores_per_cluster"), max_power=max_power,
                        zero_runtime=bool(builder.get("zero_runtime", False)))


# --- fields, seeds, recipe ------------------------------------------------------------------------
def preinit_fields(templates=None, region_addresses=g17g_defaults.CANONICAL_REGION_ADDRESSES):
    """Gravity's canonical fields (27.3) with the G17X differences applied."""
    f = g17g_defaults.canonical_preinit_fields(region_addresses, firmware_27_3=True)
    for root in ("primary_root_fields", "secondary_root_fields"):
        f[root]["version"] = ROOT_VERSION_G17X
    f["secondary_main_fields"]["secondary_address_481"] = OBJ481_ADDRESS
    hw = f["hwdata_fields"]
    if templates is None:
        import g17x_initdata_chip as chip
        hw["register_records"] = chip.REGISTER_RECORDS
    else:
        hw["register_records"] = register_records_from_template(templates["hwdata"])
    hw["chip_id"] = 0x6050
    for key in ("frequency_table", "core_table", "memory_table", "scale_table",
                "relative_table_a", "relative_table_b"):
        hw.pop(key, None)  # T8142 tables: never used for G17X (perf comes from the ADT)
    return f


def build_seed_pages(fields, templates, perf=None, *, sparse="gravity", ap_word=None, hwd0_2730=0, builder=None):
    """Every nonzero page for the firmware root, keyed by DVA.

    sparse: "gravity" seeds Gravity's G17G closure constants outside the +0x481 object (channel
    states, the power page, region_20 via build_region_20); "none" leaves those pages zero, as
    gpu-init-probe did when both G17X ASCs acknowledged InitData; "cursor" is "none" plus only the
    channel 12 producer cursor Gravity seeds (it announces the service record already in slot 0,
    and G17GFirstComputeRuntime requires the cursor state (0, 0, 1) after INITDATA).
    """
    pages = {va: bytearray(GRANULE) for va in gi.PREINIT_CLOSURE_PAGE_DVAS}
    if sparse == "gravity":
        for page_va, records in gi.PREINIT_SPARSE_PAGE_CONSTANTS.items():
            if page_va == G17G_OBJ481_TAIL[0]:
                records = tuple(r for r in records if r[0] >= G17G_OBJ481_TAIL[1])
            for offset, value in records:
                gi._place_page_bytes(pages, page_va + offset, value, "G17G sparse constant")
        # Gravity's "auxiliary" pages that are not the G17G +0x481 object (shared-region page
        # 0x...24000 and 0x...C07B8000): unreachable from the descriptor graph, seeded as G17G does.
        for page_va, records in gi.PREINIT_AUXILIARY_SPARSE_PAGE_CONSTANTS.items():
            if page_va in G17G_OBJ481_PAGES:
                continue
            pages.setdefault(page_va, bytearray(GRANULE))
            for offset, value in records:
                gi._place_page_bytes(pages, page_va + offset, value, "G17G auxiliary constant")
    elif sparse not in ("none", "cursor"):
        raise G17XInitDataError(f"unknown sparse mode {sparse!r}")
    power = None
    if builder is not None and builder.get("leakage") is not None and builder.get("cores_per_cluster") is not None:
        import g17x_initdata_build as B
        import g17x_initdata_chip as chip
        power = B.compute_power_model(builder["sgx"], builder["leakage"], builder["cores_per_cluster"], chip)
    pr, sr = fields["primary_root_fields"], fields["secondary_root_fields"]
    objects = (
        (gi.PRIMARY_ROOT_ADDRESS, gi.build_root(**pr), "primary root"),
        (gi.SECONDARY_ROOT_ADDRESS, gi.build_root(**sr), "secondary root"),
        (gi.REGION_20_ADDRESS, gi.build_region_20() if sparse == "gravity" else bytes(gi.REGION_20_SIZE),
         "root +0x20 region"),
        (gi.HWDATA_ADDRESS,
         build_hwdata_g17x(templates["hwdata"], fields["hwdata_fields"], perf, hwd0_2730=hwd0_2730)
         if builder is None else _build_hwdata_from_rules(fields, templates, builder, hwd0_2730, power=power),
         "G17X HWDATA"),
        (gi.PRIMARY_MAIN_ADDRESS, gi.build_main_config(**fields["primary_main_fields"]), "primary main"),
        (gi.SECONDARY_MAIN_ADDRESS, gi.build_main_config(**fields["secondary_main_fields"]), "secondary main"),
    )
    for address, value, name in objects:
        gi._place_page_bytes(pages, address, value, name)
    for address in (pr["address_a8"], pr["address_b0"], sr["address_a8"]):
        gi._place_page_bytes(pages, address, gi.build_status_record(), "status record")
    if ap_word is not None:  # value of the word: 0 = AP idle (the kext's usual state), 1 = AP busy
        target = fields["secondary_root_fields"]["secondary_address_b8"] + AP_WORD_POINTER_OFFSET
        if not fields["secondary_root_fields"]["secondary_address_b8"]:
            raise G17XInitDataError("secondary root has no +0xB8 object for the AP busy word")
        pages[AP_WORD_VA] = bytearray(GRANULE)
        pages[AP_WORD_VA][0:4] = int(ap_word).to_bytes(4, "little")
        gi._place_page_bytes(pages, target, AP_WORD_VA.to_bytes(8, "little"), "AP busy word pointer")
    if sparse == "cursor":
        producer = fields["primary_main_fields"]["channels"][12][0][2]
        page_va, offset = producer & -GRANULE, producer % GRANULE
        value = dict(gi.PREINIT_SPARSE_PAGE_CONSTANTS.get(page_va, ())).get(offset)
        if value is None or not 1 <= len(value) <= 4:
            raise G17XInitDataError("Gravity has no channel 12 producer cursor constant")
        gi._place_page_bytes(pages, producer, value, "channel 12 producer cursor")
    if sparse == "gravity":
        # 27.3 placements outside the +0x481 object (power page, D4000, E0000, region_20)
        tmp = {va: bytes(d) for va, d in pages.items()}
        for va in G17G_OBJ481_PAGES:
            tmp.setdefault(va, bytes(GRANULE))
        gi._update_27_3_seed_pages(tmp)
        for va in G17G_OBJ481_PAGES:
            tmp.pop(va)  # G17G +0x481 body (27.3 timing words): not part of the G17X seed
        pages = {va: bytearray(d) for va, d in tmp.items()}
        tail_page, tail = G17G_OBJ481_TAIL
        if any(pages[tail_page][:tail]):
            raise G17XInitDataError("G17G +0x481 tail bytes leaked into the G17X seed")
    obj = (build_obj481_g17x(templates["obj481"]) if builder is None
           else _build_obj481_from_rules(templates, builder, power=power))
    for i in range(OBJ481_PAGES):
        pages[OBJ481_ADDRESS + i * GRANULE] = bytearray(GRANULE)
    gi._place_page_bytes(pages, OBJ481_ADDRESS, obj, "G17X +0x481 object")
    pages[HWDATA_FA0_VA] = bytearray(GRANULE)
    for i in range(OBJ481_11A4C_PAGES):
        pages[OBJ481_11A4C_VA + i * GRANULE] = bytearray(GRANULE)
    return {va: bytes(d) for va, d in pages.items()}


def _with_counts(ram_pages, io_pages, fn):
    names = ("EXPECTED_RAM_PAGE_COUNT", "EXPECTED_IO_PAGE_COUNT", "EXPECTED_TOTAL_PAGE_COUNT", "BACKING_SIZE")
    saved = {n: getattr(g17g_uat, n) for n in names}
    g17g_uat.EXPECTED_RAM_PAGE_COUNT, g17g_uat.EXPECTED_IO_PAGE_COUNT = ram_pages, io_pages
    g17g_uat.EXPECTED_TOTAL_PAGE_COUNT = ram_pages + io_pages
    g17g_uat.BACKING_SIZE = ram_pages * GRANULE
    try:
        return fn()
    finally:
        for n, v in saved.items():
            setattr(g17g_uat, n, v)


def recipe_counts(fields, ap_word=None):
    """RAM/I/O leaf counts of the G17X recipe (Gravity's runs + relocated +0x481/+0xFA0/+0x11A4C runs)."""
    regions = fields["hwdata_fields"]["region_records"]
    ram = {va + i * GRANULE for va, n, _ in g17g_uat.STABLE_RAM_RUNS for i in range(n)}
    for rec in regions[:g17g_uat.DYNAMIC_REGION_RECORD_COUNT]:
        a = int(rec["address_0c"]) + g17g_uat.DYNAMIC_REGION_PAGE_OFFSET
        ram |= {a + i * GRANULE for i in range(g17g_uat.DYNAMIC_REGION_PAGE_COUNT)}
    obj = (
        {OBJ481_ADDRESS + i * GRANULE for i in range(OBJ481_PAGES)}
        | {HWDATA_FA0_VA}
        | {OBJ481_11A4C_VA + i * GRANULE for i in range(OBJ481_11A4C_PAGES)}
    )
    if ram & obj:
        raise G17XInitDataError("relocated G17X run overlaps Gravity's RAM runs")
    if ap_word is not None:
        if AP_WORD_VA in ram or AP_WORD_VA in obj:
            raise G17XInitDataError("AP busy word page overlaps the RAM runs")
        obj = obj | {AP_WORD_VA}
    io = set()
    for rec in fields["hwdata_fields"]["register_records"]:
        if rec["field_00"] or rec["field_08"] or rec["word_10"]:
            start = rec["field_08"] & ~(GRANULE - 1)
            end = (rec["field_08"] + rec["word_10"] + GRANULE - 1) & ~(GRANULE - 1)
            io |= set(range(start, end, GRANULE))
    return len(ram) + len(obj), len(io)


# Register slot 20 (AFRRegs): the firmware addresses AFR instance i at window + i * elem (0x40000),
# but the instances sit at sgx+0x3000000 + i * 0x200000 (kext AFRRegs; gpu-init-probe v44..v47,
# where a contiguous map sent firmware writes into the hole at 0x2303050010 -> SError). Gravity's
# build_io_runs maps every record contiguously, so this slot is remapped piecewise.
AFR_SLOT = 20
AFR_PA = 0x2303000000
AFR_STRIDE = 0x200000


def t6050_io_runs(register_records):
    runs = g17g_uat.build_io_runs(register_records)
    pages = g17g_uat._expand_runs(runs, include_pa=True)
    rec = register_records[AFR_SLOT]
    if rec["field_00"] == AFR_PA and rec["word_14"] and rec["word_10"] % rec["word_14"] == 0:
        elem, va0 = rec["word_14"], rec["field_08"] & ~(GRANULE - 1)
        for off in range(0, rec["word_10"], GRANULE):
            page = pages[va0 + off]
            page["pa"] = AFR_PA + (off // elem) * AFR_STRIDE + off % elem
    else:
        raise G17XInitDataError("register slot 20 is not the AFR record this remap expects")
    out = []
    for va in sorted(pages):
        pg = pages[va]
        if (out and va == out[-1]["va"] + out[-1]["page_count"] * GRANULE
                and pg["pa"] == out[-1]["pa"] + out[-1]["page_count"] * GRANULE
                and pg["flags"] == out[-1]["flags"]):
            out[-1]["page_count"] += 1
            continue
        out.append({"va": va, "pa": pg["pa"], "page_count": 1, "flags": dict(pg["flags"]),
                    "source": "hardware-data register records (T6050)"})
    return out


def build_recipe(fields, ap_word=None):
    """Gravity's firmware-root recipe for G17X: its RAM runs plus OBJ481/+0xFA0/+0x11A4C, I/O from T6050 records."""
    ram_n, io_n = recipe_counts(fields, ap_word)
    extra = 1 + OBJ481_11A4C_PAGES + (0 if ap_word is None else 1)

    def build():
        hw = fields["hwdata_fields"]
        ram_runs = _with_counts(ram_n - OBJ481_PAGES - extra, io_n,
                                lambda: g17g_uat.build_ram_runs(hw["region_records"]))
        ram_runs = list(ram_runs) + [
            {"va": OBJ481_ADDRESS, "page_count": OBJ481_PAGES,
             "flags": dict(g17g_uat.FLAGS_NORMAL_UXN), "source": "G17X +0x481 object",
             "sources": ["G17X +0x481 object"]},
            {"va": HWDATA_FA0_VA, "page_count": 1,
             "flags": dict(g17g_uat.FLAGS_NORMAL_UXN), "source": "G17X HWDATA +0xFA0",
             "sources": ["G17X HWDATA +0xFA0"]},
            {"va": OBJ481_11A4C_VA, "page_count": OBJ481_11A4C_PAGES,
             "flags": dict(g17g_uat.FLAGS_NORMAL_UXN), "source": "G17X +0x481 +0x11A4C",
             "sources": ["G17X +0x481 +0x11A4C"]},
        ]
        if ap_word is not None:
            ram_runs.append({"va": AP_WORD_VA, "page_count": 1, "flags": dict(g17g_uat.FLAGS_NORMAL_UXN),
                             "source": "AP busy word", "sources": ["AP busy word"]})
        io_runs = t6050_io_runs(hw["register_records"])
        return {"ram_runs": ram_runs, "io_runs": io_runs}
    return _with_counts(ram_n, io_n, build), (ram_n, io_n)


def check_seed_coverage(recipe, seeds):
    """Every seeded page and every pointer target we rely on lies in the RAM recipe."""
    ram = g17g_uat._expand_runs(recipe["ram_runs"])
    missing = sorted(set(seeds) - set(ram))
    targets = {HWDATA_FA0_VA: "HWDATA +0xFA0"}
    targets.update({va: f"+0x481 +{off:#x}" for off, va in OBJ481_POINTERS.items()})
    unmapped = [name for va, name in targets.items() if (va & ~(GRANULE - 1)) not in ram]
    return missing, unmapped
