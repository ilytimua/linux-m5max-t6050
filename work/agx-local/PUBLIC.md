# work/agx-local: published subset

This directory is the author's local GPU workspace. It holds the m1n1-proxy runtime, macOS captures and
generated chip constants. Only these files are published:

| File | Purpose |
| --- | --- |
| `g17x_compute.py` | G17X changes to Gravity's compute objects (scratch, tail, shared support, UMA descriptor, shader and resource layout); used by the generators |
| `g17x_initdata.py`, `g17x_initdata_build.py` | G17X InitData in Gravity's firmware VA layout, built from the ADT, the eFuse leakage words and the GPU ID registers |
| `gen_chip_consts.py` | derives the remaining chip constants (`g17x_initdata_chip.py`) from your own InitData dump and kext |
| `gen_compute_inputs.py` | builds the compute test's input image `agx-compute-in.bin` |

`g17x_initdata_chip.py` is generated from Apple data on your machine. It is not published.
See `docs/t6050/gpu-extract.md`. The code is GPL-2.0-only and derives from Gravity Linux's G17G drm-shim.
Set `GRAVITY_PROXYCLIENT` to a Gravity m1n1 checkout's `proxyclient` directory.
