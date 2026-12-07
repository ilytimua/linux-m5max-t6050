# SPDX-License-Identifier: GPL-2.0-only
"""G17X (T6050) InitData builder: HWDATA and the secondary +0x481 object without macOS templates.

Work in progress (stage 6a, removing the template dependency). Sources, per field:
  * ADT     values read at run time from /arm-io/sgx (per machine: perf states, voltages, frequencies);
  * FORMULA values computed from ADT values (percent tables, unit conversions);
  * G17G    Gravity's published G17G constants (GPL-2.0, g17g_initdata.HWDATA_CONSTANTS) where G17X agrees;
  * CHIP    G17X chip constants (the driver's defaults for properties this ADT does not carry);
  * HOST    addresses chosen by the host (region records, buffers, pointers).
No per-machine value is embedded: everything machine-specific comes from the ADT.

The kext reads only ADT properties for per-machine input (no fuse access by name), and this machine's ADT
carries a small subset of the gpu-* properties it looks up; the rest are driver defaults (CHIP).

Fields whose source is not yet established are listed in UNRESOLVED_*; build_* takes them from a reference
image when one is given (local verification only) and refuses to build without it otherwise.
"""
import math
import struct

PAGE = 0x4000
HWDATA_SIZE = 0x2850
OBJ481_SIZE = 0x12728
PERF_MAX = 16


class G17XBuildError(ValueError):
    pass


# --- ADT access ------------------------------------------------------------------------------------------
def _adt_raw_props(node):
    """{name: raw bytes} for an m1n1 ADTNode."""
    from m1n1 import adt as adtmod
    out = {}
    for k, v in node._properties.items():
        t = node._types[k][0]
        out[k] = adtmod.build_prop(node._path, k, v, t=t)
    return out


def sgx_raw_props(node):
    """{name: raw bytes} for an m1n1 ADTNode (on the device: u.adt["/arm-io/sgx"])."""
    return _adt_raw_props(node)


def aon_ptd_table(node):
    """ptd_data_table bytes for an m1n1 /arm-io/aon-ptd ADTNode (or None if absent)."""
    if node is None:
        return None
    return _adt_raw_props(node).get("ptd_data_table")


def adt_node_props_from_blob(blob, suffix):
    """{name: raw bytes} of the first node whose path ends with suffix in a raw ADT image."""
    found = {}

    def walk(off, path):
        nprops, nchild = struct.unpack_from("<II", blob, off)
        off += 8
        props, name = {}, None
        for _ in range(nprops):
            pn = blob[off:off + 32].split(b"\0")[0].decode()
            size = struct.unpack_from("<I", blob, off + 32)[0] & 0x7FFFFFFF
            val = bytes(blob[off + 36:off + 36 + size])
            off += 36 + ((size + 3) & ~3)
            if pn == "name":
                name = val.split(b"\0")[0].decode()
            props[pn] = val
        here = f"{path}/{name}"
        if not found and here.endswith(suffix):
            found.update(props)
        for _ in range(nchild):
            off = walk(off, here)
        return off

    walk(0, "")
    if not found:
        raise G17XBuildError(f"no {suffix} node in the ADT image")
    return found


def sgx_raw_props_from_blob(blob):
    """{name: raw bytes} of /arm-io/sgx from a raw ADT image (offline tools)."""
    return adt_node_props_from_blob(blob, "/arm-io/sgx")


def aon_ptd_from_blob(blob):
    """ptd_data_table bytes of /arm-io/aon-ptd from a raw ADT image (or None if absent)."""
    try:
        return adt_node_props_from_blob(blob, "/arm-io/aon-ptd").get("ptd_data_table")
    except G17XBuildError:
        return None


class SGX:
    """Typed view of the /arm-io/sgx properties the builder uses."""

    def __init__(self, props):
        self.p = props
        self.nstates = self.u32("gpu-num-perf-states") + 1
        self.ntables = self.u32("perf-state-table-count")
        if not (1 <= self.nstates <= PERF_MAX and 1 <= self.ntables <= PERF_MAX):
            raise G17XBuildError(f"perf table shape {self.nstates}x{self.ntables} out of range")

    def u32s(self, name):
        raw = self.p.get(name)
        if raw is None:
            raise G17XBuildError(f"ADT /arm-io/sgx has no {name}")
        return list(struct.unpack_from(f"<{len(raw) // 4}I", raw))

    def u32(self, name):
        return self.u32s(name)[0]

    def pairs(self, name):
        w = self.u32s(name)
        return list(zip(w[0::2], w[1::2]))

    def table(self, name, which):
        """perf-states / perf-states-sram: per table t, per state s -> (freq Hz, volt)."""
        pr = self.pairs(name)
        n = self.nstates
        if len(pr) < n * self.ntables:
            raise G17XBuildError(f"{name}: {len(pr)} entries < {n}x{self.ntables}")
        return [[pr[t * n + s][which] for s in range(n)] for t in range(self.ntables)]

    def freqs(self):
        return self.table("perf-states", 0)[0]

    def domain(self, name):
        """afr-perf-states / cs-perf-states (u64 words): ncols, nstates, then per column nstates x
        (volt uV, freq Hz), then ncols minimum voltages (uV). Returns (freq Hz[n], volt mV[col][n], floor mV[col])."""
        raw = self.p.get(name)
        if raw is None:
            raise G17XBuildError(f"ADT /arm-io/sgx has no {name}")
        q = struct.unpack_from(f"<{len(raw) // 8}Q", raw)
        ncols, n = q[0], q[1]
        if not (1 <= ncols <= 2 and 1 <= n <= PERF_MAX) or len(q) < 2 + ncols * (2 * n + 1):
            raise G17XBuildError(f"{name}: bad shape {ncols}x{n} for {len(raw)} bytes")
        freq = [q[3 + 2 * k] for k in range(n)]
        volt = [[q[2 + c * 2 * n + 2 * k] // 1000 for k in range(n)] for c in range(ncols)]
        floor = [q[2 + ncols * 2 * n + c] // 1000 for c in range(ncols)]
        return freq, volt, floor

    def sram_floor(self):
        """GPU SRAM voltage floor: the AFR domain's minimum voltage. The driver requires the AFR and CS domains
        (shared rail) to agree, so the CS table, when present, must give the same value."""
        _, _, floor = self.domain("afr-perf-states")
        if "cs-perf-states" in self.p and self.domain("cs-perf-states")[2][0] != floor[0]:
            raise G17XBuildError("afr-/cs-perf-states disagree on the minimum voltage (shared rail)")
        return floor[0]


def mhz(hz):
    """Hz -> MHz with the driver's integer rounding (multiply-shift, truncating)."""
    return (hz * 0x431BDE83) >> 50


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def percent_table(freqs, n, start):
    """pct[i] = (f[i] - f[start]) * 100 / (f[n-1] - f[start]) for start <= i < n-1, pct[n-1] = 100, else 0.
    float32 arithmetic in the driver's order."""
    out = [0.0] * n
    d = f32(float(freqs[n - 1] - freqs[start]))
    for i in range(start, n - 1):
        out[i] = f32(f32(f32(float(freqs[i] - freqs[start])) * 100.0) / d)
    out[n - 1] = 100.0
    return out


# --- HWDATA ---------------------------------------------------------------------------------------------
# Verified rules (offline: bit-exact against this machine's macOS 27.3 HWDATA with its ADT).
HW_COUNT = 0x10E0              # u32 gpu-num-perf-states (number of states - 1)
HW_MHZ = 0x10E4                # u32[16] perf-states freq, MHz
HW_VOLT = 0x1124               # u32[16 states][16 columns] perf-states volt per table, columns >= ntables = table 0
HW_SRAM = 0x1524               # same shape: max(volt, SGX.sram_floor())
HW_PCT_A, HW_PCT_B = 0x1A24, 0x1AA4  # f32[16] frequency percent tables, start = gpu-perf-base-pstate
HW_PWR_GPU, HW_PWR_CS = 0x19E4, 0x1A64 # f32[16] GPU/CS power percent tables (power model)
HW_SRAM_SCALE = 0x1964                 # f32[16] SRAM power scale: [1.02f] * nstates + zero pad
# AFR domain block (afr-perf-states, SGX.domain): count, MHz, volt rows and SRAM rows (2 columns per state)
HW_AFR = 0x1CAC                # u32 nstates - 1
HW_AFR_PSC = 0x1CB0            # u32 perf-state-count
HW_AFR_MHZ = 0x1CB4            # u32[16] AFR state frequency, MHz
HW_AFR_VOLT = 0x1CF4           # u32[16][2] AFR state voltage, mV
HW_AFR_SRAM = 0x1D74           # u32[16][2] max(voltage, the domain's minimum voltage)
HW_INDEX = 0x1AE4              # u32[16] = 0..15 (as G17G's index table)

HW_FA0 = 0xFA0                 # HOST: pointer to a dedicated zero page
HW_CHIP_ID = 0xFB0
HW_KSM_HOST_MODE = 0x2730      # HOST policy: 0 = selector 15 programs the KSM slot
HW_REGION_RECORDS = 0x273C
HW_ADDRESS_27D8, HW_ADDRESS_27E0 = 0x27D8, 0x27E0

# Unresolved ranges (taken from a local reference image until derived). The power tables need the per-die
# leakage inputs from the eFuse block (see T6050_PROFILE.md, step 2).
HWDATA_UNRESOLVED = (
    (0x19E4, 0x40, "linear power transfer table (power model)"),
    (0x1A64, 0x40, "power percent table (power model)"),
)


def _put_u32s(d, off, words):
    struct.pack_into(f"<{len(words)}I", d, off, *[w & 0xFFFFFFFF for w in words])


def _f32_bits(xs):
    return [struct.unpack("<I", struct.pack("<f", x))[0] for x in xs]


def hwdata_perf(d, sgx, pct_start):
    n, nt = sgx.nstates, sgx.ntables
    fr = sgx.freqs()
    volt = sgx.table("perf-states", 1)
    struct.pack_into("<I", d, HW_COUNT, n - 1)
    _put_u32s(d, HW_MHZ, [mhz(f) for f in fr] + [0] * (PERF_MAX - n))
    for s in range(n):
        row = [volt[t][s] if t < nt else volt[0][s] for t in range(PERF_MAX)]
        _put_u32s(d, HW_VOLT + s * 0x40, row)
        _put_u32s(d, HW_SRAM + s * 0x40, [max(v, sgx.sram_floor()) for v in row])
    _put_u32s(d, HW_SRAM_SCALE, _f32_bits([1.02] * n) + [0] * (PERF_MAX - n))
    for off in (HW_PCT_A, HW_PCT_B):
        _put_u32s(d, off, _f32_bits(percent_table(fr, n, pct_start)) + [0] * (PERF_MAX - n))
    _put_u32s(d, HW_INDEX, list(range(PERF_MAX)))
    afr_f, afr_v, afr_floor = sgx.domain("afr-perf-states")
    struct.pack_into("<II", d, HW_AFR, len(afr_f) - 1, sgx.u32("perf-state-count"))
    _put_u32s(d, HW_AFR_MHZ, [mhz(f) for f in afr_f])
    for c, (col, fl) in enumerate(zip(afr_v, afr_floor)):
        for k, v in enumerate(col):
            struct.pack_into("<I", d, HW_AFR_VOLT + 8 * k + 4 * c, v)
            struct.pack_into("<I", d, HW_AFR_SRAM + 8 * k + 4 * c, max(v, fl))


def fcvtzu(x):
    """Truncating float -> unsigned 32-bit integer (clamped to [0, 0xFFFFFFFF])."""
    x = float(x)
    return 0 if x != x or x <= 0 else min(int(x), 0xFFFFFFFF)


def powf(x, y):
    """Single-precision pow matching f32 operands."""
    return f32(math.pow(f32(x), f32(y)))


def leakage_current(table, key, v, temp_c=110.0):
    """Evaluate binned GPU/AFR leakage curve at voltage v and temperature temp_c."""
    e = table[-1]
    for row in table:
        if key < row[0] or row[0] == -1.0:
            e = row
            break
    tk = temp_c + 273.15
    x = (tk + -358.15) + -20.0
    a1 = math.pow(2.0, x / e[1])
    x20 = x / 20.0
    a2 = math.pow(min(v, e[7]) / min(e[7], 0.75), e[4] * (1.0 - e[5] * x20))
    r3 = max(e[7], min(v, e[6])) / max(e[7], min(e[6], 0.75))
    a3 = math.pow(e[2] * (1.0 - e[3] * x20) + 1.0, (max(v, e[6]) - max(e[6], 0.75)) / 0.05)
    a4 = math.pow(e[9], (max(v, 1.06) + -1.06) * e[8] * (e[10] * (math.pow(x, 2.0) / tk) + 1.0))
    return ((((key * a1) * a2) * r3) * a3) * a4


def _power_pct(rows, n, base=0):
    """float32 cumulative percentage table across rows[0..n-1] relative to row[base]."""
    s = [sum(r) & 0xFFFFFFFF for r in rows]
    den = f32(float((s[n - 1] - s[base]) & 0xFFFFFFFF))
    out = [0.0] * n
    for i in range(base, n):
        out[i] = f32(f32(f32(float((s[i] - s[base]) & 0xFFFFFFFF)) * 100.0) / den)
    return out


def compute_power_model(sgx, leakage, cores_per_cluster, chip, temp_c=110.0):
    """Compute (gpu_pct[nstates], cs_pct[cs_n], max_power_u32) from ADT, eFuse leakage, and core counts."""
    a_vals, b_vals, c_vals = leakage
    afr_f, afr_v, _ = sgx.domain("afr-perf-states")
    cs_n, ncs = len(afr_f), len(afr_v)
    cs = [[0] * ncs for _ in range(cs_n)]
    for i in range(ncs):
        for k in range(1, cs_n):
            v = f32(f32(float(afr_v[i][k])) / 1000.0)
            dyn = f32(f32(f32(21.7) * powf(v, 1.0)) * f32(float(mhz(afr_f[k]))))
            d0 = min(leakage_current(chip.LEAK_AFR_TABLE, float(c_vals[i]), v, temp_c) + dyn, 38600.0)
            cs[k][i] = fcvtzu(f32(d0 * v))

    n = sgx.nstates
    fr = sgx.freqs()
    volt = sgx.table("perf-states", 1)
    ncomp = len(cores_per_cluster)
    w22 = ncomp // ncs
    rows = [[0] * ncomp for _ in range(n)]
    for c in range(ncomp):
        key = float(f32(a_vals[c] + b_vals[c]))
        usc = f32(f32(float(cores_per_cluster[c])) / 10.0)
        for k in range(1, n):
            v = f32(f32(float(volt[c][k] if c < sgx.ntables else volt[0][k])) / 1000.0)
            lk = leakage_current(chip.LEAK_GPU_TABLE, key, v, temp_c)
            dyn = f32(usc * f32(f32(powf(v, 1.28) * f32(20.15)) * f32(float(mhz(fr[k])))))
            p = f32(lk + dyn)
            if p > 48500.0:
                p = 48500.0
            g = c // w22
            kk = k if k < cs_n else cs_n - 1
            p = f32(f32(v * p) + f32(float(cs[kk][g] // w22)))
            rows[k][c] = fcvtzu(p)
    return _power_pct(rows, n), _power_pct(cs, cs_n), sum(rows[-1]) & 0xFFFFFFFF


def build_hwdata(sgx, host, chip, reference=None, gravity_constants=(), *,
                 leakage=None, cores_per_cluster=None, power=None):
    """G17X HWDATA. host: header_address_20/28, register_records (list of dicts), region_records (4 dicts),
    address_27d8, address_27e0, fa0, ksm_host_mode. chip: the CHIP constants module (HWDATA_CHIP,
    REGISTER_RECORDS, LEAK_GPU_TABLE, LEAK_AFR_TABLE). reference: optional HWDATA image when power is omitted."""
    from m1n1.drm_shim import g17g_initdata as gi
    d = bytearray(HWDATA_SIZE)
    for off, val in gravity_constants:
        if off < 0x1088:
            d[off:off + len(val)] = val
    for off, val in chip.HWDATA_CHIP:
        d[off:off + len(val)] = val
    struct.pack_into("<Q", d, gi.HWDATA_HEADER_ADDRESS_20, host["header_address_20"])
    struct.pack_into("<Q", d, gi.HWDATA_HEADER_ADDRESS_28, host["header_address_28"])
    for i, rec in enumerate(host.get("register_records") or chip.REGISTER_RECORDS):
        off = gi.HWDATA_REGISTER_ARRAY + i * gi.HWDATA_REGISTER_RECORD_SIZE
        d[off:off + gi.HWDATA_REGISTER_RECORD_SIZE] = gi.build_register_record(**rec)
    struct.pack_into("<Q", d, HW_FA0, host["fa0"])
    struct.pack_into("<I", d, HW_CHIP_ID, 0x6050)
    pct_start = host.get("pct_start")
    if pct_start is None:
        pct_start = sgx.u32("gpu-perf-base-pstate")
    hwdata_perf(d, sgx, pct_start)
    if power is None and leakage is not None and cores_per_cluster is not None:
        power = compute_power_model(sgx, leakage, cores_per_cluster, chip)
    if power is not None:
        gpu_pct, cs_pct, _ = power
        _put_u32s(d, HW_PWR_GPU, _f32_bits(gpu_pct) + [0] * (PERF_MAX - len(gpu_pct)))
        _put_u32s(d, HW_PWR_CS, _f32_bits(cs_pct) + [0] * (PERF_MAX - len(cs_pct)))
    elif reference is not None:
        for off, size, _ in HWDATA_UNRESOLVED:
            d[off:off + size] = reference[off:off + size]
    else:
        raise G17XBuildError("HWDATA has unresolved fields; pass leakage+cores_per_cluster, power, or reference: "
                             + "; ".join(r[2] for r in HWDATA_UNRESOLVED))
    struct.pack_into("<I", d, HW_KSM_HOST_MODE, host["ksm_host_mode"])
    for i, rec in enumerate(host["region_records"]):
        off = HW_REGION_RECORDS + i * gi.HWDATA_REGION_RECORD_SIZE
        d[off:off + gi.HWDATA_REGION_RECORD_SIZE] = gi.build_region_record(**rec)
    struct.pack_into("<Q", d, HW_ADDRESS_27D8, host["address_27d8"])
    struct.pack_into("<Q", d, HW_ADDRESS_27E0, host["address_27e0"])
    return bytes(d)


# --- Secondary +0x481 object -----------------------------------------------------------------------------
OBJ481_AIC_CLKS_LIVE = 0x0004   # u32 cold-boot init: gpu-pwr-sample-period-aic-clks (updated at runtime)
OBJ481_AIC_CLKS = 0x0008        # u32 gpu-pwr-sample-period-aic-clks
OBJ481_SRAM_SCALE = 0x00D4      # f32[16] [1.02f] * nstates (copied to HWDATA +0x1964)
OBJ481_FILL_7FFF = (0x1CAB, 512)  # 512 x 0x7FFF i16 fill (0x400 bytes)
OBJ481_MAX_PSTATE_F32 = 0x22B4  # f32 (nstates - 1) * 100
OBJ481_FMAX_MHZ = 0x22B8        # u32 mhz(freqs[-1])
OBJ481_AIC_US = 0x406E          # u32 aic_clks // 1000
OBJ481_MAX_PWR_LIVE_F32 = 0x45E0  # f32 cold-boot init: float(u32[0x45E4]) (updated at runtime)
OBJ481_SAMPLE_PERIOD_F32 = 0x4770  # f32 cold-boot init: float(gpu-power-sample-period * 1000)
OBJ481_SAMPLE_PERIOD_US = 0x47C4   # u32 cold-boot init: gpu-power-sample-period * 1000
OBJ481_LINEAR_PWR = 0x4B90      # f32[16] [0]*(nstates-1) + [100.0] + [0]*(16-nstates)
OBJ481_VOLT0 = 0x4BFC           # u32 perf-states[0][0] volt (mV)

OBJ481_COLD_ONES = (0x0044, 0x0084)
OBJ481_COLD_MAX_PSTATE_X100 = (0x0088, 0x4AC8)
OBJ481_BASE_PSTATE_X100 = (0x0040, 0x0080, 0x0B94)
OBJ481_MAX_PSTATE_X100 = (
    0x0048, 0x0A08, 0x0A0C, 0x0A4C, 0x0AC0, 0x0B90, 0x22D8, 0x2390, 0x2394, 0x23D4, 0x2D68, 0x2D6C,
    0x2DAC, 0x400E, 0x4052, 0x4124, 0x41E6, 0x4206, 0x4226, 0x42E4, 0x43A6, 0x43C6, 0x43E6, 0x45D4,
    0x45D8, 0x4764, 0x47A8, 0x4820, 0x49D0, 0x49D4, 0x4ACC, 0x4B34, 0x4B38, 0x4B44, 0x4B78,
)
OBJ481_MAX_PSTATE_X100_M1 = (0x0B04, 0x4618, 0x4864)
OBJ481_NSTATES_M1 = (0x0AD4, 0x0B1C, 0x45E8, 0x4630)
OBJ481_NSTATES = (0x477C,)
OBJ481_F1_MHZ_F32 = (
    0x00AC, 0x00B0, 0x41DE, 0x41E2, 0x41FE, 0x4202, 0x421E, 0x4222,
    0x439E, 0x43A2, 0x43BE, 0x43C2, 0x43DE, 0x43E2,
)

EFUSE_PA = 0x2388374000
EFUSE_OFFSETS = (0x198, 0x19C, 0x1A0)
OBJ481_LEAKAGE_A = 0x121E0      # f32[4] per-cluster leakage A[0..3]
OBJ481_LEAKAGE_B = 0x12260      # f32[4] per-cluster leakage B[0..3]
OBJ481_LEAKAGE_C = 0x122B0      # f32[1] AFR/CS leakage C[0]

OBJ481_MAX_PWR_F32 = 0x09F4
OBJ481_MAX_PWR_SLOPE = 0x0A00
OBJ481_MAX_PWR_U32S = (0x0A18, 0x0AD0, 0x44A4, 0x44A8, 0x44AC, 0x45E4)
OBJ481_MAX_PWR_F32_B = 0x44B4

OBJ481_ADDR_8284 = 0x8284       # u64 HOST pointer
OBJ481_AON_PTD = 0x11A4C        # AON PTD table block (0xB4 bytes; +0x00 is HOST pointer)
OBJ481_BOOT_TIME = 0x12188      # u64 HOST boot timestamp

_AON_PTD_GRP0 = (b"RT0g", b"RT1g")
_AON_PTD_GRP1 = (b"RT0r",)


def decode_efuse_leakage(w198, w19c, w1a0):
    """Decode T6050 GPU/AFR eFuse words (+0x198, +0x19C, +0x1A0) into float32 tuples (A[4], B[4], C[1])."""
    a03 = f32(float((w198 >> 8) & 0x3FFF))
    a12 = f32(float(((w198 >> 22) & 0x3FF) | ((w19c & 0xF) << 10)))
    b = f32(((w19c >> 4) & 0xFFF) / 4.0)
    c0 = f32(float((((w19c >> 25) | (w1a0 << 7)) & 0xFFF) * 2))
    return (a03, a12, a12, a03), (b, b, b, b), (c0,)


def read_efuse_leakage(read32):
    """Read eFuse words at EFUSE_PA + EFUSE_OFFSETS and return decode_efuse_leakage(*words)."""
    words = [read32(EFUSE_PA + off) for off in EFUSE_OFFSETS]
    return decode_efuse_leakage(*words)


OBJ481_UNRESOLVED_POWER = (
    (0x009F4, 0x04, "max GPU power f32 (power model / fuses)"),
    (0x00A00, 0x04, "max-power negative slope f32 (power model / fuses)"),
    (0x00A18, 0x04, "max GPU power u32 (power model / fuses)"),
    (0x00AD0, 0x04, "max GPU power u32 (power model / fuses)"),
    (0x044A4, 0x14, "max GPU power u32[3] + f32 (power model / fuses)"),
    (0x045E4, 0x04, "max GPU power u32 (power model / fuses)"),
)

OBJ481_UNRESOLVED_LEAKAGE = (
    (OBJ481_LEAKAGE_A, 0x10, "per-cluster leakage A[0..3] (eFuse block)"),
    (OBJ481_LEAKAGE_B, 0x10, "per-cluster leakage B[0..3] (eFuse block)"),
    (OBJ481_LEAKAGE_C, 0x04, "AFR/CS leakage C[0] (eFuse block)"),
)

OBJ481_UNRESOLVED_RUNTIME = (
    (0x00000, 0x08, "runtime status + live sample period"),
    (0x0003C, 0x04, "runtime state"),
    (0x00044, 0x04, "runtime state"),
    (0x0004C, 0x04, "runtime state"),
    (0x0007C, 0x04, "runtime state"),
    (0x00084, 0x0C, "runtime state"),
    (0x00214, 0x1C, "runtime telemetry / timestamps"),
    (0x006AC, 0x14, "runtime telemetry / timestamps"),
    (0x00938, 0x18, "runtime telemetry / timestamps"),
    (0x009C4, 0x04, "runtime flag"),
    (0x00AF4, 0x04, "runtime PI integrator"),
    (0x00B20, 0x18, "runtime PI timestamps"),
    (0x00C54, 0x08, "runtime counter / flag"),
    (0x02320, 0x04, "runtime power/thermal state"),
    (0x023A4, 0x04, "runtime power/thermal state"),
    (0x02CF8, 0x04, "runtime power/thermal state"),
    (0x02D7C, 0x04, "runtime power/thermal state"),
    (0x0411C, 0x04, "runtime controller target"),
    (0x04128, 0x04, "runtime controller state"),
    (0x042DC, 0x04, "runtime controller target"),
    (0x042E8, 0x04, "runtime controller state"),
    (0x045E0, 0x04, "runtime PI telemetry"),
    (0x04608, 0x04, "runtime PI integrator"),
    (0x04634, 0x18, "runtime PI timestamps"),
    (0x046F4, 0x08, "runtime controller state"),
    (0x04770, 0x04, "runtime power budget f32"),
    (0x04778, 0x04, "runtime power budget u32"),
    (0x047C4, 0x04, "runtime power budget u32"),
    (0x04910, 0x0C, "runtime telemetry"),
    (0x049FC, 0x0C, "runtime telemetry"),
    (0x04AC8, 0x04, "runtime state"),
    (0x12180, 0x08, "runtime timestamp"),
    (0x12190, 0x48, "runtime timestamps / counters"),
    (0x122C0, 0x50, "runtime telemetry / timestamps"),
    (0x12318, 0x1C, "runtime telemetry / timestamps"),
    (0x126F0, 0x04, "runtime statistics state"),
)

OBJ481_UNRESOLVED = OBJ481_UNRESOLVED_POWER + OBJ481_UNRESOLVED_LEAKAGE + OBJ481_UNRESOLVED_RUNTIME


def obj481_rules(d, sgx, aon_ptd=None):
    """Apply ADT, formula, and AON-PTD rules to an OBJ481 bytearray."""
    n = sgx.nstates
    fr = sgx.freqs()
    base_x100 = sgx.u32("gpu-perf-base-pstate") * 100
    max_x100 = (n - 1) * 100
    f1_bits = _f32_bits([float(mhz(fr[1]))])[0] if n > 1 else 0

    aic_clks = sgx.u32("gpu-pwr-sample-period-aic-clks")
    sample_us = sgx.u32("gpu-power-sample-period") * 1000
    struct.pack_into("<II", d, OBJ481_AIC_CLKS_LIVE, aic_clks, aic_clks)
    struct.pack_into("<I", d, OBJ481_AIC_US, aic_clks // 1000)
    struct.pack_into("<f", d, OBJ481_SAMPLE_PERIOD_F32, float(sample_us))
    struct.pack_into("<I", d, OBJ481_SAMPLE_PERIOD_US, sample_us)
    _put_u32s(d, OBJ481_SRAM_SCALE, _f32_bits([1.02] * n) + [0] * (PERF_MAX - n))
    fill_off, fill_cnt = OBJ481_FILL_7FFF
    d[fill_off:fill_off + fill_cnt * 2] = b"\xff\x7f" * fill_cnt
    struct.pack_into("<fI", d, OBJ481_MAX_PSTATE_F32, float(max_x100), mhz(fr[n - 1]))
    _put_u32s(d, OBJ481_LINEAR_PWR, _f32_bits([0.0] * (n - 1) + [100.0]) + [0] * (PERF_MAX - n))
    struct.pack_into("<I", d, OBJ481_VOLT0, sgx.table("perf-states", 1)[0][0])

    for off in OBJ481_COLD_ONES:
        struct.pack_into("<I", d, off, 1)
    for off in OBJ481_COLD_MAX_PSTATE_X100:
        struct.pack_into("<I", d, off, max_x100)

    for off in OBJ481_BASE_PSTATE_X100:
        struct.pack_into("<I", d, off, base_x100)
    for off in OBJ481_MAX_PSTATE_X100:
        struct.pack_into("<I", d, off, max_x100)
    for off in OBJ481_MAX_PSTATE_X100_M1:
        struct.pack_into("<I", d, off, max_x100 - 1)
    for off in OBJ481_NSTATES_M1:
        struct.pack_into("<I", d, off, n - 1)
    for off in OBJ481_NSTATES:
        struct.pack_into("<I", d, off, n)
    for off in OBJ481_F1_MHZ_F32:
        struct.pack_into("<I", d, off, f1_bits)

    ptd_ids = set()
    if aon_ptd:
        for i in range(0, len(aon_ptd) - 11, 12):
            ptd_ids.add(aon_ptd[i:i + 4])
    m0 = sum(1 << i for i, tag in enumerate(_AON_PTD_GRP0) if tag in ptd_ids)
    m1 = sum(1 << i for i, tag in enumerate(_AON_PTD_GRP1) if tag in ptd_ids)
    for i, tag in enumerate(_AON_PTD_GRP0):
        d[OBJ481_AON_PTD + 0x08 + 4 * i:OBJ481_AON_PTD + 0x0C + 4 * i] = tag
    struct.pack_into("<Q", d, OBJ481_AON_PTD + 0x48, m0)
    for i, tag in enumerate(_AON_PTD_GRP1):
        d[OBJ481_AON_PTD + 0x50 + 4 * i:OBJ481_AON_PTD + 0x54 + 4 * i] = tag
    struct.pack_into("<Q", d, OBJ481_AON_PTD + 0x58, m1)
    struct.pack_into("<I", d, OBJ481_AON_PTD + 0xB0, 1 if (m0 or m1) else 0)


def build_obj481(sgx, host, chip, aon_ptd=None, reference=None, *,
                 leakage=None, cores_per_cluster=None, max_power=None, zero_runtime=False):
    """G17X secondary +0x481 object. host: addr_8284, addr_11a4c, optional boot_time.
    chip: CHIP constants module (OBJ481_CHIP, LEAK_GPU_TABLE, LEAK_AFR_TABLE). aon_ptd:
    /arm-io/aon-ptd:ptd_data_table bytes. leakage: (A[4], B[4], C[1]) float32 tuples from
    decode_efuse_leakage. cores_per_cluster / max_power: compute or supply max GPU power.
    zero_runtime: keep post-boot runtime ranges zero (cold boot). reference: optional +0x481 image."""
    d = bytearray(OBJ481_SIZE)
    for off, val in chip.OBJ481_CHIP:
        d[off:off + len(val)] = val
    obj481_rules(d, sgx, aon_ptd)
    struct.pack_into("<Q", d, OBJ481_ADDR_8284, host["addr_8284"])
    struct.pack_into("<Q", d, OBJ481_AON_PTD, host["addr_11a4c"])
    struct.pack_into("<Q", d, OBJ481_BOOT_TIME, host.get("boot_time", 0))
    if leakage is not None:
        a_vals, b_vals, c_vals = leakage
        _put_u32s(d, OBJ481_LEAKAGE_A, _f32_bits(a_vals))
        _put_u32s(d, OBJ481_LEAKAGE_B, _f32_bits(b_vals))
        _put_u32s(d, OBJ481_LEAKAGE_C, _f32_bits(c_vals))
    if max_power is None and leakage is not None and cores_per_cluster is not None:
        _, _, max_power = compute_power_model(sgx, leakage, cores_per_cluster, chip)
    if max_power is not None:
        pmax_u32 = max_power & 0xFFFFFFFF
        pmax_f = float(pmax_u32)
        struct.pack_into("<f", d, OBJ481_MAX_PWR_F32, pmax_f)
        struct.pack_into("<f", d, OBJ481_MAX_PWR_SLOPE, -float((sgx.nstates - 1) * 100) / pmax_f)
        for off in OBJ481_MAX_PWR_U32S:
            struct.pack_into("<I", d, off, pmax_u32)
        struct.pack_into("<If", d, 0x44B0, 0, pmax_f)
    need = []
    if max_power is None:
        need += list(OBJ481_UNRESOLVED_POWER)
    if leakage is None:
        need += list(OBJ481_UNRESOLVED_LEAKAGE)
    if not zero_runtime:
        need += list(OBJ481_UNRESOLVED_RUNTIME)
    if need:
        if reference is None:
            raise G17XBuildError("OBJ481 has unresolved fields; a reference image is required for now: "
                                 + "; ".join(r[2] for r in need))
        for off, size, _ in need:
            d[off:off + size] = reference[off:off + size]
    if zero_runtime:
        pmax = struct.unpack_from("<I", d, 0x45E4)[0]
        struct.pack_into("<f", d, OBJ481_MAX_PWR_LIVE_F32, float(pmax))
    return bytes(d)
