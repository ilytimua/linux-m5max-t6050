"""Local tool: generate g17x_initdata_chip.py (CHIP constants) from the residual of the rule-based build.

usage: python3 gen_chip_consts.py <InitData dump dir> <adt-raw.bin> <out.py> [AGXG17X kext]
(the dump dir holds hwdata0.bin and hwd_gfx1_481.bin: see docs/t6050/gpu-extract.md)
Residual = template bytes the rules (ADT, formulas, Gravity G17G constants, host fields, unresolved ranges)
do not produce. A residual word equal to an ADT /arm-io/sgx value (>= 0x100) is NOT made a constant: it is
reported and the tool fails, so no per-machine value lands in the CHIP table by accident.
"""
import os, struct, sys
_here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, _here + "/.offline/pyl"); sys.path.insert(1, _here)
if os.environ.get("GRAVITY_PROXYCLIENT"):  # a Gravity m1n1 checkout's proxyclient dir (Python >= 3.10, pip install construct)
    sys.path.insert(0, os.environ["GRAVITY_PROXYCLIENT"])
from m1n1.drm_shim import g17g_initdata as gi
import g17x_initdata_build as B

tdir, adt_path, out_path = sys.argv[1:4]
kext_path = sys.argv[4] if len(sys.argv) > 4 else os.path.join(_here, "..", "kc", "c35r", "com.apple.AGXG17X")
T = open(f"{tdir}/hwdata0.bin", "rb").read()
X = open(f"{tdir}/hwd_gfx1_481.bin", "rb").read()
adt_blob = open(adt_path, "rb").read()
props = B.sgx_raw_props_from_blob(adt_blob)
sgx = B.SGX(props)
adtvals = set()
for pn, val in props.items():
    if len(val) >= 4 and pn not in ("name", "compatible", "device_type"):
        adtvals.update(v for v in struct.unpack_from(f"<{len(val)//4}I", val) if v >= 0x100)


def read_macho_tables(path):
    d = open(path, "rb").read()
    ncmds = struct.unpack_from("<I", d, 16)[0]
    off, segs = 32, []
    for _ in range(ncmds):
        cmd, csz = struct.unpack_from("<II", d, off)
        if cmd == 0x19:
            vm, _, fo, fs = struct.unpack_from("<QQQQ", d, off + 24)
            segs.append((vm, fo, fs))
        off += csz

    def rd(va, n):
        for vm, fo, fs in segs:
            if vm <= va < vm + fs:
                return d[fo + va - vm:fo + va - vm + n]
        raise KeyError(hex(va))

    def tbl(va, rows=8):
        return tuple(struct.unpack_from("<11d", rd(va + 88 * i, 88)) for i in range(rows))

    return tbl(0xFFFFFE00071567E8), tbl(0xFFFFFE0007156D68)


LEAK_GPU_TABLE, LEAK_AFR_TABLE = read_macho_tables(kext_path)
mac_leakage = (
    struct.unpack_from("<4f", X, B.OBJ481_LEAKAGE_A),
    struct.unpack_from("<4f", X, B.OBJ481_LEAKAGE_B),
    struct.unpack_from("<1f", X, B.OBJ481_LEAKAGE_C),
)
cores_per_cluster = (8, 8, 8, 8)


class Empty:
    HWDATA_CHIP = ()
    OBJ481_CHIP = ()
    REGISTER_RECORDS = ()
    LEAK_GPU_TABLE = ()
    LEAK_AFR_TABLE = ()


Empty.LEAK_GPU_TABLE = LEAK_GPU_TABLE
Empty.LEAK_AFR_TABLE = LEAK_AFR_TABLE


def extract_runs(built, target):
    runs, o = [], 0
    while o < len(target):
        if built[o] != target[o]:
            s = o
            while o < len(target) and (built[o] != target[o] or (o + 1 < len(target) and built[o + 1] != target[o + 1])):
                o += 1
            runs.append((s, target[s:o]))
        o += 1
    return runs


q = lambda b, o: struct.unpack_from("<Q", b, o)[0]
host = {
    "header_address_20": q(T, gi.HWDATA_HEADER_ADDRESS_20), "header_address_28": q(T, gi.HWDATA_HEADER_ADDRESS_28),
    "register_records": [gi.parse_register_record(T[gi.HWDATA_REGISTER_ARRAY + i * 0x28:gi.HWDATA_REGISTER_ARRAY + (i + 1) * 0x28]) for i in range(60)],
    "region_records": [gi.parse_region_record(T[B.HW_REGION_RECORDS + i * 0x20:B.HW_REGION_RECORDS + (i + 1) * 0x20]) for i in range(4)],
    "address_27d8": q(T, B.HW_ADDRESS_27D8), "address_27e0": q(T, B.HW_ADDRESS_27E0), "fa0": q(T, B.HW_FA0),
    "ksm_host_mode": struct.unpack_from("<I", T, B.HW_KSM_HOST_MODE)[0],
}
built = B.build_hwdata(sgx, host, Empty, reference=None, gravity_constants=gi.HWDATA_CONSTANTS,
                     leakage=mac_leakage, cores_per_cluster=cores_per_cluster)
runs = extract_runs(built, T)
bad = []
for s, val in runs:
    a = s & ~3
    for w in range(a, s + len(val), 4):
        v = struct.unpack_from("<I", T, w)[0]
        if v in adtvals:
            bad.append(hex(w))
covered = sum(len(v) for _, v in runs)
print(f"HWDATA residual: {len(runs)} runs, {covered} bytes; ADT-valued words in residual: {bad}")
if bad:
    sys.exit("refusing to write: residual contains ADT values; add rules or unresolved ranges first")

host_ob = {"addr_8284": q(X, B.OBJ481_ADDR_8284), "addr_11a4c": q(X, B.OBJ481_AON_PTD), "boot_time": q(X, B.OBJ481_BOOT_TIME)}
built_ob = B.build_obj481(sgx, host_ob, Empty, aon_ptd=B.aon_ptd_from_blob(adt_blob), reference=X,
                          leakage=mac_leakage, cores_per_cluster=cores_per_cluster, zero_runtime=False)
ob_runs = extract_runs(built_ob, X)
adtvals_ob = adtvals - {0x3F800000, 0x100}
max_power_vals = {181528, 0x48314600, 0xBBEAAA6D}
ob_bad = []
for s, val in ob_runs:
    a = s & ~3
    for w in range(a, s + len(val), 2):
        if w + 4 > len(X):
            continue
        v = struct.unpack_from("<I", X, w)[0]
        if v in adtvals_ob or v in max_power_vals or (0xB64C <= (v >> 16) <= 0xB64F):
            ob_bad.append(f"{w:#x}:{v:#x}")
ob_covered = sum(len(v) for _, v in ob_runs)
print(f"OBJ481 residual: {len(ob_runs)} runs, {ob_covered} bytes; suspect words in residual: {ob_bad}")
if ob_bad:
    sys.exit("refusing to write: OBJ481 residual contains ADT/fuse/timestamp values; add rules or unresolved ranges first")

with open(out_path, "w") as f:
    f.write('# SPDX-License-Identifier: GPL-2.0-only\n"""G17X CHIP constants for g17x_initdata_build (GENERATED by .offline/gen_chip_consts.py).\n\n'
            'Driver defaults observed in macOS 27.3 InitData on a T6050: values that the rules do not derive and that\n'
            'are not ADT values. LOCAL ONLY until reviewed: not yet checked against a second T6050 machine.\n"""\n\n')
    f.write("HWDATA_CHIP = (\n")
    for s, val in runs:
        f.write(f"    ({s:#06x}, bytes.fromhex(\"{val.hex()}\")),\n")
    f.write(")\n\nOBJ481_CHIP = (\n")
    for s, val in ob_runs:
        f.write(f"    ({s:#07x}, bytes.fromhex(\"{val.hex()}\")),\n")
    f.write(")\n\nREGISTER_RECORDS = (\n")
    for rec in host["register_records"]:
        f.write("    {" + ", ".join(f"{k!r}: {v:#x}" for k, v in rec.items()) + "},\n")
    f.write(")\n\nLEAK_GPU_TABLE = (\n")
    for row in LEAK_GPU_TABLE:
        f.write("    (" + ", ".join(repr(v) for v in row) + "),\n")
    f.write(")\n\nLEAK_AFR_TABLE = (\n")
    for row in LEAK_AFR_TABLE:
        f.write("    (" + ", ".join(repr(v) for v in row) + "),\n")
    f.write(")\n")
print("wrote", out_path)
