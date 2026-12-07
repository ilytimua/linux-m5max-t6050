#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Find the G17X pipeline-support region in an `add64 --scan DIR` capture and save it as g17x-support.bin.

The macOS GPU driver maps a 4-page (64 KiB) pipeline-support region at GPU VA 0x10000000000 for compute
pipelines. Compiled G17X kernels call a helper in it (docs/t6050/gpu-compute-spec.md §15.3, §16). `add64 --scan`
saves the GPU memory regions mapped into its own process as r<cpu address>-<size>.bin. This tool picks the
64 KiB region that has the G17X layout of Gravity's records:
  - Gravity's 48-byte G17G helper (its page +0x3C0) at +0xCC0;
  - Gravity's 16-byte record (its page +0x2A0) at +0x4A0/+0x4B0 .. +0xBA0/+0xBB0.

The output is Apple driver output from YOUR machine. Use it locally; do not redistribute it.

usage: extract_g17x_support.py --gravity <m1n1>/proxyclient <add64 scan dir> <out g17x-support.bin>
"""
import argparse
import glob
import os
import sys

PAGE = 0x4000
SIZE = 4 * PAGE
SUPPORT_DVA = 0x10000000000
HELPER_G17G, HELPER_G17X, HELPER_LEN = 0x3C0, 0xCC0, 0x30
REC_G17G, REC_LEN = 0x2A0, 0x10
REC_G17X = tuple(0x400 + 0x100 * b + o for b in range(8) for o in (0xA0, 0xB0))


def gravity_page(proxyclient):
    """Gravity's published G17G pipeline-support page (from its add-kernel graph builder)."""
    sys.path.insert(0, os.path.abspath(proxyclient))
    from m1n1.drm_shim.g17g_backend import build_add_compute_graph
    page = bytes(build_add_compute_graph()["context1_writes"][SUPPORT_DVA])
    helper = page[HELPER_G17G:HELPER_G17G + HELPER_LEN]
    rec = page[REC_G17G:REC_G17G + REC_LEN]
    if not any(helper) or not any(rec):
        raise SystemExit("Gravity's support page has no helper/record: wrong proxyclient version?")
    return helper, rec


def matches(d, helper, rec):
    return (len(d) == SIZE and d[HELPER_G17X:HELPER_G17X + HELPER_LEN] == helper
            and all(d[o:o + REC_LEN] == rec for o in REC_G17X))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gravity", required=True, help="Gravity m1n1 checkout's proxyclient directory")
    ap.add_argument("scan_dir")
    ap.add_argument("out")
    a = ap.parse_args()
    helper, rec = gravity_page(a.gravity)
    hits = []
    for f in sorted(glob.glob(os.path.join(a.scan_dir, "r*.bin"))):
        d = open(f, "rb").read()
        if matches(d, helper, rec):
            hits.append((f, d))
    if not hits:
        raise SystemExit("no 64 KiB region with the G17X support layout: run `add64 --scan DIR` again")
    if len({d for _, d in hits}) != 1:
        raise SystemExit(f"{len(hits)} different candidate regions: " + ", ".join(f for f, _ in hits))
    with open(a.out, "wb") as o:
        o.write(hits[0][1])
    print(f"{a.out}: {SIZE:#x} bytes from {os.path.basename(hits[0][0])}")


if __name__ == "__main__":
    main()
