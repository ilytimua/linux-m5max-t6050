#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Direct (non-hypervisor) Linux boot for t6050 bring-up.

Stripped-down tools/linux.py: no cpufreq_init() (unsupported on t6050),
no secondary CPU start (the bring-up DT has only the boot CPU), no u-boot.
"""
import sys, pathlib
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))

import argparse

parser = argparse.ArgumentParser(description='t6050 direct Linux loader')
parser.add_argument('kernel', type=pathlib.Path, help="Image.gz")
parser.add_argument('dtb', type=pathlib.Path)
parser.add_argument('initramfs', type=pathlib.Path)
parser.add_argument('-b', '--bootargs', type=str, required=True)
parser.add_argument('--hide', action='append', default=None, metavar='NODE',
                    help="ADT node name to hide from m1n1 (renamed in place, same length)")
args = parser.parse_args()

# DAPF writes to these DARTs raise an SError on t6050 (Exclave-owned AOP/ISP)
if args.hide is None:
    args.hide = ["dart-aop", "dart-isp0"]

from m1n1.setup import *


def hide_adt_node(name):
    """Rename an ADT node in m1n1's live ADT without changing its size.

    m1n1 keeps pointers into the ADT, so the tree must not be rebuilt;
    only the last character of the node's "name" property is changed.
    """
    adt = u.get_adt()
    adt_base = (u.ba.devtree - u.ba.virt_base + u.ba.phys_base) & 0xffffffffffffffff
    value = name.encode() + b"\0"
    needle = b"name".ljust(32, b"\0") + len(value).to_bytes(4, "little") + value
    off = adt.find(needle)
    if off < 0 or adt.find(needle, off + 1) >= 0:
        print(f"ADT: node {name} not found or not unique, leaving it")
        return
    pos = off + 36 + len(name) - 1
    iface.writemem(adt_base + pos, b"X")
    print(f"ADT: hid {name} -> {name[:-1]}X")


for name in args.hide:
    hide_adt_node(name)

# Early framebuffer console (kernel patch kernel/patches/applefb_earlycon.py):
# describe the iBoot framebuffer, skipping the rows under the camera notch.
v = u.ba.video
base, width, height, stride = int(v.base), int(v.width), int(v.height), int(v.stride)
skip = 80
applefb = f"applefb={base + skip * stride:x},{width},{height - skip},{stride}"
args.bootargs = f"{applefb} earlycon=efifb {args.bootargs}"

kernel_gz = args.kernel.read_bytes()
dtb = bytearray(args.dtb.read_bytes())

# MTP firmware segments: the DT carries placeholder physical addresses
# 0xdead0000_0000000N in /reserved-memory; fill in the live ones from the ADT.
import struct
seg = u.adt["/arm-io/mtp"]._properties.get("segment-ranges", b"")
for i in range(len(seg) // 32):
    phys, iova, remap, size = struct.unpack_from("<QQQQ", seg, 32 * i)
    needle = struct.pack(">Q", 0xdead000000000000 | i)
    off = dtb.find(needle)
    if off < 0 or dtb.find(needle, off + 1) >= 0:
        print(f"MTP seg{i}: placeholder not found or not unique, leaving it")
        continue
    dtb[off:off + 8] = struct.pack(">Q", phys)
    print(f"MTP seg{i}: phys {phys:#x} iova {iova:#x} size {size & 0xffffffff:#x}")
if dtb.find(struct.pack(">I", 0xdead0000)) >= 0:
    print("WARNING: unpatched MTP placeholder left in DTB")
dtb = bytes(dtb)
initramfs = args.initramfs.read_bytes()

print(f'Setting boot args: "{args.bootargs}"')
p.kboot_set_chosen("bootargs", args.bootargs)

gz_addr = u.malloc(len(kernel_gz))
print(f"Loading {len(kernel_gz)} bytes of Image.gz to {gz_addr:#x}...")
iface.writemem(gz_addr, kernel_gz, True)

dtb_addr = u.malloc(len(dtb))
print(f"Loading DTB to {dtb_addr:#x}...")
iface.writemem(dtb_addr, dtb)

kernel_size = 512 * 1024 * 1024
kernel_base = u.memalign(2 * 1024 * 1024, kernel_size)
print(f"Kernel base: {kernel_base:#x}")

initramfs_base = u.memalign(65536, len(initramfs))
print(f"Loading {len(initramfs)} initramfs bytes to {initramfs_base:#x}...")
iface.writemem(initramfs_base, initramfs, True)
p.kboot_set_initrd(initramfs_base, len(initramfs))

if p.kboot_prepare_dt(dtb_addr):
    print("DT prepare failed")
    sys.exit(1)
print("DT prepared")

iface.dev.timeout = 40
print("Uncompressing kernel...")
size = p.gzdec(gz_addr, len(kernel_gz), kernel_base, kernel_size)
if size < 0:
    raise Exception("Decompression error!")
print(f"Kernel: {size} bytes")

p.dc_cvau(kernel_base, size)
p.ic_ivau(kernel_base, size)

u.msr(DAIF, 0xc0)
print("Booting Linux. From here on, output is on the MacBook screen.")
p.kboot_boot(kernel_base)
