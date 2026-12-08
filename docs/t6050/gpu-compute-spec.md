# G17X Compute Submission Protocol

**Apple M5 Max (T6050) GPU: firmware interface for compute work**

| | |
|---|---|
| Document | G17X_COMPUTE_SPEC |
| Revision | 0.3 (draft) |
| Date | 2026-12-08 |
| Status | Working draft. Describes a validated reference implementation; not a complete hardware description. |
| Hardware | MacBook Pro, M5 Max (SoC T6050), GPU generation G17X, 4 GPU clusters |
| Firmware | GPU firmware shipped with macOS 27.3 (build 26C5035r) |
| Baseline | Gravity Linux G17G drm-shim (m1n1 proxyclient, GPL-2.0) |
| License | GPL-2.0-only (this text derives from GPL-2.0 code; see §19) |

---

## Contents

1. [Scope and audience](#1-scope-and-audience)
2. [Conventions](#2-conventions)
3. [Relationship to G17G and to Gravity](#3-relationship-to-g17g-and-to-gravity)
4. [Hardware identification](#4-hardware-identification)
5. [Firmware, boot and InitData](#5-firmware-boot-and-initdata)
6. [Address spaces](#6-address-spaces)
7. [Event rings](#7-event-rings)
8. [Queues and submission](#8-queues-and-submission)
9. [Work item (selector 3)](#9-work-item-selector-3)
10. [Shared support object and hardware buffer ID](#10-shared-support-object-and-hardware-buffer-id)
11. [USC private-memory pool descriptor](#11-usc-private-memory-pool-descriptor)
12. [Scratch window](#12-scratch-window)
13. [Resource area and argument table](#13-resource-area-and-argument-table)
14. [CDM command stream](#14-cdm-command-stream)
15. [Shader binary interface](#15-shader-binary-interface)
16. [Pipeline-support region](#16-pipeline-support-region)
17. [Faults and diagnostics](#17-faults-and-diagnostics)
18. [Validation](#18-validation)
19. [Provenance and licensing](#19-provenance-and-licensing)
20. [Open questions](#20-open-questions)
- [Appendix A. Glossary](#appendix-a-glossary)
- [Appendix B. Failure signatures](#appendix-b-failure-signatures)
- [Appendix C. Revision history](#appendix-c-revision-history)

---

## 1. Scope and audience

This document specifies how a host submits compute work to the G17X GPU firmware: the memory objects the host builds, their layouts, the register program carried by every work, and the rules that keep a long chain of works stable. It is written for people who implement a Linux kernel driver (drm/asahi or a successor) and a user-space stack (Mesa) for G17X.

**In scope:**

- firmware bring-up inputs that differ from G17G;
- address-space layout for compute;
- queue, work and dispatch objects;
- the hardware buffer ID and USC private-memory rules;
- the binary interface between the command stream and a compiled compute shader;
- failure signatures and how to diagnose them.

**Out of scope:**

- render (vertex/fragment) submission;
- power and performance management beyond the inputs the firmware requires;
- the G17 shader instruction set, which is not decoded (§15, §20);
- display, media and other coprocessors.

The protocol has been exercised on one machine with one firmware version. Everything here is tied to that firmware build. Another firmware version MUST be revalidated before these layouts are relied on.

## 2. Conventions

### 2.1 Notation

- All numbers are hexadecimal when written with `0x`, decimal otherwise.
- All multi-byte fields are little-endian.
- `+0xNN` is a byte offset from the start of the object being described.
- `u8/u16/u32/u64` are unsigned integers of that width. Fields may be unaligned; the layout says so where it matters.
- `bits [h:l]` counts from bit 0, the least significant bit.
- A *page* is 16 KiB (`0x4000`) unless the text says *4 KiB entry*.
- *Firmware VA* is an address in the firmware's own address space (`0xFFFFFC20_xxxxxxxx`). *GPU VA* or *context-1 VA* is an address in the GPU context that compute work runs in.

### 2.2 Requirement words

**MUST**, **MUST NOT**, **SHOULD** and **MAY** follow RFC 2119. Here they mean what the validated implementation does and what a deviation is known to break. A value marked MUST without a failure reference has not been tested with other values. Treat such a deviation as untested, not as known-bad.

### 2.3 Provenance tags

Each fact carries one tag that says where it comes from:

| Tag | Source |
|---|---|
| **[GRV]** | Gravity Linux G17G drm-shim, GPL-2.0, used unchanged on G17X |
| **[DEV]** | Established by us on G17X hardware: a failing run, a fix, then passing runs |
| **[REF]** | Observed in the behaviour of the stock macOS driver on the same machine, for interoperability only. No Apple code or data is reproduced here; only offsets, sizes, counts and field meanings (§19). |

### 2.4 Confidence levels

| Level | Meaning |
|---|---|
| **Verified** | Exercised on hardware by the strict chain test (§18); breaking it was shown to fail, or the value was confirmed by a passing run after a fix |
| **Observed** | Seen consistently in the reference, used as is, not varied |
| **Hypothesis** | An explanation that fits the data and has not been proven |

Where a statement has no level, it is **Verified**.

## 3. Relationship to G17G and to Gravity

G17X is the 4-cluster member of the G17 GPU family. Gravity Linux published a working compute path for G17G (M5, T8142) as a Python drm-shim on m1n1. That path is the baseline here. **Most of the protocol is unchanged.** G17X needs the following deltas:

| Area | G17X change | Section |
|---|---|---|
| InitData | larger HWDATA, a larger secondary-config object, two new pointers | §5.3 |
| Page retirement | event-ring pages must stay mapped | §6.3, §7 |
| Register program | scratch offsets scaled about 4×, hwbuf ID coupling, context/flush encoding | §9.3 |
| Work-item tail | moved 6 bytes earlier, new constants | §9.4 |
| Shared support | new layout | §10 |
| USC private memory | a pool descriptor the host must write | §11 |
| Scratch | 32 pages instead of 8 | §12 |
| Resource area | table moved from `+0x14A0` to `+0x29A0` | §13 |
| Shader interface | helper at `+0xCC0`, absolute table address | §15 |
| Pipeline-support region | more content required | §16 |

Gravity's module and function names are cited where they help a reader find the baseline code. They are names in GPL-2.0 sources, not Apple names.

## 4. Hardware identification

| Property | Value | Notes |
|---|---|---|
| SoC | T6050 (M5 Max) | |
| GPU generation | G17X | G17G is the M5 base part |
| GPU clusters | 4 | In the single 64-element dispatch, only clusters 0 and 1 reported USC activity (§17.2) |
| MMU page size | 16 KiB | |
| GPU MMIO base | `reg[0]` of ADT node `/arm-io/sgx` | Read at runtime. Never hard-code. |
| Firmware coprocessors | two ASCs, called *primary* and *secondary (GFX1)* in this document | [GRV] |
| Mailbox endpoints | `0x21` doorbell / work notification; `0x1` crash reports | [GRV] |

A driver MUST read everything machine-specific from the Apple Device Tree at runtime:

- MMIO bases;
- performance-state tables;
- calibration values and tunables.

Such values MUST NOT be compiled in, committed, printed in logs or published. They differ between machines.

## 5. Firmware, boot and InitData

### 5.1 Firmware image

The GPU firmware is an Apple binary. A driver or installer MUST obtain it from the user's own macOS installation at install time. It MUST NOT be redistributed. This matches established Asahi Linux practice.

### 5.2 Boot sequence

The validated boot uses Gravity's G17G boot runtime with G17X inputs. Two options differ from Gravity's defaults:

- **Handoff mode "probe".** The host reads the firmware's handoff magic and answers it. The handoff object's `+0x638` stays 0. [DEV]
- **L1 link "auto".** [DEV]

The boot is otherwise Gravity's sequence: root objects, main configs, region records, then the start of both coprocessors. [GRV]

### 5.3 InitData differences from G17G

| Item | G17G (Gravity, 27.3) | G17X | Status |
|---|---|---|---|
| Root version words (4 × u16) | G17G values | `0x04C0, 0x8728, 0x4339, 0x0C8E` | Verified |
| Root objects (`0xB8`/`0xC8`), main configs (`0x600`) | — | same format as G17G; only the version words differ | Verified |
| HWDATA size | `0x3EF4` | `0x2850` | Verified |
| HWDATA `+0x0..+0x1088` | — | same layout as G17G: chip ID at `+0xFB0`, header addresses `+0x20`/`+0x28`, register-record array at `+0x640` (60 × `0x28`) | Verified |
| HWDATA perf block | — | count `+0x10E0`, frequencies `+0x10E4`, voltages `+0x1124`, SRAM `+0x1524`, percentages `+0x1A24`, at most 16 states. Filled from the ADT at runtime. | Verified |
| HWDATA `+0xFA0` | 0 | pointer to a dedicated zeroed page | Verified |
| HWDATA `+0x2730` (KSM host mode) | — | MUST be 0: the selector-15 record programs the KSM slot directly. 1 means the slot is host-programmed (the reference's mode). | Verified with 0 |
| HWDATA region records | `+0x2734` | `+0x273C` (4 records, §7) | Verified |
| HWDATA buffer addresses | — | `+0x27D8` = buffer + `0x8000`; `+0x27E0` = buffer | Verified |
| Secondary main config, object `+0x481` | about `0x7180` bytes | `0x12728` bytes; no longer fits beside the address-array objects, so it is placed in its own run | Verified |
| `+0x481` object `+0x8284` | — | pointer, value kept from the reference layout | Observed |
| `+0x481` object `+0x11A4C` | — | pointer to a dedicated 8-page buffer | Verified |
| AP busy word | — | the object at secondary root `+0xB8` has a pointer at `+0x788` to a u32. The host MUST point it at a u32 that holds 0. | Verified |

**AP busy word.** When work is pending, the secondary coprocessor sets a flag in that object and reads the u32:

- **Zero:** it proceeds.
- **Nonzero:** it backs off. With the value held at 1, work never completed.
- **NULL pointer:** the secondary faults at address 0.

**Template dependency (reduced).** Runs 66–73 built HWDATA and the `+0x481` object from templates dumped from this machine's macOS InitData (`hwdata0.bin`, `hwd_gfx1_481.bin`). These hold per-machine calibration and MUST NOT be distributed. Since run 77, both objects are built field by field from the ADT, the eFuse leakage words and the GPU ID registers. What remains is a set of chip constants: 81 HWDATA bytes, 488 `+0x481` bytes and two 8 × 11 leakage coefficient tables. `gen_chip_consts.py` derives these from the user's own dump and kext, and the kernel driver compiles them in as `agx_initdata_chip.h`. They are not yet checked against a second T6050 machine, so they are not distributed. See `gpu-extract.md`.

### 5.4 Fixed firmware-VA objects of the validated layout

These are the placements the validated implementation uses. Most follow Gravity's layout. Which of them the firmware itself assumes, rather than reads from host-provided structures, is not fully established (§20). A driver SHOULD keep these addresses until that is resolved.

| Object | Firmware VA | Size |
|---|---|---|
| HWDATA | `0xFFFFFC20C0788000` | `0x2850` |
| Event rings 0..3 | `0xFFFFFC20C07F8000`, `…C0820000`, `…C0848000`, `…C0880000` | `0x20000` each |
| `+0x481` object | `0xFFFFFC20C0A00000` | `0x12728` (5 pages) |
| AP busy word | `0xFFFFFC20C0A18000` | 4 bytes, on its own page |
| HWDATA `+0xFA0` page | `0xFFFFFC20C0A1C000` | 1 page |
| `+0x481` `+0x11A4C` buffer | `0xFFFFFC20C0A20000` | 8 pages |
| USC pool descriptors | `0xFFFFFC20015F0000` | `0x40` × hwbuf IDs (§11) |
| Compute job list head [GRV] | `0xFFFFFC2000000000` | — |
| Scheduler records [GRV] | `0xFFFFFC20C08A8100 + n × 0x100` | `0x100` each |
| Compute descriptor base [GRV] | `0xFFFFFC20C0358000` | — |
| Recreated queues [GRV] | from `0xFFFFFC20C1000000` | — |

## 6. Address spaces

### 6.1 Contexts

Firmware objects live in the firmware VA space. Compute work runs in **GPU context 1**. The context ID appears in the register program (§9.3). The reference runs compute in other context IDs, so the ID is a host choice; the register encoding MUST match the context actually used.

### 6.2 Context-1 layout

| GPU VA | Pages | Contents | Mapping |
|---|---|---|---|
| `0x7200000000` | 256 | USC private-memory page list (8-byte entries) | RW |
| `0x7200408000` | 4 | backup block list (§11.3) | RW |
| `0x7200448000 + k × 0x208000`, k = 0..10 | 128 each | 11 backing blocks of 2 MiB for USC private memory | RW |
| `0x7201B00000` (first work) / `0x7201C00000` (chain) | 32 | scratch window (§12) | RW, zeroed |
| `0x10000000000` | 4 | pipeline-support region (§16) | RO, executable |
| `0x10000018000` | 1 | zero page, read by the GPU (driver run 4 faulted there without it) | RO |
| `0x100000C8000` | 2 | CDM stream of the first work (§14) | RO, executable |
| `0x100000F8000` | 3 | resource area of the first work (§13) | RW |
| `0x2FFFFFF8000` | 1 | zero page | — |

Gravity's first-compute topology defines the full run list (`COMPUTE_CONTEXT1_RUNS`). The validated implementation adds the scratch window. Of the topology's 59 other user-range pages, only `0x10000018000` is needed (driver runs 6–12). Unmapped shader loads read zero, so the other zero pages make no difference. [DEV]

Two mapping rules apply:

- CDM stream pages MUST be mapped read-only and executable. Mapped read-write and non-executable, every work faulted at VA 0. [DEV] Shader pages are mapped the same way in the validated layout (Observed).
- Every address embedded in a shader binary MUST resolve within the mappings of the work that runs it. This includes the argument table (§13.3) and the pipeline-support region (§16).

### 6.3 Global page retirement

At the first compute work, Gravity's standalone compute path unmaps a list of global firmware pages that its G17G source no longer used (`COMPUTE_SOURCE_RETIRED_GLOBAL_PAGES`). On G17X that list includes pages of event ring 0 (entries 1024–1279) and of event ring 3.

**Event-ring pages MUST NOT be retired.** With them retired, the primary coprocessor took a data abort (translation fault, write) at work 1025, when it reached ring-0 entry 1024. [DEV] Without the event-ring pages, the list has 21 pages instead of 25.

## 7. Event rings

| Property | Value |
|---|---|
| Count | 4, described by the HWDATA region records at `+0x273C` |
| Size | `0x800` entries × `0x40` bytes = `0x20000` bytes each |
| Ring 0 descriptor | HWDATA `+0x2740` |
| Compute usage | the firmware writes one ring-0 entry per completed compute work |
| Write position | firmware-owned. The descriptor's u32 at `+0x1C` equals (works completed) mod `0x800`. |
| Wrap | the firmware wraps the ring itself. Wrapping was observed twice in 4097 works. |

For compute, the host does not have to consume or acknowledge ring entries for the firmware to continue. A driver MAY use ring-0 entries as its completion source. All ring pages MUST stay mapped for the life of the firmware (§6.3).

## 8. Queues and submission

### 8.1 Objects per work

Each compute work consists of:

| Object | Selector | Size | Purpose |
|---|---|---|---|
| optional / registration record | 15 | `0xC0` | carries the hwbuf ID at `+0x46` (§10.3) |
| work item | 3 | `0x1000` in a `0x1040` stride | register program and tail (§9) |
| event record | 14 | `0x40` | completion event |
| scheduler record | — | `0x100` | firmware job-list node [GRV] |
| shared support | — | `0x400` + payload | per-queue pool and completion state (§10) |

### 8.2 Queue capacity and recreation

A compute queue holds **127 works**. The host then creates a new queue (new *epoch*). With Gravity's recreation path, works 128, 255, 382, … are the first works of epochs 1, 2, 3, …. Thirty-two recreations in one chain were validated (§18).

The queue context word at `+0x350`, bits [49:43], holds the **KSM initial register count**. It MUST be **37**: entries 0..36 of the register program (§9.3). The values 39 and 40 exist in the reference and are untested here.

### 8.3 Kicks

- Validated mode: **one work per kick**. Each work is published on the work channel (channel 8), then the firmware is notified through the doorbell endpoint `0x21` (Gravity's work kick). [GRV, DEV]
- On the first work, the firmware may take the work while the host is still publishing the service records, before the explicit kick. The work then completes early. This is normal. The host MUST NOT treat a work that completed before its kick as an error.
- Several works in one kick faulted on the second CDM base (CDM L1 unit `0x11`). That test ran before the fix in §11, so batching is **untested** under the current protocol (§20).

### 8.4 Completion

A work is complete when all three of these hold:

- shared support `+0x74` has advanced by one;
- the work's output is visible;
- a ring-0 entry for it exists.

The strict test (§18) requires all three. The firmware links completed scheduler records into its job list and leaves them there. Unlinking them from the host made no difference on G17X (§20).

**Fence rule.** A host that waits for a work MUST NOT treat the status stamps as the point where the output is visible. Driver run 11 timed each signal against the moment the output appeared (poll interval about 9 µs, 4193 works):

| Signal | Before the output | Typical timing |
|---|---|---|
| status stamps (`+0xF7C`/`+0xF84`, descriptor `+0xF2C`) | 4191 | 5–60 µs before |
| queue retirement (channel-8 cursors, pointer block) | 4191 | 5–60 µs before |
| CDM status register (§17) back to 0 | all | 50–100 µs before |
| shared support `+0x74` | 121 | about the same time |
| firmware event message (EP `0x20`, tag `0x42`) | 4070 | about the same time, at most 178 µs before |
| ring-0 write position (§7) = ordinal mod `0x800` | 2 | 100–250 µs after |

In the two works where ring 0 came first, the output appeared 3.7 and 4.0 ms after the status stamps, together with the event message. The host SHOULD wait for the status stamps, for the ring-0 write position to reach the work's ordinal, and for one event message after the work was published. With that rule, driver run 12 had no late output in 4200 works. With the status stamps alone, runs 6–9 had late outputs in up to 814 of 4200 works, by up to 26 µs. [DEV] Why the output trails the stamps is not known. A constant flush ID (§9.3 #27) reduced but did not remove the late outputs (run 9).

## 9. Work item (selector 3)

### 9.1 Layout overview

| Offset | Size | Contents |
|---|---|---|
| `+0x00` | — | header; u16 values `0x25, 0x27, 0x27, 0x28` [GRV] |
| `+0x40` | 40 × `0x0C` | register program (§9.2) |
| `+0x760` | 4 entries | secondary register copy: low 32 bits of the four scratch-relative registers `0x0A5C1`, `0x0A5C9`, `0x10099`, `0x10091` [GRV] |
| `+0xFA0..+0x1000` | `0x60` | G17X tail (§9.4) |

All other bytes are as Gravity's `build_compute_descriptor` writes them. Where these differ from the reference, the differences are addresses and ordinals, not structure.

### 9.2 Register program encoding

The register program is 40 packed 12-byte entries:

```
+0  u32  register number
+4  u64  value         (unaligned)
```

The order is significant: some registers are written twice. Only the first 37 entries count as the initial register set (§8.2).

### 9.3 Register program contents

`R` = resource area base (§13), `C` = CDM stream base (§14), `S` = scratch window base (§12), `B` = robustness buffer [GRV], `ctx` = GPU context ID, `hw` = hardware buffer ID (§10).

| # | Register | Value | G17X rule | Status |
|---|---|---|---|---|
| 0 | `0x1A510` | `R` | unchanged | Verified |
| 1 | `0x1A420` | `C` | unchanged | Verified |
| 2 | `0x1A4D0` | `R + 0x2980` | G17G: `R + 0x1480` | Verified |
| 3 | `0x1A4D8` | `R + 0x2988` | G17G: `+0x1488` | Verified |
| 4 | `0x1A4E0` | `R + 0x2990` | G17G: `+0x1490` | Verified |
| 5 | `0x1A4E8` | `R + 0x2998` | G17G: `+0x1498` | Verified |
| 6 | `0x1A440` | `0x0000000154024201` | unchanged | Verified |
| 7 | `0x0D4A1` | `0x54B` | unchanged | Verified |
| 8 | `0x0D411` | `0x0000000200000001` | unchanged | Verified |
| 9 | `0x0A599` | `0x000000F500400020` | unchanged | Verified |
| 10 | `0x1A458` | pipeline word, `0x10C08860` | unchanged | Verified |
| 11 | `0x101D9` | `0x1C` | unchanged | Verified |
| 12–19 | `0x1A089`, `0x1A091`, `0x1A059`, `0x1A061`, `0x1A0B9`, `0x1A0C1`, `0x101D1`, `0x0D479` | 0 | unchanged | Verified |
| 20 | `0x1A0E9` | 8 | unchanged | Verified |
| 21 | `0x1A141` | 0 | unchanged | Verified |
| 22 | `0x107A1` | `0xFF0000` | unchanged | Verified |
| 23–25 | `0x1A540`, `0x014A9`, `0x0A351` | dispatch identity | Gravity's derivation is accepted. The reference's value differs because its queue placement differs; the encoding is not characterised. | Verified (Gravity form) |
| 26 | `0x0A731` | 0 | The reference writes 1. 0 is validated with a KSM count of 37. | Verified with 0 |
| 27 | `0x10201` | `(ctx << 8) \| low6` | `low6` = 6-bit flush ID. Validated with a constant `low6`. The reference reuses one flush ID per submit. | Verified |
| 28 | `0x10428` | same as #27 | | Verified |
| 29 | `0x14028` | `hw` | MUST equal the hwbuf ID used in §10 | Verified |
| 30 | `0x14070` | `B \| 1` | unchanged | Verified |
| 31 | `0x10229` | `S + 0x78800` | G17G: `+0x1E800` | Verified |
| 32 | `0x140A8` | `S + 0x7A800` | G17G: `+0x1F000` | Verified |
| 33 | `0x10099` | `S + 0x3C405` | G17G: `+0x0F405` | Verified |
| 34 | `0x10091` | `S + 0x78400` | G17G: `+0x1E400` | Verified |
| 35 | `0x0A5C1` | `S + 0x5` | unchanged | Verified |
| 36 | `0x0A5C9` | `S + 0x3C000` | G17G: `+0x0F000` | Verified |
| 37 | `0x0A731` | 0 | outside the initial set | Verified |
| 38 | `0x1A440` | `0x0000000154024209` | outside the initial set | Verified |
| 39 | `0x0A599` | `0x0000006000400020` | outside the initial set | Verified |

**The flush ID must stay constant.** Gravity increments `low6` per work. Holding it constant (`0x100` with ctx 1) did not fix the third-work fault. The fix was §11. So the flush ID is not the cause, and keeping it constant is the validated form.

### 9.4 Work-item tail (`+0xFA0..+0x1000`)

The tail is a packed, unaligned structure. On G17X it starts 6 bytes earlier than on G17G and carries different constants. The same layout was observed with the macOS 26.6 and 27.3 drivers. The host MUST zero `+0xFA0..+0x1000` and then write:

| G17X offset | Size | Value | G17G (Gravity) |
|---|---|---|---|
| `+0xFAC` | u64 | shared-support pointer (§10) | `+0xFB2` |
| `+0xFB4` | u32 | `0x03000001` | `+0xFBA` = `0xB1000001` |
| `+0xFB8` | u8 | `0x03` | — |
| `+0xFBF` | u8 | `0xD9` | — |
| `+0xFC0` | u8 | `0x01` | — |
| `+0xFC5` | u64 | USC slot pointer (zero page in the first work) | `+0xFCB` |
| `+0xFCD` | u8 | `0x02` | `+0xFD3` |
| `+0xFD4` | u16 | `0x20` | `+0xFDA` = `4` |

G17G also has `0x80` at `+0xFC4` and `0x66` at `+0xFC5`. On G17X these do not reappear at the shifted positions; they are replaced by the two bytes at `+0xFBF`/`+0xFC0`. The meaning of the constants is not decoded. The values are those of the 27.3 reference and are **Verified** as a set.

## 10. Shared support object and hardware buffer ID

### 10.1 Purpose

Each queue has a *shared support* object. The work-item tail points at it (§9.4). It describes the USC private-memory page pool for that queue and holds the firmware's completion counter. The *class-2 support* object of the same work group has the same layout and MUST be written the same way.

### 10.2 G17X layout

The G17X layout differs completely from G17G's. Offsets are from the object start. Fields not listed MUST be zero up to `+0x400`.

| Offset | Size | Field | Value (validated) | Writer |
|---|---|---|---|---|
| `+0x00` | u32 | constant | `0x18`, never rewritten per work | host |
| `+0x08` | u32 | hardware buffer ID | `hw` (§10.3) | host |
| `+0x0C` | u32 | — | 2 | host |
| `+0x10` | u32 | — | 2 | host |
| `+0x14` | u64 | page-list VA | `0x7200000000` | host |
| `+0x1C` | u32 | page-list capacity, in entries | `0x80000` | host |
| `+0x20` | u32 | head | 0 | firmware |
| `+0x24` | u32 | tail | `0x1600` | host / firmware |
| `+0x28` | u32 | empty flag | 0 | firmware |
| `+0x2C` | u32 | populated 4 KiB entries | `0x1600` | host |
| `+0x30` | u64 | backup block list VA | `0x7200408000` | host |
| `+0x38` | u32 | block count | `0x0B` | host |
| `+0x3C` | u32 | block count | `0x0B` | host |
| `+0x40` | u32 | 4 KiB pages per backing block | `0x200` | host |
| `+0x50` | u64 | backup block list VA (again) | `0x7200408000` | host |
| `+0x68` | u32 | block count | `0x0B` | host |
| `+0x6C` | u64 | firmware-state pointer | Gravity's firmware-state object | host |
| `+0x74` | u32 | completed works | increments by 1 per work | **firmware** |
| `+0x7C` | u32 | — | 1 | host |
| `+0x80` | u32 | — | 2 | host |

The pool parameters MUST describe the memory actually mapped:

- `+0x1C`, `+0x24`, `+0x2C` and `+0x40` together give the populated size.
- Validated: 11 blocks × 2 MiB = `0x1600` 4 KiB entries in a ring of `0x80000` entries.

The host MUST NOT write `+0x00` or `+0x64` per work. Gravity writes the work ordinal there on G17G. The reference keeps `+0x00` constant.

### 10.3 Hardware buffer ID coupling

The hardware buffer ID names the USC private-memory pool a work uses. One value `hw` (0..255) MUST appear in all four places:

1. register `0x14028` (§9.3);
2. shared support `+0x08`;
3. class-2 support `+0x08`;
4. the selector-15 record `+0x46` (u32).

It also selects the USC pool descriptor slot (§11). Mismatched IDs were part of the early failures. The validated value is `hw = 0`. In the reference, each submit uses two IDs, one for USC private memory and one for the KSM flush, and frees both after completion. This implementation uses one constant ID.

## 11. USC private-memory pool descriptor

### 11.1 Why it matters

Without this descriptor, the first two works on a queue complete and the **third faults**. The CDM L1 unit reads VA 0, then the service times out. The USC private-memory allocator ran out after two works, because nothing described the backing pool to it in G17X form. With this descriptor written, the third and later works complete. Correct *results* in those works also needed §13, §15 and §16. Every later validation depends on it. [DEV]

### 11.2 Location and encoding

The descriptor is 64 bytes. It sits at firmware VA `0xFFFFFC20015F0000 + hw × 0x40`. The host writes it once, after building shared support and before the first work, and publishes it to the firmware. When `hw ≠ 0`, slot 0 is cleared.

It is built from the shared-support fields of §10.2. `SS[o]` denotes the field at offset `o`:

```
q0 = (SS64[+0x14] >> 7) | (SS32[+0x28] << 61)
q1 =  SS64[+0x20]
q2 = (SS32[+0x1C] << 32) | SS32[+0x2C]
q3 =  0
q4 = (SS32[+0x40] << 44) | (SS64[+0x30] >> 6)
q5 =  SS32[+0x3C] | (SS32[+0x44] << 31)
q6 =  SS32[+0x48]
q7 =  SS32[+0x38] | (SS32[+0x4C] << 32)
descriptor = q0..q7 as eight little-endian u64
```

The field mapping was derived from the reference and is **Verified**. The meanings of `+0x44`, `+0x48` and `+0x4C` are unknown; they are zero in the validated layout.

### 11.3 Backup block list

At `0x7200408000` there is a dense list of u64 VAs, one per backing block, with a stride of 8. There are `0x0B` entries. Each entry is the block's base VA with the low 12 bits clear. Gravity's G17G form is a tagged table with a stride of `0x40`; G17X MUST use the dense form.

## 12. Scratch window

| Property | Value |
|---|---|
| Size | 32 pages (`0x80000` bytes); G17G uses 8 |
| Placement | any free context-1 range. Validated: `0x7201B00000` (single work), `0x7201C00000` (chain) |
| Contents | zero-filled before first use; it MUST NOT share pages with other objects |
| Registers | six registers point into it (§9.3 #31–#36) |

| Register | G17G offset | G17X offset |
|---|---|---|
| `0x10229` | `0x1E800` | `0x78800` |
| `0x140A8` | `0x1F000` | `0x7A800` |
| `0x10099` | `0x0F405` | `0x3C405` |
| `0x10091` | `0x1E400` | `0x78400` |
| `0x0A5C1` | `0x00005` | `0x00005` |
| `0x0A5C9` | `0x0F000` | `0x3C000` |

*Hypothesis:* the scratch holds per-cluster arrays, so the offsets scale with the cluster count. G17X's offsets are about 4× G17G's. Gravity's 8-page window also holds the queue context's low page, which stays where it is.

## 13. Resource area and argument table

### 13.1 Resource area

Register `0x1A510` points at a 3-page resource area. The GPU keeps state at the start of the area, in front of the argument table. Registers `0x1A4D0..0x1A4E8` point at `+0x2980..+0x2998`.

**The table MUST start at `+0x29A0`, not at G17G's `+0x14A0`.** With the G17G position, a job that reached a second cluster corrupted the table and caused a UAT fault. *Hypothesis:* the per-cluster state in front of the table grows with the cluster count, as the scratch does (§12).

### 13.2 Argument table

One record per dispatch, with a stride of `0x20`. Record `i` starts at `+0x29A0 + i × 0x20`. For the validated `add` kernel, a record holds three u64 buffer VAs in kernel argument order (a, b, out), followed by 8 bytes of padding. A different kernel signature has a different record, which the compiler and driver define. Up to 64 records per work were validated.

### 13.3 The table address is absolute

A shader compiled for G17X embeds the **absolute GPU VA** of its argument table as an immediate (§15.2). It does not derive the address from `0x1A510`. Consequences:

- The table MUST live at the address the shader was built for.
- If a shader is reused for several dispatches with different tables, each copy MUST carry its own table address.
- A test fault illustrates this: a correct G17X shader read a resource page still in G17G layout, found zeros at `+0x29A0`, and dereferenced a null pointer (fault at VA `0x40`). [DEV]

## 14. CDM command stream

### 14.1 Record format

The CDM stream is a sequence of `0x2C`-byte direct-dispatch records, ended by the u32 `0x40000000`. Register `0x1A420` points at the first record. [GRV]

| Offset | Size | Field | Validated value |
|---|---|---|---|
| `+0x00` | u32 | config | 0 |
| `+0x04` | u32 | constant | `0x01000000` |
| `+0x08` | u64 | shader pointer | §14.2 |
| `+0x10` | 3 × u32 | grid size (x, y, z), each nonzero | kernel-dependent |
| `+0x1C` | 3 × u32 | threadgroup size (x, y, z), each nonzero | kernel-dependent |
| `+0x28` | u32 | tail | `0x60000160` |

The stream of one dispatch is therefore `0x30` bytes, terminator included. Streams of up to 64 dispatches were validated.

### 14.2 Shader pointer

The shader VA MUST be 64-byte aligned.

```
low     = (shader_va >> 6) & 0xFFFFFFFF
control = 0x40000000 | (shader_va >> 40)
pointer = low | (control << 32)
```

The threadgroup size in the CDM record does not change the shader binary (§15).

## 15. Shader binary interface

This section lists what the driver and the compiler must agree on. It does not describe the G17 instruction set. That set is **not decoded**. The applegpu disassembler (written for G13) does not decode the G17 binaries examined.

### 15.1 Binary layout used by the validated path

The validated implementation places one copy of the compiled `add` program per dispatch. The copies are `0xC0` apart, in an executable page. Each copy is a variable-length instruction stream: field offsets move with the kernel's buffer count and register pressure. The offsets below hold for the 3-buffer `add` kernel only. A driver MUST NOT patch binaries at fixed offsets. The compiler emits the right fields (§15.5).

### 15.2 Argument-table immediate

The argument-table VA (§13.3) is encoded in four places in the program header. Let `imm` be the table VA:

| Bits of `imm` | Location | Encoding |
|---|---|---|
| [6:0] | byte `+1` | bits [6:0]; bit 7 MUST be 1 |
| [10:7] | byte `+4` | bits [4:1] |
| [12:11] | byte `+5` | bits [3:2] |
| [28:13] | u16 `+6` | bits [15:0] |

The four-bit field in byte `+4` carries into byte `+5`. A builder that ignores this carry corrupts every copy from dispatch 27 on (with the validated table placement), which shows up as faults at VA `0x40`. [DEV]

### 15.3 Helper call

Compiled G17X programs call a helper program in the pipeline-support region (§16). The call instruction carries the helper's offset inside the region:

- byte 1 holds offset bits [15:8];
- the low byte is implicitly `0xC0`.

| Generation | Byte value | Helper offset |
|---|---|---|
| G17G | `0x03` | `+0x3C0` |
| G17X | `0x0C` | `+0xCC0` |

The G17X compiler emits `0x0C` for every kernel examined. If `+0xCC0` holds nothing, the GPU runs zeros to the end of the region and faults at `0x10000010000`.

### 15.4 Other fields seen to vary

| Field | Behaviour |
|---|---|
| Register-pressure byte (byte 2 of the helper-call word) | `0x40`, `0x48`, `0x58` with rising register use |
| Threadgroup-memory word | encodes the threadgroup memory size |
| A word that holds `0x10` on G17X (`0x04` on G17G) | constant across all kernels examined. Run 74 shows that it, or code it reaches, loads data from the pipeline-support region (§16.4). Meaning unknown. |

### 15.5 Requirements on a shader compiler

A G17X compute compiler, for example in Mesa, MUST:

1. emit the argument-table address (or an equivalent the driver relocates) as in §15.2;
2. emit helper calls only to helpers that the driver's own pipeline-support region provides, at offsets both sides agree on;
3. keep code 64-byte aligned (§14.2).

Until the ISA is decoded, the validated path uses programs compiled by the macOS compiler on the developer's own machine, as a local test reference only. Such binaries MUST NOT be distributed or embedded in a driver (§19).

## 16. Pipeline-support region

### 16.1 Definition

| Property | Value |
|---|---|
| GPU VA | `0x10000000000` (context 1) |
| Size | 4 pages, 64 KiB |
| Mapping | read-only, executable |
| Referenced by | shader code only, through fixed offsets (§15.3, §15.4). No register or CDM field points at it. |

### 16.2 Contents in the reference

The macOS driver fills this region with helper programs that its compiler's output depends on. Observed structure:

- a header;
- eight `0x100`-byte blocks at `+0x400..+0xBFF`, each with short programs and two copies of a 16-byte record;
- an epilogue at `+0xC80`;
- the 48-byte helper at `+0xCC0`;
- more programs up to about `+0xEAA0`;
- padding between programs.

Gravity's published G17G page is a minimal subset of the same scheme: one record at `+0x2A0` and the helper at `+0x3C0`.

The region contents are the same across kernels and boots, but differ between macOS 26.6 and 27.3. They are not stored verbatim in the driver bundle; the region is probably generated at load time.

### 16.3 What this specification does and does not specify

This specification fixes the **address, size and mapping** of the region. It also fixes the **binding rule**: a program's helper offsets must point at valid code in it. It does **not** specify the region's contents. Those contents are Apple compiler/driver output and MUST NOT be distributed (§19).

### 16.4 Findings so far

| Run | Shader | Region | Result |
|---|---|---|---|
| 65 | G17X (reference compiler) | helper only at `+0xCC0` | fault, read at VA 0 |
| 66–73 | G17X (reference compiler) | full reference region (local file) | **all OK** (§18) |
| 74 | G17X, helper call replaced by padding | all zero | fault, read at VA 0; no fault inside the region |

**Conclusion (Hypothesis, strong):** besides the helper call, the compiled program loads at least one value from the region as *data*. With an empty region, that value is 0 and a load from VA 0 follows. The padding replacement itself was accepted.

### 16.5 Path to an Apple-free region

1. **Bisection.** Use the padded shader with the full reference region, then zero halves and blocks of the region, to find which bytes the program reads. Parked for now.
2. **Decode** what the `0x10` operand (§15.4) addresses.
3. **Own region.** The driver supplies its own region with only what its own compiler's output uses. Possibly none, if the compiler emits no helper calls or data loads.

## 17. Faults and diagnostics

These probes are for bring-up and debugging. Offsets are relative to the GPU MMIO base (§4). Some probes write a selector register first; a production driver SHOULD NOT use them on a live GPU.

### 17.1 UAT fault banks

There are 16 banks. To read one:

1. write the bank number to `+0xD800`;
2. read `+0xD8C0` (fault info) and `+0xD8C8` (fault address, in units of 64 bytes: shift left by 6 for the VA);
3. write 0 to `+0xD800` when done.

The info word identifies the unit, for example `0x11` = CDM L1 and `0x01` = shader path. It also identifies the context and the direction.

### 17.2 CDM and USC status

- `+0xC020`: CDM status. `0x1000D` was seen with every stalled dispatch.
- Per-core USC service and debug words, selected through `+0xA010` / `+0xA000` and read at `+0xA0A8` / `+0xA0B0`, show which cores were working.

### 17.3 Firmware crashes

A firmware fault arrives as a crash message on endpoint `0x1`. The message carries the exception syndrome and the faulting address. A translation fault on a firmware VA usually means the host unmapped a page that the firmware still owns (§6.3).

### 17.4 Timeouts

A dispatch that faults usually shows up on the host as a service or completion timeout. Every timeout SHOULD be followed by a UAT bank scan and a CDM status read before the GPU is reset.

Appendix B maps known signatures to causes.

## 18. Validation

### 18.1 Strict chain test

The reference test is a long chain of `add` works in one context. Each dispatch adds two 64-element float32 vectors. Phase 1 is the first work and runs 64 dispatches (4096 results). Then R rounds of 16 single-dispatch works each are submitted, one work per kick.

**After every work**, the host checks:

1. the output equals the exact float32 sum for every element;
2. outputs of works not yet run are still zero;
3. outputs of works already run are unchanged;
4. the completion counter advanced by exactly one;
5. no new fault in any of the 16 UAT banks, compared with the baseline taken before the chain.

**After every round**, it checks that phase 1's 4096 results are intact.

**Before every round**, it writes fresh inputs that are unique for each round and exact in float32, and zeroes all outputs.

The checker itself was tested offline with seven injected faults, all caught:

- stale output;
- early output;
- one wrong word;
- a lost completion;
- a UAT fault;
- a stray write;
- a late rewrite.

### 18.2 Results

| Run | Works | Queue epochs | Result |
|---|---|---|---|
| 66 | 1 | 0 | OK |
| 68 | 5 | 0 | OK |
| 69 | 17 | 0 | OK |
| 70 | 257 | 0..2 | OK |
| 71 | 1025 | 0..8 | **firmware crash at work 1025**: retired event-ring page, fixed by §6.3 |
| 72 | 4097 | 0..32 | OK |
| 73a, 73 | 4097 each | 0..32 | OK |
| driver run 5 | 4200 | 0..33 | OK: kernel driver `agx_g17x`, one work per submit, first work on an empty transport |
| driver runs 6–9 | 4200 | 0..33 | results correct, but up to 814 outputs late by up to 26 µs (status-only fence); one driver page is enough |
| driver run 12 | 4200 | 0..33 | OK, no late output: fence of §8.4, one driver page |

Runs 72, 73a and 73 passed on three separate boots. Driver run 5 used the kernel driver (`work/agx-driver/`) instead of the m1n1 proxy: about 1 ms per work including the CPU check, and the transport setup took 5 ms. It also showed that the first work can go straight to an empty transport, without Gravity's first-work graph. It needed Gravity's zero user-range pages to be mapped: without them, work 0 faulted at `0x10000018000`. Run 12 maps only that page (§6.2) and uses the fence of §8.4. Time per work in runs 70 and 72: minimum 2.4–2.5 ms, average 3.0–3.1 ms, maximum 6.9–7.6 ms. No work took more than 50 ms. There were no UAT faults. Event ring 0 wrapped twice per chain.

**Scope of this result.** These runs used reference-compiler shaders and the reference pipeline-support region, both local only. This proves the *protocol* in §5–§14. It does not yet prove an Apple-free stack (§16.5, §20).

## 19. Provenance and licensing

- **Gravity code.** The baseline implementation and every [GRV] fact come from Gravity Linux's G17G drm-shim (GPL-2.0-only). Code derived from it stays GPL-2.0-only and keeps its attribution. This document is distributed under the same terms.
- **Asahi Linux.** The overall model comes from the Asahi Linux project's work on Apple GPUs and m1n1: firmware-mediated submission, the UAT, CDM, event rings and the proxy-based bring-up. Our thanks to its contributors.
- **Reference observations.** [REF] facts were obtained on the author's own machine by observing the stock macOS driver, for interoperability. This document contains only:
  - offsets, sizes, counts, register numbers and field relationships;
  - constant values the hardware or firmware interface requires.

  It does **not** contain Apple source or object code, firmware, disassembly, compiler output, the contents of the pipeline-support region or InitData images.
- **Never distributed** with a driver built from this specification:
  - Apple firmware;
  - InitData templates dumped from macOS;
  - macOS-compiled shaders;
  - the macOS pipeline-support region;
  - any per-machine identifier, calibration value or performance table.

  Each of these MUST be obtained at install time from the user's machine, or replaced by original work.

## 20. Open questions

Ordered by how much they block a redistributable kernel driver.

| # | Question | Blocks | Next step |
|---|---|---|---|
| 1 | Are the remaining InitData chip constants (§5.3) the same on every T6050? | distribution | compare dumps from a second machine; then ship them as constants |
| 2 | What the compiled program reads from the pipeline-support region (operand `0x10`) | Apple-free shaders | bisection (§16.5) |
| 3 | G17 instruction set | Mesa compiler | decode from controlled compiler outputs (local only) |
| 4 | Several works per kick | throughput | retest now that §11 is in place |
| 5 | Which firmware-VA placements (§5.4) are firmware-assumed and which are host-chosen | driver memory layout | move objects one at a time |
| 6 | Dispatch identity encoding (registers `0x1A540`, `0x014A9`, `0x0A351`) | multiple queues or contexts | vary the queue and context |
| 7 | KSM register count 39 or 40, and first `0x0A731` = 1 | parity with the reference | A/B runs |
| 8 | Per-work hardware buffer IDs and pool return (as the reference does) | several concurrent contexts | implement the release path, then test concurrent queues |
| 9 | Meaning of the tail constants (§9.4) and shared-support fields `+0x0C`, `+0x10`, `+0x7C`, `+0x80` | documentation | — |
| 10 | Job-list maintenance by the host (completed records stay linked) | long-lived driver | confirm the firmware never needs host unlinking |

---

## Appendix A. Glossary

| Term | Meaning |
|---|---|
| ASC | Apple coprocessor that runs the GPU firmware |
| CDM | compute data master: hardware unit that reads the CDM stream and launches dispatches |
| Dispatch | one grid launch of one compute program |
| Epoch | one lifetime of a compute queue, up to 127 works |
| hwbuf ID | hardware buffer ID that selects a USC private-memory pool (§10.3) |
| InitData | firmware initialization objects the host provides at boot |
| Kick | host notification that new work is published |
| KSM | the firmware's kick/scheduling unit (Gravity's term) |
| UAT | Apple GPU MMU |
| USC | unified shader core |
| Work | one selector-3 work item: one register program and one CDM stream |

## Appendix B. Failure signatures

| Signature | Likely cause | Section |
|---|---|---|
| Third work on a queue: CDM L1 (`0x11`) reads VA 0, service timeout | USC pool descriptor missing or wrong | §11 |
| Shader fault at `0x10000010000`, CDM status `0x1000D` | helper offset points at empty region space | §15.3 |
| Shader reads VA 0 with an otherwise correct setup | pipeline-support region data missing | §16.4 |
| Read at VA `0x40` on dispatch k ≥ 27, or with a G17X shader | argument-table immediate carry, or table not at `+0x29A0` | §13, §15.2 |
| UAT fault when a job reaches a second cluster | argument table at the G17G offset, overwritten by GPU state | §13.1 |
| Firmware data abort, write translation fault, at an event-ring address | event-ring page retired | §6.3 |
| Secondary coprocessor faults at address 0 | AP busy word pointer is NULL | §5.3 |
| Work never completes; the secondary loops | AP busy word is nonzero | §5.3 |

## Appendix C. Revision history

| Revision | Date | Changes |
|---|---|---|
| 0.1 | 2026-12-07 | First draft: protocol as validated by runs 66–73 |
| 0.2 | 2026-12-07 | Kernel-driver run 5; InitData template dependency reduced to chip constants; published |
| 0.3 | 2026-12-08 | One fixed user-range page (§6.2); completion fence rule (§8.4); driver runs 6–12 |
