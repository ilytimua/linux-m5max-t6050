# SPDX-License-Identifier: GPL-2.0-only
"""The G17X compute launch program, written in asm.py syntax.

Derived from the g17g_add launch program of Gravity Linux's G17G drm-shim (GPL-2.0,
work/ext/gravity-m1n1/proxyclient/m1n1/drm_shim/g17g_compute.py): the `raw` lines are its bytes for the
forms not decoded yet. `clusters` scales the two cluster-dependent values: 1 gives Gravity's G17G bytes,
4 the M5 Max (G17X) bytes.

The CDM record of a compute dispatch points at this program (gpu-compute-spec.md §14). It is the driver's
prolog followed by the kernel's compiled constant program. The prolog loads the argument-table address,
copies the buffer pointers into uniform registers u0..u5 and the word at 0x100_00018020 into u6..u7,
and runs the per-cluster setup. Forms not decoded yet are `raw` lines (gpu-isa.md §4).

    from launch import launch_program
    prog = launch_program(table_va, clusters=4)
"""
from asm import assemble

FIXED_PTR = 0x100_00018020      # driver-owned read-only page, gpu-compute-spec.md §6.2


def launch_source(table_va, clusters):
    lo, hi = table_va & 0xFFFFFFFF, table_va >> 32
    flo, fhi = FIXED_PTR & 0xFFFFFFFF, FIXED_PTR >> 32
    return f"""
    mov32  r2, {lo:#x}                 ; argument table, low word
    mov32  r3, {hi:#x}                 ; argument table, high word
    mov32  r16, {flo:#x}               ; fixed pointer, low word
    mov32  r17, {fhi:#x}               ; fixed pointer, high word
    ld     r14, base=4, count=2, slot=1, b4hi=1, flags=0x0c, off=16, scale=2   ; r14:r15 = table[16]
    ld     r10, base=4, count=4, slot=1, b4hi=1, flags=0x0c, off=0, scale=2    ; r10..r13 = table[0]
    ld     r16, base=32, count=2, slot=1, b4hi=1, flags=0x0c, off=0, scale=2   ; r16:r17 = [fixed pointer]
    raw    wait?, 07 00 00 0c 00 00 00 00
    raw    cluster-setup, c7 {3 * clusters:02x} 40 0e 00 00 00 00
    raw    unknown-12, 00 01 07 00 00 0d 00 00 00 00 00 00
    mov32  r1, 0
    raw    x4-long, 34 81 01 00 20 00 a0 02
    mov32  r0, {0x100 * clusters:#x}
    raw    int-alu, 27 04 04 1a 21 00 a3 02 88 80 00 00
    mov32  r1, 0x100
    raw    int-alu, 27 04 04 00 30 00 a4 12
    movu   u4, r14, wait=0x44
    movu   u5, r15
    movu   u0, r10
    movu   u1, r11
    movu   u2, r12
    movu   u3, r13
    movu   u6, r16
    movu   u7, r17
    ; compiled constant program of a kernel that loads from device memory
    raw    load-setup, 23 00 07 02 42 20 a0 02
    end
"""


def launch_program(table_va, clusters):
    return assemble(launch_source(table_va, clusters))
