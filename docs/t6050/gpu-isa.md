# G17X shader instruction set: decoding notes

Status: early. These notes record what black-box experiments have established about the instruction
encoding of the M5 Max GPU (G17X). Each fact is marked:

- **Verified**: checked against many compiled samples, with a rule that predicts all of them;
- **Observed**: seen in a few samples, the rule is not proved yet;
- **Hypothesis**: a guess to test.

No Apple binaries or compiler output are reproduced here. Byte patterns appear only where they are part of
an encoding rule.

## 1. Method

The G13 disassembler from Dougall Johnson's [applegpu](https://github.com/dougallj/applegpu) does not decode
G17X code. It mis-parses every instruction of the add kernel. The G17X encoding is new, not a variant of G13.

Decoding works black-box, on the developer's own MacBook Pro M5 Max:

1. Write a small Metal kernel.
2. Compile it with the local macOS Metal compiler. `work/g17x-isa/corpus.py` uses applegpu's
   `metal-compile-tool` and `metal-archive-extractor` to get the compiled AGX Mach-O.
3. Or run it through the macOS driver. `work/g17x-isa/runtime.py` uses `work/agx-macos/oracle.m` and returns
   the program that the GPU actually ran, including the prolog that the driver links in.
4. Change one property of the kernel and compare the bytes.

The compiler output stays local (`work/g17x-isa/corpus/`, git-ignored).

## 2. Program containers

**Compiled kernel (Verified).** The binary-archive form is a Mach-O with CPU type `0x01000013`. Its
`__TEXT,__text` section holds two symbols:

- `_agc.main.constant_program` at offset 0;
- `_agc.main` at offset `0x40`.

Gaps are filled with the 2-byte filler `06 00` (§3.1).

**Launch program (Verified).** The CDM record of a dispatch (`gpu-compute-spec.md` §14) points at a launch
program, not at `_agc.main`. It is the driver's prolog followed by the kernel's compiled
`_agc.main.constant_program`. For the add kernel it is 177 bytes (0xB1). `work/g17x-isa/launch.py` writes it in
the syntax of our assembler (§5). In order, the prolog:

1. moves the argument-table address into r2:r3 (§3.3);
2. moves `0x100_00018020` into r16:r17 (§3.3, registers 16 and up);
3. loads the buffer pointers from the table: table+16 into r14:r15, table+0..15 into r10..r13 (§3.5);
4. loads the 64-bit word at `0x100_00018020` into r16:r17;
5. runs four instructions not decoded yet, two of which depend on the cluster count (below);
6. copies the pointers into uniform registers: u0..u3 from r10..r13, u4:u5 from r14:r15, u6:u7 from r16:r17
   (§3.8).

The compiled code then addresses buffer *n* of the kernel through the uniform pair at 16-bit-half index 4*n*
(§3.5, byte 1). The page at `0x10000018000` is read in step 4, which explains driver run 4's fault there.

The kernel body itself (`_agc.main`) is not in the launch program. It is in the pipeline-support region
(`gpu-compute-spec.md` §15).

**Cluster-dependent values (Observed, two data points).** Two prolog values differ between Gravity's G17G
launch program and the M5 Max one, by the same factor 4:

| Instruction | G17G (Gravity) | G17X (M5 Max) |
|---|---|---|
| byte 1 of the `C7` instruction at +0x40 | `0x03` | `0x0C` |
| immediate of the `mov32 r0` at +0x64 | `0x100` | `0x400` |

`launch.py` writes them as 3 × *clusters* and 0x100 × *clusters*. *clusters* = 4 gives the M5 Max bytes, and
1 gives Gravity's.

**Constant program (Observed).** Kernels that only store to memory have an empty constant program (just
`0e`). Kernels that load from device memory have the single instruction `23 00 07 02 42 20 a0 02` before
`0e`; its meaning is not decoded. Constant-address loads (`p[0]`, `p[4]`) are moved into the constant program.
It loads them into GPRs and copies them into uniforms (§3.8), and the body reads them as uniform operands.

## 3. Encodings

Register operands in most fields are **16-bit-half indexes**: register *rN* is `2N`. A 64-bit pair *rN:rN+1*
is named by its first half, `2N`.

### 3.1 Filler and end of program

| Bytes | Meaning | Status |
|---|---|---|
| `06 00` | filler between programs (no-op) | Verified |
| `0e` | last instruction of every program | Verified |

### 3.2 Register field of the move-immediate family

In opcode `x4` and `xC` instructions, the high nibble of byte 0 is the low four bits of the destination
register: `0C` writes r0, `1C` r1, `2C` r2, `3C` r3. **Verified**: kernels that keep several constants alive
allocate them in rising order.

### 3.3 Move 32-bit immediate: `xC`, 8 bytes

**Verified** on 35 samples (each single bit of the immediate, all ones, two random values, two floats):

| Bits of `imm` | Byte | Bits |
|---|---|---|
| [6:0] | 1 | [6:0]; bit 7 is always 1 |
| [10:7] | 4 | [4:1] |
| [12:11] | 5 | [3:2] |
| [20:13] | 6 | [7:0] |
| [24:21] | 7 | [3:0] |
| [31:25] | 3 | [7:1] |

Byte 2 is `02`. Its bit 6 is bit 4 of the destination register. **Verified**: the launch-program value
`42` writes r16 and r17, which later instructions read as half-indexes `0x20` and `0x22`.

The argument-table immediate in `gpu-compute-spec.md` §15.2 is this instruction: the program's first
instruction loads the low 32 bits of the table address into r2, and the second loads the high bits into r3.

### 3.4 Move small immediate: `x4`

| Form | Length | Rule | Status |
|---|---|---|---|
| short | 2 bytes | byte 1 bit 7 = 0; byte 1 = value 0..127 | Verified |
| long | 8 bytes | byte 1 bit 7 = 1 | Observed; layout differs from §3.3 |

The value 0 can also be written by the 4-byte instruction `xB 00 00 00` (high nibble = destination).
**Observed.**

### 3.5 Device memory: `xF` / `x7`, 8 bytes plus an extension

| Byte | Bits | Field | Status |
|---|---|---|---|
| 0 | [3:0] | `F`: 32-bit elements; `7`: 8- or 16-bit elements | Verified |
| 0 | [7:4] | value register, bits [3:0] (first register of a vector) | Verified |
| 1 | [7:0] | base: half-index of the 64-bit address pair. In kernels a uniform pair, in the prolog a GPR pair | Verified |
| 2 | [1:0] | always `3` | Observed |
| 2 | 6 | value register bit 4 | Verified (prolog) |
| 3 | [7:0] | index register, half-index (GPR or uniform) | Verified |
| 4 | 0 | 1 = store, 0 = load | Verified |
| 4 | [4:3] | load wait slot (0..3); consumers wait on it | Observed |
| 4 | [6:5] | vector count − 1 | Verified |
| 4 | 7 | set in prolog and constant-program loads | Observed |
| 5 | [7:0] | flags, meaning not decoded (`22`, `02`, `06`, `24`, `0c` seen) | Observed |
| 6–7 | b6 [7:5], b7 [4:0] | constant byte offset, 0..255 | Verified |
| 6 | 4 | not decoded; set in most forms | Observed |
| 7 | [6:5] | index scale: `2` for 4-byte, `3` for 8-byte, `0` for 16-byte elements | Observed |
| 7 | 7 | an extension follows | Verified |

The byte offset is in bytes: `o[1]` sets byte 6 bit 7 for 4-byte elements, bit 6 for 2-byte elements and
bit 5 for bytes. **Verified** on element offsets 0..63 of `uint` and on 1 of `ushort` and `uchar`.

Seen extensions:
- `41 00 80 00 00 00` on the last load before a wait;
- `00 20` on a store of a value that a load has just produced;
- `80 00` and `00 04` on the 16- and 8-bit forms.

Byte offsets of 256 and more use a 14-byte form, which is not decoded.

### 3.6 Thread position: `xC` with byte 2 = `10`, 4 bytes

`thread_position_in_grid` is read by a 4-byte instruction (bytes 1–3 `A0 10 06`) whose byte 0 high nibble
is the destination register. **Verified** in every compiled kernel that uses it.

### 3.7 Integer ALU: `23`, `27`, `37`, 8 to 12 bytes

Integer operations start with `23`, `27` or `37` and are 8 to 12 bytes long. In the 12-byte add of an 8-bit
constant (`x + k`, k = 1..255), the constant sits in:

| Bits of `k` | Byte | Bits |
|---|---|---|
| [1:0] | 1 | [1:0] |
| [4:2] | 3 | [7:5] |
| 5 | 5 | 7 |
| [7:6] | 8 | [1:0] |

**Observed** on k = 1..128 as single bits and on 3, 7 and 15. Larger constants are not inline: the compiler
places them in a uniform register. The rest of the format is not decoded.

### 3.8 Uniform move: `xB` with byte 2 = `09`, 4 bytes

`uN ← rM`: byte 0 high nibble is N (u0..u15), byte 1 is the half-index of rM. Byte 3 carries flags in bits
[7:5] (`24`, `44`, … `a4` in sequence in constant programs, `04` otherwise), probably a wait count. **Verified**
in the launch program (§2) and in constant programs.

### 3.9 Float ALU: `x9`

**Short form, 4 bytes (Verified on 17 instructions):**

| Byte | Field |
|---|---|
| 0 | `dst << 4 \| 9` (r0..r15) |
| 1 | `a << 1 \| 1` |
| 2 | operation: `18` fadd, `19` fmul, `1A` ffma (dst = a × b + dst). Bit 5: the next instruction reads the result. Bit 2: a 2-byte extension follows |
| 3 | `b << 1 \| 1` |

Seen extensions: `00 08` negates `b` (subtraction), and `00 20` is set on the first read of a register written
by a load (wait). **Observed.**

**Long form, 12 bytes: fadd (Verified on 43 instructions).** dst = (±|a|) + b, where b is a register or an
8-bit float immediate (§3.10). The bits of *D* (dst), *A* (register number of a) and *F* (half-index of b,
or the immediate):

| Byte | Bits | Field |
|---|---|---|
| 0 | `0x29`, bit 4 | D bit 0 |
| 1 | [1:0], 7 | F [1:0]; b cache hint |
| 2 | `0x04`, bit 5 | negate a |
| 3 | `0x0A`, [5:4], 7, 6 | F [3:2], F bit 4, F bit 5 |
| 4 | `0x22`, bit 3 | the next instruction reads the result |
| 5 | `0x20` | |
| 6 | `0xA0`, [3:2], 0 | `11` for an immediate b; immediate bit 7 (sign) |
| 7 | `0x02`, [4:3] | D [2:1] |
| 8 | 0, 1, 2, [4:3] | 1 for an immediate b; A bit 1; b discard hint; A [3:2] |
| 9 | 2, 3 | a cache hint; a discard hint |
| 10 | `0x10`, 1, 3, 0 | 1 for a register b; A bit 0; immediate bit 6 |
| 11 | 6 | absolute value of a |

The cache and discard hints mark the reuse of an operand. *Cache* is set when the next instruction reads the same
register again, and *discard* is set on its last use. They do not change the result, but the compiler always sets
them, so a byte-exact match needs them.

The 14-byte fmul and 16-byte ffma long forms are not decoded.

### 3.10 8-bit float immediate

The long-form float ALU takes an 8-bit float immediate: 1 sign bit, 3 exponent bits (bias 3) and 4 mantissa
bits. Exponent 0 is denormal (0.m × 2⁻²). 1.0 is `0x30`, 0.125 is `0x08` and 31.0 is `0x7F`. **Verified** on
19 values. Other constants (for example 0.1 or 100) come from a uniform register.

## 4. Open questions

1. The length rule for all opcodes.
2. Memory flags in byte 5, byte 6 bit 4 and the 14-byte large-offset form.
3. Long-form fmul and ffma, and the integer ALU format.
4. Five launch-program instructions: `07 00 00 0c …`, `C7 …` (cluster-dependent), the 12-byte `00 01 07 …`,
   the 8-byte `x4` long form, and the two integer ALU instructions. Also the constant-program
   `23 00 07 02 42 20 a0 02`.
5. What wait slots and hint bits do on the hardware.

## 5. Assembler

`work/g17x-isa/asm.py` (MIT) encodes the decoded forms: `mov32`, `mov7`, `tid`, `ld`/`st`, `movu`, short
`fadd`/`fmul`/`ffma` and long `fadd.l`. A form that is not decoded yet is written as a `raw` line with a name, so
every byte has a source line. The launch program is `work/g17x-isa/launch.py` (GPL-2.0, derived from Gravity's
`g17g_add`).

`work/g17x-isa/test_asm.py` checks the assembler against the local compiler and runs offline:

- the whole add-kernel body;
- 42 more long-form fadd instructions;
- 17 short-form fadd, fmul, ffma and fsub instructions, including a sum chain;
- the launch program, against Gravity's G17G bytes and the M5 Max capture.

All 50 match byte for byte. `work/agx-local/gen_compute_inputs.py` now takes the launch program from the
assembler. It checks the result against the old path (Gravity's bytes with the G17X patches), and the image it
writes is identical to the one validated on the device in driver run 12.
