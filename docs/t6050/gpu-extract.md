# GPU: extract the machine data from your own macOS

The GPU driver (`work/agx-driver/`) and its compute test need two inputs that come from Apple software. This
repository does not contain them. You make them on your own MacBook Pro M5 Max, from your own macOS install.
This follows the Asahi approach to firmware: the user extracts it from their own machine, and it is never
redistributed.

| Output | Used by | From | Needs |
| --- | --- | --- | --- |
| `g17x-support.bin` (64 KiB) | `agx_compute_test` (in `agx-compute-in.bin`) | GPU memory of a small Metal program | nothing special |
| `agx_initdata_chip.h` | building `agx_g17x.ko` | macOS InitData dump, the AGXG17X kext, the ADT | dtrace (SIP change), Linux once for the ADT |

Keep everything you produce here local, and do not publish it. It is Apple driver output or holds values of
your own machine.

## Requirements

- **Machine.** MacBook Pro M5 Max (T6050, J714c). Other M5 chips have other GPUs.
- **macOS version.** Validated with macOS 27.3 (26C5035r and 26C5056a). The pipeline-support region
  differs between 26.6 and 27.3. Take the captures under the same macOS version whose GPU firmware your
  Linux boot uses.
- **Gravity Linux m1n1, commit `72ab8fd`.** Clone https://github.com/ADevWithAnIdea/m1n1 and set
  `export GRAVITY_PROXYCLIENT=<checkout>/proxyclient`.
- **Python 3.10 or newer, with `construct`** (`pip install construct`). Gravity's code uses
  Python 3.10 syntax. On Python 3.9, use `work/tools/py39_pylib.py`.
- **Xcode command line tools** (`clang`).

## 1. Pipeline-support region: `g17x-support.bin`

The macOS GPU driver maps a 4-page region at GPU VA `0x10000000000` for compute pipelines. Compiled G17X
kernels call a helper in it (see `gpu-compute-spec.md` §15.3 and §16). `add64` is a 64-float add written
with Metal. With `--scan` it saves the GPU memory regions mapped into its own process. No SIP change is
needed.

```sh
cd work/agx-macos
clang -fobjc-arc -framework Metal -framework Foundation add64.m -o add64
./add64 1 0 --scan /tmp/add64-scan
cd ../..
python3 work/tools/extract_g17x_support.py --gravity "$GRAVITY_PROXYCLIENT" /tmp/add64-scan g17x-support.bin
```

The extractor picks the one 64 KiB region that holds Gravity's helper at `+0xCC0` and Gravity's record at
the 16 G17X block positions. If it finds none, run `add64` again.

Build the compute test's input image. It holds Gravity's add kernel with the G17X changes, its CDM stream,
resource and buffers, and your support region (10 pages). The driver maps the one zero page the GPU also
needs itself:

```sh
python3 work/agx-local/gen_compute_inputs.py g17x-support.bin agx-compute-in.bin
```

On Linux, run `agx_compute_test agx-compute-in.bin 4200`.

## 2. InitData chip constants: `agx_initdata_chip.h`

The driver builds InitData from the ADT, the eFuse leakage words and the GPU ID registers. A set of chip
constants remains (`gpu-compute-spec.md` §5.3):

- 81 HWDATA bytes;
- 488 bytes of the `+0x481` object;
- two 8 x 11 leakage coefficient tables from the kext.

`gen_chip_consts.py` derives them as the residual between a dump of macOS's own InitData and what the rules
produce. It fails if a residual word equals an ADT value, so no per-machine value lands in the constants by
accident.

### 2a. Dump macOS's InitData (dtrace)

dtrace needs SIP relaxed. In recoveryOS, run `csrutil enable --without dtrace` (or `csrutil disable`), then
boot macOS. Then:

```sh
sudo dtrace -s work/tools/agx-initdata-dump.d -o agx-initdata.txt
# in a second terminal, while dtrace runs: give the GPU some work
work/agx-macos/add64 3
python3 work/tools/agx_dump_parse.py agx-initdata.txt agx-initdata
mkdir -p dump
cp agx-initdata/fw1_2c8.bin dump/hwdata0.bin
cp agx-initdata/fw1_2e8.bin dump/hwd_gfx1_481.bin
```

Turn SIP back on afterwards with `csrutil enable`.

### 2b. Extract the AGXG17X kext from the kernelcache

The kernelcache is at
`/System/Volumes/Preboot/<UUID>/boot/<hash>/System/Library/Caches/com.apple.kernelcaches/kernelcache`.

```sh
pyimg4 im4p extract -i kernelcache -o kc.macho        # or: ipsw kernel dec
ipsw kernel extract kc.macho com.apple.driver.AGXG17X
```

Pass the extracted kext file to `gen_chip_consts.py` below. Its name depends on the `ipsw` version.

### 2c. Raw ADT

The ADT comes from Linux booted by our m1n1. m1n1 passes the ADT location in `/chosen`, and the kernel
patch exposes it read-only:

```sh
mount -t debugfs none /sys/kernel/debug 2>/dev/null
cat /sys/kernel/debug/j714c_smp/adt > adt-raw.bin
```

### 2d. Generate

```sh
python3 work/agx-local/gen_chip_consts.py dump adt-raw.bin work/agx-local/g17x_initdata_chip.py com.apple.AGXG17X
python3 work/agx-driver/gen_chip_h.py      # writes work/agx-driver/agx_initdata_chip.h
```

Then build the driver (`work/agx-driver/README.md`). Both generated files are git-ignored.

## Checks

On the author's machine, this chain reproduces the validated inputs byte for byte:

- `extract_g17x_support.py` on the 27.3 capture gives the support region used by the driver's compute run 5;
- `gen_chip_consts.py` gives the chip module the driver was built from.

The chain has not been tried on a second T6050 yet. A comparison with your values would answer open
question 1 of the spec: are the chip constants the same on every T6050? You can help without sharing any
data. Report whether your generated `g17x_initdata_chip.py` has the same SHA-256 as someone else's.

## Why the data is not in this repository

- `g17x-support.bin` is code that the macOS GPU driver generates: helper programs for its compiler's output.
- The InitData dump holds per-machine calibration.
- The kext is Apple's binary.

Offsets, layouts, formulas and constants needed for interoperability are documented in
`gpu-compute-spec.md`, `gpu.md` and `gpu-t6050-profile.md`. Replacing the support region with our own
(spec §16.5) would remove the first input altogether.
