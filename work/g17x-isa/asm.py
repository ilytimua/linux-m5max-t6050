# SPDX-License-Identifier: MIT
"""Minimal G17X (Apple M5 GPU) assembler.

Encodings come from black-box decoding (docs/t6050/gpu-isa.md); the section numbers below refer to it.
Forms whose fields are not decoded yet are written with `raw` and a name, so every byte of a program has a
source line and the undecoded part stays visible.

Text syntax, one instruction per line, `;` starts a comment:

    mov32  r2, 0x10529a0          ; §3.3  32-bit immediate (r0..r31)
    mov7   r1, 5                  ; §3.4  short immediate 0..127
    tid    r1                     ; §3.6  thread_position_in_grid.x
    ld     r0, base=4, idx=2, slot=3, flags=0x22, scale=2, off=0      ; §3.5
    st     r0, base=8, idx=2, flags=0x06, scale=2, h=1
    movu   u4, r14, wait=0x44     ; §3.8  uniform <- GPR
    fadd   r1, r5, r1             ; §3.9  short float ALU
    raw    name, 07 00 00 0c 00 00 00 00
    end                           ; §3.1
"""
import re
import struct

# ---------------------------------------------------------------------------------------------------------------
# Encoders


def _reg(r, prefix="r"):
    if isinstance(r, int):
        return r
    m = re.fullmatch(prefix + r"(\d+)", r.strip())
    if not m:
        raise ValueError(f"expected {prefix}N, got {r!r}")
    return int(m.group(1))


def mov32(dst, imm):
    """§3.3: xC, 8 bytes. Destination r0..r31: low nibble in byte 0, bit 4 in byte 2 bit 6."""
    dst, imm = _reg(dst), imm & 0xFFFFFFFF
    if not 0 <= dst < 32:
        raise ValueError("mov32 destination out of range")
    return bytes([
        (dst & 0xF) << 4 | 0xC,
        0x80 | (imm & 0x7F),
        0x02 | (dst >> 4) << 6,
        ((imm >> 25) & 0x7F) << 1,
        ((imm >> 7) & 0xF) << 1,
        ((imm >> 11) & 0x3) << 2,
        (imm >> 13) & 0xFF,
        (imm >> 21) & 0xF,
    ])


def mov7(dst, imm):
    """§3.4: x4 short form, 2 bytes, value 0..127."""
    dst = _reg(dst)
    if not 0 <= dst < 16 or not 0 <= imm < 128:
        raise ValueError("mov7 operand out of range")
    return bytes([dst << 4 | 0x4, imm])


def tid(dst):
    """§3.6: thread_position_in_grid.x into dst."""
    dst = _reg(dst)
    if not 0 <= dst < 16:
        raise ValueError("tid destination out of range")
    return bytes([dst << 4 | 0xC, 0xA0, 0x10, 0x06])


def mem(load, val, base, idx=0, size=32, count=1, slot=0, flags=0, scale=0, off=0, h=0, b4hi=0, ext=b""):
    """§3.5: device load/store, 8-byte base form plus an optional extension.

    val: value register (r0..r31; bit 4 in byte 2 bit 6). base: 64-bit base pair as a 16-bit-half index
    (byte 1). idx: index register as a 16-bit-half index (byte 3). off: byte offset 0..255.
    flags (byte 5), scale (byte 7 [6:5]), h (byte 6 bit 4), b4hi (byte 4 bit 7) and ext are written as
    observed; their meaning is in gpu-isa.md §3.5.
    """
    val = _reg(val)
    if not 0 <= val < 32 or not 1 <= count <= 4 or not 0 <= off < 256 or not 0 <= slot < 4:
        raise ValueError("mem operand out of range")
    b4 = (0x00 if load else 0x01) | (count - 1) << 5 | slot << 3 | b4hi << 7
    b7 = (off >> 3) | scale << 5 | (0x80 if ext else 0)
    return bytes([
        (val & 0xF) << 4 | (0xF if size == 32 else 0x7),
        base,
        0x03 | (val >> 4) << 6,
        idx,
        b4,
        flags,
        (off & 7) << 5 | h << 4,
        b7,
    ]) + bytes(ext)


def movu(dst, src, wait=0x04):
    """§3.8: xB with byte 2 = 09: uniform u0..u15 <- GPR (byte 1: 16-bit-half index of the source)."""
    dst, src = _reg(dst, "u"), _reg(src)
    if not 0 <= dst < 16 or not 0 <= src < 128:
        raise ValueError("movu operand out of range")
    return bytes([dst << 4 | 0xB, src * 2, 0x09, wait])


FOPS = {"fadd": 0x18, "fmul": 0x19, "ffma": 0x1A}


def falu_short(op, dst, a, b, fwd=0, ext=b""):
    """§3.9: x9 short float ALU, 4 bytes: dst = a OP b (ffma: dst = a * b + dst).

    ext: the optional 2-byte extension (byte 2 bit 2 set): `00 08` negates b, `00 20` is set on the first
    read of a register loaded by a not yet waited-for load (Observed)."""
    dst, a, b = _reg(dst), _reg(a), _reg(b)
    if not all(0 <= r < 16 for r in (dst,)) or not all(0 <= r < 128 for r in (a, b)):
        raise ValueError("float ALU register out of range")
    ext = bytes(ext)
    if len(ext) not in (0, 2):
        raise ValueError("short float ALU extension is 2 bytes")
    return bytes([dst << 4 | 0x9, a << 1 | 1, FOPS[op] | fwd << 5 | (4 if ext else 0), b << 1 | 1]) + ext


def _fp8(x):
    """§3.10: 8-bit float immediate (1 sign, 3 exponent bits with bias 3, 4 mantissa bits). None if x has
    no exact fp8 form."""
    import math
    if x == 0 or math.isnan(x) or math.isinf(x):
        return None
    s = 0x80 if x < 0 else 0
    a = abs(x)
    for e in range(8):
        for m in range(16):
            v = (m / 16) * 2.0 ** (1 - 3) if e == 0 else (1 + m / 16) * 2.0 ** (e - 3)
            if v == a:
                return s | e << 4 | m
    return None


def fadd_long(dst, a, b, neg_a=0, abs_a=0, cache_a=0, discard_a=1, cache_b=0, discard_b=1, fwd=0):
    """§3.9 long form, 12 bytes: dst = (±|a|) + b. b is a register (r0..r63) or a float with an fp8 form.

    The cache/discard pairs are the operand-reuse hints: cache when the next instruction reads the same
    register again, discard on its last use.
    """
    dst, a = _reg(dst), _reg(a)
    if not 0 <= dst < 8 or not 0 <= a < 16:
        raise ValueError("fadd_long: dst r0..r7 and a r0..r15 are decoded so far")
    if isinstance(b, float):
        f, imm, cache_b, discard_b = _fp8(b), True, 0, 0
        if f is None:
            raise ValueError(f"{b} has no fp8 form")
    else:
        f, imm = _reg(b) * 2, False
        if not 0 <= f < 64:
            raise ValueError("fadd_long: b r0..r31")
    bb = [0] * 12
    bb[0] = 0x29 | (dst & 1) << 4
    bb[1] = (f & 3) | cache_b << 7
    bb[2] = 0x04 | neg_a << 5
    bb[3] = 0x0A | ((f >> 2) & 3) << 4 | ((f >> 4) & 1) << 7 | ((f >> 5) & 1) << 6
    bb[4] = 0x22 | fwd << 3
    bb[5] = 0x20
    bb[6] = 0xA0 | (0x0C | (f >> 7) if imm else 0)
    bb[7] = 0x02 | ((dst >> 1) & 3) << 3
    bb[8] = (1 if imm else 0) | ((a >> 1) & 1) << 1 | discard_b << 2 | ((a >> 2) & 3) << 3
    bb[9] = cache_a << 2 | discard_a << 3
    bb[10] = 0x10 | (0 if imm else 0x02) | (a & 1) << 3 | (((f >> 6) & 1) if imm else 0)
    bb[11] = abs_a << 6
    return bytes(bb)


def end():
    return b"\x0e"


# ---------------------------------------------------------------------------------------------------------------
# Text front end

def _num(s):
    return int(s, 0)


def _kv(args):
    pos, kw = [], {}
    for a in args:
        if "=" in a:
            k, v = a.split("=", 1)
            kw[k.strip()] = v.strip()
        else:
            pos.append(a.strip())
    return pos, kw


def _mem_line(load, args):
    pos, kw = _kv(args)
    ints = {k: _num(v) for k, v in kw.items() if k != "ext"}
    ext = bytes.fromhex(kw["ext"]) if "ext" in kw else b""
    return mem(load, pos[0], ext=ext, **ints)


def assemble_line(line):
    line = line.split(";", 1)[0].strip()
    if not line:
        return b""
    op, _, rest = line.partition(" ")
    args = [a for a in rest.split(",")] if rest.strip() else []
    if op == "mov32":
        return mov32(args[0], _num(args[1]))
    if op == "mov7":
        return mov7(args[0], _num(args[1]))
    if op == "tid":
        return tid(args[0])
    if op in ("ld", "st"):
        return _mem_line(op == "ld", args)
    if op == "movu":
        pos, kw = _kv(args)
        return movu(pos[0], pos[1], **{k: _num(v) for k, v in kw.items()})
    if op == "fadd.l":
        pos, kw = _kv(args)
        b = float(pos[2].rstrip("f")) if re.fullmatch(r"-?[0-9.]+f?", pos[2]) else pos[2]
        return fadd_long(pos[0], pos[1], b, **{k: _num(v) for k, v in kw.items()})
    if op in FOPS:
        pos, kw = _kv(args)
        ext = bytes.fromhex(kw.pop("ext")) if "ext" in kw else b""
        return falu_short(op, *pos, ext=ext, **{k: _num(v) for k, v in kw.items()})
    if op == "raw":
        _name, _, hexbytes = rest.partition(",")
        return bytes.fromhex(hexbytes)
    if op == "end":
        return end()
    raise ValueError(f"unknown instruction {op!r}")


def assemble(text):
    out = bytearray()
    for n, line in enumerate(text.splitlines(), 1):
        try:
            out += assemble_line(line)
        except Exception as e:
            raise ValueError(f"line {n}: {line.strip()}: {e}") from None
    return bytes(out)
