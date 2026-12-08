#!/usr/bin/env python3
"""Local-only input image for agx_compute_test (never committed or published).

Builds one add-kernel work the way the validated run-73 compute suite built its wave commands
(Gravity build_add_compute_graph at the wave-0 caller addresses, macos shader/support/resource layout)
and writes the caller pages to one file the device test loads at runtime:

  header  "AGXCIN01", u32 npages, u32 0, u64 cdm_base, cdm_end, buf_a, buf_b, buf_out, res_va
  pages   u64 va, u32 flags (bit0 writable), u32 len (= 0x4000), body

The file holds the macOS-derived shader bytes and pipeline-support region: keep it on the ESP / locally.
usage: gen_compute_inputs.py <g17x-support.bin> <out.bin>
"""
import os
import struct
import sys

A = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, A)
sys.path.insert(0, A + "/.offline/pyl")
# GRAVITY_PROXYCLIENT: a Gravity m1n1 checkout's proxyclient dir (Python >= 3.10, `pip install construct`)
if os.environ.get("GRAVITY_PROXYCLIENT"):
    sys.path.insert(0, os.environ["GRAVITY_PROXYCLIENT"])
from m1n1.drm_shim.g17g_backend import build_add_compute_graph, context1_page_images  # noqa: E402
import g17x_compute as gx  # noqa: E402
sys.path.insert(0, os.path.join(A, "..", "g17x-isa"))
from launch import launch_program  # noqa: E402

PAGE = 0x4000
BASE = 0x10001000000


def main():
    support = open(sys.argv[1], "rb").read()
    res_va = BASE + 0x50000
    bufs = (BASE + 0x30000, BASE + 0x34000, BASE + 0x38000)
    va_a = [float((-1) ** i * (i + 1)) for i in range(64)]
    va_b = [float(0.125 + (0.0 if i % 7 == 0 else i * 0.5)) for i in range(64)]
    wg = build_add_compute_graph(values_a=va_a, values_b=va_b, caller_shader_address=BASE,
                                 caller_cdm_address=BASE + 0x10000, caller_resource_address=res_va,
                                 first_dispatch_buffers=bufs)
    for sa in wg["shader_addresses"]:
        # The launch program comes from our assembler (work/g17x-isa/launch.py); the old path (Gravity's G17G
        # bytes with the G17X patches) is kept only as a cross-check.
        legacy = gx.g17x_shader_page(wg["context1_writes"][sa], "macos")
        ncopies = sum(1 for k in range(0, len(legacy), gx.SHADER_STRIDE) if legacy[k] == 0x2C)
        page = bytearray(len(legacy))
        for k in range(ncopies):
            prog = launch_program(res_va + gx.RES_G17X_BASE + (k + 1) * 0x20, clusters=4)
            page[k * gx.SHADER_STRIDE:k * gx.SHADER_STRIDE + len(prog)] = prog
        if bytes(page) != bytes(legacy):
            raise SystemExit("assembled launch program differs from the legacy shader page")
        wg["context1_writes"][sa] = bytes(page)
    if not gx.g17x_support_writes(wg["context1_writes"], "macos", "macos", support):
        raise SystemExit("support layout not applied")
    own = {(addr + o) & ~(PAGE - 1) for addr, body in wg["context1_writes"].items()
           for o in list(range(0, len(bytes(body)), PAGE)) + [max(len(bytes(body)) - 1, 0)]}
    wg["context1_dvas"] = tuple(sorted(set(map(int, wg["context1_dvas"])) | own))
    imgs = context1_page_images(wg)
    imgs[res_va] = gx.g17x_resource_page(imgs[res_va])
    want = [BASE, BASE + 0x10000, res_va, *bufs] + [gx.SUPPORT_DVA + i * PAGE for i in range(gx.SUPPORT_PAGES)]
    ro = {BASE + 0x10000} | {gx.SUPPORT_DVA + i * PAGE for i in range(gx.SUPPORT_PAGES)}
    extra = sorted(set(imgs) - set(want))
    if extra:
        print("note: private graph pages not exported:", len(extra))
    # Gravity's user-range zero pages (driver run 4: work 0 faulted at 0x10000018000 without them) are the
    # driver's now: it maps them at queue creation (agx_compute.c, agx_fixed_runs) and refuses binds there.
    cdm_base = wg["cdm_addresses"][0]
    cdm_end = cdm_base + wg["cdm_size"]
    if not BASE + 0x10000 <= cdm_base < cdm_end <= BASE + 0x10000 + PAGE:
        raise SystemExit("cdm stream is not inside its page")
    out = bytearray(b"AGXCIN01" + struct.pack("<II6Q", len(want), 0, cdm_base, cdm_end, *bufs, res_va))
    for va in want:
        body = bytes(imgs[va]).ljust(PAGE, b"\0")
        if len(body) != PAGE:
            raise SystemExit(f"page {va:#x} is not one page")
        out += struct.pack("<QII", va, 0 if va in ro else 1, PAGE) + body
    spec = wg["dispatch_outputs"][0]
    if tuple(spec["output"] for _ in [0]) != (bufs[2],) or spec["buffer_a"] != bufs[0] or spec["buffer_b"] != bufs[1]:
        raise SystemExit("dispatch buffer layout differs from the test's")
    with open(sys.argv[2], "wb") as f:
        f.write(out)
    print(f"{sys.argv[2]}: {len(want)} pages, cdm {cdm_end - cdm_base:#x} bytes, ro {len(ro)}")


if __name__ == "__main__":
    main()
