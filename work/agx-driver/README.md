# agx_g17x: experimental DRM driver for the M5 Max GPU (G17X)

This is an out-of-tree Linux DRM driver for the GPU of the Apple M5 Max (T6050, G17X, 4 clusters x 8 cores)
in the MacBook Pro J714c. It exposes the upstream `asahi` DRM UAPI on a render node.

Status: a research driver. Compute works end to end; render does not exist yet. Do not use it for anything
that matters.

The firmware transport and the compute work objects are derived from Gravity Linux's G17G drm-shim
(https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only), with the changes that G17X needs. The base
design follows the Asahi Linux GPU work. Thanks to both projects.

## What works (2026-12-08)

| Area | State | Device test |
| --- | --- | --- |
| Probe, ADT parsing, power-up, firmware boot on both GPU coprocessors, InitData, UAT | works | `agx_info_test`: GPU ID, 4 clusters, 32 cores |
| GEM (shmem) objects, mmap | works | `agx_vm_test` (run 3): 43 checks, 200 create/bind/destroy cycles, no memory leak |
| VMs (one GPU context per VM), `VM_BIND` / unbind, partial unbind, replace | works | `agx_vm_test` |
| Compute queue (`QUEUE_CREATE`) and `SUBMIT` of compute commands | works | `agx_compute_test` (run 12): 4200 of 4200 works correct, none late |
| Render, `GEM_BIND_OBJECT`, timestamps, more than one queue | not done | |

Run 12 in numbers:
- 4200 works in a row, each one a 64-float add with new inputs;
- every output word is bit-exact and the rest of the output page stays zero;
- no work's output appeared after `SUBMIT` returned (the test checks this, see "Completion" below);
- 33 firmware queue recreations;
- about 0.94 ms per work, including the CPU-side check;
- firmware transport setup at queue creation: 5 ms.

### Completion

`SUBMIT` returns when the work's output is visible to the CPU. The firmware's status stamps are not
enough for that: in runs 6 to 11 they, the queue retirement, the CDM status register and the shared-support
counter all changed 5 to 100 µs before the output appeared (once 3.7 ms before). Runs 6 to 9 showed the
result as up to 26 µs late, in up to 814 of 4200 works. The driver therefore also waits for event ring 0's
write position to reach the work (it comes 100 to 250 µs after the output) and for the firmware's event
message (endpoint `0x20`, tag `0x42`). In the timing run, no work had both of these before its output.

### Driver-owned pages

At queue creation the driver maps one zero page at `0x10000018000`, read-only. Without it, the first work
faults there (run 4). Gravity's layout has 59 such user-range pages; run 9 showed the other 58 are not
needed. Unmapped shader loads read zero anyway. User binds over a driver page, and unbinds of one, fail
with `-EINVAL`.

## Current limits

- **Synchronous submit.** `SUBMIT` returns when the work is done. Out-syncs are then signalled with an
  already-signalled fence.
- **One compute queue per firmware boot.** It must use the first VM (GPU context 1).
- **Fixed private range.** The VM's kernel range must cover `[0x7200000000, 0x7300000000)`, where the
  driver keeps its per-work objects.
- **Fixed addresses.** The driver owns the page at `0x10000018000`, and the pipeline-support region at
  `0x10000000000` is fixed too. Userspace must keep its allocations away from both.
- **Machine data for the kernels.** The add kernel needs the pipeline-support region that the macOS
  driver builds. See "Machine data" below.

## Files

| File | Contents |
| --- | --- |
| `agx_drm.c` | platform/DRM glue, ioctl table |
| `agx_adt.c` | ADT parsing |
| `agx_asc.c` | firmware coprocessor mailboxes |
| `agx_uat.c` | GPU page tables (UAT) |
| `agx_initdata.c`, `agx_seed.c`, `agx_fmath.c` | InitData build |
| `agx_vm.c` | GEM objects, VMs, `VM_BIND` |
| `agx_compute.c` | compute transport setup, queue, submit |
| `agx_cwave.c` | builds the firmware objects of one compute work (pure C; also built into the host test) |
| `agx_compute_tab.h` | generated tables for the transport setup; Gravity-derived, no Apple or per-machine data |
| `agx_g17x_drm.h` | UAPI extension: an optional resource-area copy after `drm_asahi_cmd_compute` |
| `agx_info_test.c`, `agx_vm_test.c`, `agx_compute_test.c` | device tests (MIT) |
| `test_host_initdata.c`, `test_host_compute.c` | host tests |
| `gen_chip_h.py`, `gen_compute_h.py` | header generators |

`test_host_compute.c` checks the C work builder against Gravity's Python builder. It covers 4200
serialized works (byte-exact) and 10 full comparisons. Its golden header `agx_compute_golden.h` is
generated and is not in git.

## Machine data (not in this repository)

Two inputs come from the machine's own macOS install. They are not distributed here:

1. **`agx_initdata_chip.h`** holds the chip tables for InitData. They come from an InitData dump taken
   under macOS and from coefficient tables of the macOS GPU driver. `gen_chip_h.py` writes the header
   from the chip constants (`work/agx-local/gen_chip_consts.py`).
2. **`g17x-support.bin`** is the 4-page pipeline-support region that the macOS driver sets up for compute
   pipelines. The add kernel calls a helper in it. Two attempts without it failed: with no helper call,
   work 0 faulted at VA 0; with Gravity's helper relocated, the firmware crashed. The test loads this region
   at runtime from an input image (`agx-compute-in.bin`), built by `work/agx-local/gen_compute_inputs.py`.

[`docs/t6050/gpu-extract.md`](../../docs/t6050/gpu-extract.md) shows how to make both from your own macOS. On the author's machine that chain reproduces the validated inputs byte for byte. Replacing the support region with our own is planned.

## Module parameters

| Parameter | Default | Meaning |
| --- | --- | --- |
| `fence` | 1 | 1: wait for status, ring 0 and the event message. 0: status only (outputs can be late) |
| `fixed_mask` | `0x1` | groups of Gravity's user-range zero pages to map (bit 0: `0x10000018000`; bits 1 to 5: the other 58 pages) |
| `flush_id` | -1 | flush ID in registers `0x10201`/`0x10428`: -1 is Gravity's per-work index, 0 to 63 a constant |
| `probe_out` | 0 | debug: user VA of an output the test pre-fills with `0xFF`; times every completion signal against it |
| `fault_check` | off | debug: read the UAT fault banks after every work |

Perf-state, voltage and calibration values are read at runtime from the device tree. They are never
hard-coded.

## Build

Kernel: Linux 7.1 tree with 16K pages and `CONFIG_DRM_GEM_SHMEM_HELPER=y`. Leave `CONFIG_DRM_ASAHI` unset.

```sh
make -C <kernel tree> M=$PWD modules
gcc -O2 -Wall -Wextra -Werror -I <kernel tree>/usr/include -o agx_compute_test agx_compute_test.c
cc -O2 -Wall -Wextra -Werror -I. -o test_host_compute test_host_compute.c agx_cwave.c   # needs the golden header
```

## License

The driver is GPL-2.0-only, and the Gravity-derived parts say so in their headers. The UAPI extension
header and the device tests are MIT.

This work is AI-assisted (Claude) and is not an Asahi Linux contribution.
