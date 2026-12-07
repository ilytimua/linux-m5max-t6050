# GPU (G17, `gpu,t6050`)

Status (2026-12-07): compute runs through our own kernel driver `agx_g17x` (see [Kernel driver](#kernel-driver-agx_g17x-2026-12-07) at the end). There is no render, Mesa or Vulkan yet. The hardware inventory below comes from the ADT and kext metadata; `kernel/t6050_gpu_probe.py` is the first read-only MMIO check.

## Blocks

All physical addresses are ADT `reg[N]` translated through `/arm-io` `ranges` (`+0x200000000` for `0x21_0000_0000` ranges).

| Block | ADT node | Compatible | Physical address(es) | IRQs | Power-gates | Notes |
|---|---|---|---|---|---|---|
| SGX / GPU MMIO | `/arm-io/sgx` | `gpu,t6050` | `0x2300000000` (`0x3fdc000`)<br>`0x2300d00000` (`0x177000`) | `0x990`–`0x993`, `0x1c2`, `0xaf6`, `0x99f`, `0x9a1` (`interrupts-valid = 0xdf`) | `0x268` (`GFX_SGX`), `0x267` (`GFX_BUSY`) | `reg[1]` overlaps the `0xd00000` ID/misc window |
| GFX ASC 0 | `/arm-io/gfx-asc` | `iop,ascwrap-v6` | `0x2302600000` (`0x88000`)<br>`0x2302050000` (`0x8`) | `0xaee`, `0xaed`, `0xaf0`, `0xaef` (2797–2800) | `0x266` (`GFX_ASC`) | `role = "GFX"`, `iop-gfx-nub` (`iop-nub,rtbuddy-v2`), `iommu-parent = mapper-gfx-asc` |
| GFX ASC 0 mailbox | — | — | `0x2302608000` *(assumption, verify)* | `0xaed`–`0xaf0` | `0x266` (`GFX_ASC`) | Assumed at ASC base `+0x8000` as on PMP/SMC `ascwrap-v6` |
| GFX ASC 1 | `/arm-io/gfx1-asc` | `iop,ascwrap-v6` | `0x2302e00000` (`0x88000`)<br>`0x2302850000` (`0x60000`) | `0xaf2`, `0xaf1`, `0xaf4`, `0xaf3` (2801–2804) | `0x291` (`GFX_ASC1`) | `role = "GFX1"`, `iop-gfx1-nub` (`iop-nub,rtbuddy-v2`), `iommu-parent = mapper-gfx-asc` |
| GFX ASC 1 mailbox | — | — | `0x2302e08000` *(assumption, verify)* | `0xaf1`–`0xaf4` | `0x291` (`GFX_ASC1`) | Assumed at ASC1 base `+0x8000` |
| GFX IOMMU mapper | `/arm-io/mapper-gfx-asc` | `iommu-mapper,gfx` | — | — | — | Not a standard `dart,t8110` node |
| SAPT | `/arm-io/sapt` | — | `table-address = 0x108d2e2c000` | — | — | `n-entries = 0x240000`, `policy = 2` |

### PMGR domain chain

`0x266` (`GFX_ASC`), `0x267` (`GFX_BUSY`), `0x268` (`GFX_SGX`), and `0x291` (`GFX_ASC1`) all have `flags = 0x10` (`PMGR_FLAG_VIRTUAL`, no PS register of their own). Their real power-state registers sit in PMGR **group 3** (`pmgr reg[51]` = `0x2300e80000`, size `0x30000`):

| ID | Name | Group / offset | PS register address | Parents |
|---|---|---|---|---|
| `0x266` | `GFX_ASC` | virtual (`flags = 0x10`) | — | `0x16a` (`GFX`) |
| `0x268` | `GFX_SGX` | virtual (`flags = 0x10`) | — | `0x16a` (`GFX`) |
| `0x291` | `GFX_ASC1` | virtual (`flags = 0x10`) | — | `0x16a` (`GFX`) |
| `0x267` | `GFX_BUSY` | virtual (`flags = 0x10`) | — | none (`0x0`, `0x0`) |
| `0x16a` | `GFX` | grp 3, `+0x110` | `0x2300e80110` | `0x168` (`AFR`), `0x167` (`GPX`) |
| `0x168` | `AFR` | grp 3, `+0x100` | `0x2300e80100` | none |
| `0x167` | `GPX` | grp 3, `+0x000` | `0x2300e80000` | none |

Hardware-verified boot and power-on states (via `/dev/mem` under Linux, `gpu-probe` / `gpu-power-probe`):
* Boot state:
  * `0x167 GPX` (`0x2300e80000`): `0x1f0003ff` (`desired=0xf`, `actual=0xf`, ON)
  * `0x168 AFR` (`0x2300e80100`): `0x0f040300` (`desired=0x0`, `actual=0x0`, OFF, `reset=0`)
  * `0x16a GFX` (`0x2300e80110`): `0x0f040300` (`desired=0x0`, `actual=0x0`, OFF, `reset=0`)
* Power-on test (`0x168 AFR` → `0x16a GFX` → `0xf`): both transition cleanly to `0x0f0403ff` (`actual=0xf`), and cleanly power back off to `0x0f040300`.
* While powered on, both `ascwrap-v6` blocks respond safely to 32-bit reads and report identical halted/idle RTKit states:
  * `gfx-asc` (`0x2302600000`) and `gfx1-asc` (`0x2302e00000`):
    * `CPU_CONTROL` (`+0x0044`): `0x00000000` (`RUN=0`)
    * `CPU_STATUS` (`+0x0048`): `0x0000006a` (`RUNNING=0 STOPPED=1 IDLE=1`)
    * `INBOX_CTRL` (`+0x8110`): `0x00020001` (`EN=1 EMPTY=1`)
    * `OUTBOX_CTRL` (`+0x8114`): `0x00020001` (`EN=1 EMPTY=1`)
  This confirms both `gfx-asc` and `gfx1-asc` mailboxes sit at `+0x8000`.

Other GFX/AFR domains exist in PMGR groups 4 (`0x2380600000`) and 5 (`0x2388300000`), e.g. `PMS_GFX`, `AIC_GFX`, `NUB_GFX_*`.

### Hardware-verified RTKit boot (`gfx-asc` & `gfx1-asc`)

Cold-starting both ASCs (`CPU_CONTROL = 0x10`) while `0x168 AFR` and `0x16a GFX` are powered on (`gpu-rtkit-probe`) succeeds cleanly on both coprocessors:

* `gfx-asc` (`0x2302600000`): `IORVBAR` (`0x2302050000`) = `0x0000010001100001` (locked); boots directly to RTKit v12 (`HELLO min_ver=12 max_ver=12`), `EPMAP` announces endpoints `[0, 1, 32, 33]` (`MGMT`, `CRASHLOG`, `EP 0x20`, `EP 0x21`), `CPU_STATUS = 0x6e`, cleanly halts and powers off.
* `gfx1-asc` (`0x2302e00000`): `IORVBAR` (`0x2302850000`) = `0x00000100011d0001` (locked); identical RTKit v12 boot (`min_ver=12 max_ver=12`), identical endpoints `[0, 1, 32, 33]`, `CPU_STATUS = 0x6e`, cleanly halts and powers off.
* Endpoint startup (`gpu-rtkit-probe --start-eps`, both `gfx-asc` and `gfx1-asc`):
  * `START_EP(1)` (`CRASHLOG`) triggers a pre-allocated 32 KiB (`pages_4k = 8`, `btype = 1`) buffer notification (`iova = 0x1000286c000` on `gfx-asc`, `0x10002928000` on `gfx1-asc`), which is acknowledged back on endpoint `1`.
  * After `ep 1` starts, both ASCs automatically send `IOP_PWR_STATE_ACK` (`0x20` = ON).
  * `AP_PWR_STATE` (`0x20` = ON) is acknowledged (`0x20`), and `START_EP(32)` (`0x20`) + `START_EP(33)` (`0x21`) are accepted (`end CPU_STS = 0x6e`, 6 messages per ASC).
* Warm-restart behavior: halting with `CPU_CONTROL = 0` and powering `0x16a GFX` / `0x168 AFR` down to `0` without an RTKit power-down / `PMGR_RESET` cycle leaves `CPU_STATUS = 0x6e` on subsequent power-on and `0x6c` (`msgs=0`) when `CPU_CONTROL = 0x10` is written again.
* Clean RTKit shutdown & PMGR reset (`gpu-rtkit-probe --clean-stop --pmgr-reset --twice`):
  * On both `gfx-asc` and `gfx1-asc`, `AP_PWR_STATE` (`0x10` = quiesced) is acknowledged (`0x10`) and `IOP_PWR_STATE` (`0x0` = OFF) receives `IOP_PWR_STATE_ACK` (`pwr=0x0`), leaving `CPU_STATUS = 0x6e`.
  * Asserting/deasserting `PMGR_RESET` on `0x16a GFX` (`0x2300e80110`) clears `WAS_PWRGATED`/`WAS_CLKGATED` (`0x0f0400ff`), followed by clean power-off of `0x16a GFX` and `0x168 AFR`.
  * On a second power-on cycle without rebooting Linux, `PMGR_RESET` on `0x16a GFX` does not cold-reset the ASC cores: both remain in `CPU_STATUS = 0x6e` (`msgs=0` on `CPU_CONTROL = 0x10`).
* RTKit sleep/wake test (`gpu-rtkit-probe --wake-if-sleeping --twice`): after a clean `IOP_PWR_STATE(0x0)` shutdown on Cycle 1, Cycle 2 still enters with `CPU_STATUS = 0x6e` and sending `IOP_PWR_STATE(0x20)` + `AP_PWR_STATE(0x20)` produces no replies (`msgs=0`), confirming `IOP_PWR_STATE(0x0)` is a one-way shutdown without a lower-level ASC reset.

### Hardware-verified G17 UAT, SAPT & MMU fault registers

All registers were read safely while `0x168 AFR` and `0x16a GFX` were powered on (`gpu-mmu-probe`):

* UAT MMIO config (`0x2300d08000..0x2300d08030`):
  * `+0x00` (`UAT_EN`): `0x00000001` (already enabled by iBoot/hardware)
  * `+0x04`: `0x000003ff`, `+0x08`: `0x00000001`, `+0x0c`/`+0x10`/`+0x1c..+0x28`/`+0x30`: `0x00000000`
  * `+0x14` / `+0x18` (`TCR0` / `TCR1`): `0x003680d8` / `0x003680d8`
  * `+0x2c` (`TTBAT_PFN`): `0x0423ffea` (`0x0423ffea << 14 = 0x108fffa8000`, already pointing to `gpu-region`)
* SAPT error registers (`0x2300d24044..0x2300d24054`): `0x0000010d`, `0x036b671c`, `0x3f7f7ac7`, `0x0000037a` (bit 31 clear, no active violation).
* MMU fault registers (`0x230000d8c0`, `0x230000d8c8`): `0x0000000000000000`, `0x0000000000000000`.
* Memory carveout peek (`/dev/mem`): `gfx-asc` / `gfx1-asc` pre-allocated crashlog buffers (`0x1000286c000` / `0x10002928000`) are 100% zeroed (`0/4096`), while both `__TEXT` carveouts (`0x10001014000` and `0x10001060000`) are directly readable.
* Cold ASC boot + `ep 0x20 INIT` hardware behavior (`gpu-init-probe` v1/v2):
  * `gfx-shared-region` (`0x108fff28000`) and `gpu-region` (`0x108fffa8000`) are writable via aligned 64-bit `/dev/mem` accesses (unaligned `memset` / `DC ZVA` raises `SIGBUS` on `O_SYNC` mappings).
  * During cold boot of `gfx-asc` and `gfx1-asc` alone (before any host UAT/handoff writes), `gfx-shared-region` (512 KiB = 32 × 16 KiB pages) is split 16 + 16 between the two coprocessors:
    * `gfx-asc` (`GFX`): `pg00..pg15` (`0x108fff28000..0x108fff64000`), with `pg00` holding `GFX` L1 (`nz=3`: `L1[0] = 0x108fff2c403`, `L1[1] = 0x200108fff384cb`, `L1[2] = 0x200108fff244cb` auto-linked to `gfx-shared-l2-region`) and private L2/L3/heap pages spanning `pg01..pg14`.
    * `gfx1-asc` (`GFX1`): `pg16..pg31` (`0x108fff68000..0x108fffa4000`), mirroring the layout with `pg16` holding `GFX1` L1 (`nz=3`: `L1[0] = 0x108fff6c403`, `L1[1] = 0x200108fff784cb`, `L1[2] = 0x200108fff244cb` auto-linked to `gfx-shared-l2-region`).
    * `gfx-shared-l2-region` (`0x108fff24000`) and `gpu-region` (`0x108fffa8000`) remain 100% zero after ASC boot; `gfx-handoff + 0x8` receives `MAGIC_FW = 0x4b1d000000000003`.
    * Both pre-allocated crashlog buffers (`0x1000286c000` and `0x10002928000`) are pre-filled with `0xef` (`0xefefefefefefefef`) by the firmware at boot.
  * Live UAT translation of `mlock`-pinned Linux RAM pages (`gpu-init-probe` v3):
    * Mapping host RAM pages (`TTB1_L3` / `INIT_GFX` / `INIT_GFX1` / `TTB0_L1`) via `/proc/self/pagemap` into `gfx-shared-l2-region` (`L2[0]`) with `PTE_FW_RW = 0x00c000000000074b` (`OS=1`, `UXN=1`, `SH=3`, `Shared`) and completing the `HANDOFF` v3 Dekker lock (`MAGIC_AP = 0x4b1d000000000003`, `TTBAT[0]`) works cleanly with zero `MMU_FSTS` (`0`) and zero `SAPT_ERR` violations.
    * Both `gfx-asc` and `gfx1-asc` read `InitData` from `0xfffffc2000000000` / `0xfffffc2000004000`, pass the initial header check (`0x0c8e4339872804c0` / `0x0000000100000000` at `+0x00`/`+0x28`), and trigger a Data Abort (`ESR = 0x96000004`, `FAR = 0x0`, `x2 = 0xfffffc0002704c00` / `0xfffffc0002835c00`, `x3 = 0xfffffc00031accc` / `0xfffffc00031adcc`) on the unpopulated (`NULL`) sub-region pointers (`+0x08`, `+0x18`, `+0x20`, `+0xa8`).
  * Second-level `InitData` + 42-bit UAT geometry (`gpu-init-probe` v4):
    * Populating `regionA` (`+0x08`), per-ASC `regionB` (`+0x18`), shared `regionC` (`+0x20`), per-ASC `fw_status` (`+0xa8`), and the 104-byte 42-bit UAT geometry block (`+0x30..+0x97`) advances both ASCs past the initial `FAR=0x0` abort (`GFX` `PC = 0xfffffc0000021850` → `0xfffffc0000021860`, `GFX1` `PC = 0xfffffc0000026d70` → `0xfffffc0000026d78`, zero `MMU_FSTS` / `SAPT_ERR`) to a second-level Data Abort at `FAR = 0xfb0` (`ESR = 0x96000004`, `x4 = 0x1`, `x6 = 0x810c2000000000` / `0x810c2000004000`).
  * First bidirectional firmware write to Linux RAM (`gpu-init-probe` v5/v6):
    * `GFX1` actively writes back into host RAM over UAT into `FWSTS_GFX1` (`+0x0 = 0x100000000`, `+0x10 = 0x1`), confirming bidirectional `OS=1` UAT translation with zero `MMU_FSTS` / `SAPT_ERR`.
    * `GFX` advances to `LR = 0xfffffc0000021f94`, `PC = 0xfffffc0000003388` and hits the unmapped guard page past `EXTRA_B0_GFX` at `FAR = 0xfffffc200011c908` (`EXTRA_B0_GFX + 0xc908`, `ESR = 0x96000007`), proving `InitData +0xb0` requires > 50 KiB; expanding `EXTRA_B0_GFX` to 256 KiB (`gpu-init-probe` v6) clears that fault so **both** `GFX` and `GFX1` write `FWSTS_GFX` / `FWSTS_GFX1` (`+0x0 = 0x100000000`, `+0x10 = 0x1`) and converge at `FAR = 0x10` (`ESR = 0x96000004`, `PC = 0xfffffc000001f8ec` on `GFX`, `PC = 0xfffffc0000021060` on `GFX1`).
    * Populating `regionB +0x020..+0x1ff` channel tables (`gpu-init-probe` v7) leaves both `GFX` and `GFX1` at the exact same `FAR = 0x10` (`ESR = 0x96000004`, `PC = 0xfffffc000001f8ec` / `0xfffffc0000021068`), ruling out `regionB` channels as the `FAR = 0x10` source and pointing to unpopulated `HWDATA_0` `io_mappings` / `x1` rodata context.

### Hardware-verified `sgx` ID & core mask registers

All reads completed safely while `AFR` + `GFX` were powered on (`gpu-power-probe --sgx`):

* `ID_VERSION @ 0x2300d04000 = 0x0b041100`
* `ID_UNK08 @ 0x2300d04008 = 0x000b0a00`
* `ID_COUNTS_1 @ 0x2300d04010 = 0x0011040a`
* `ID_COUNTS_2 @ 0x2300d04014 = 0x00040404`
* `ID_UNK18 @ 0x2300d04018 = 0x01320311`
* `ID_CLUSTERS @ 0x2300d0401c = 0x400c1809`
* `CORE_MASK_0/1 (G13/G14G) @ 0x2300d01500/0x2300d01514 = 0x0`
* `CORE_MASKS_G14X[0..2] @ 0x2300e01500..0x2300e01508 = 0xfdef6fdb, 0x000000f6, 0x00000000` (popcount = `26 + 6 = 32` active cores out of 40 slots — exact match for the 32-core M5 Max GPU, confirming G17X keeps the G14X core mask register offsets).

### G17 firmware command dispatch (static, from the `gpu-init-probe` v38 GFX image dump)

Source: `gpu-init-probe` v38 copied the `GFX` firmware image (VA `0xfffffc0000000000`, `70` pages / `0x118000` B, sha256 `0d5f052093dfd444…`, `RTKit_armv8_lightning_Oz_flto_pac-3514.60.8`, `G17 Firmware initializing`, `FW Build variant: g17c`, `FW Build version: a0`) to `work/fw/gfx-fw.bin` (not in git). Disassembled with `llvm-objcopy -I binary -O elf64-littleaarch64 --rename-section .data=.text,alloc,load,readonly,code` + `llvm-objdump -d --adjust-vma=0xfffffc0000000000`. Code is mapped from PA `0x10001180000` (= `IORVBAR`), not `0x10001014000`.

**TX queue entry → queue scan.** `0x271d4` (pipe task `0x269ec`) handles a 24-byte TX ring entry with `type (+0x10) == 2` by calling `0x13aec(cqi = +0x08, head = u16 +0x14, flag = u8 +0x17, qbit = u8 +0x16, x4 = 0, pipe = 2)`.

**Queue scan `0x13aec(cqi, head, flag, qbit, x4, pipe)`.** `ptrs = cqi+0x00`, `rb = cqi+0x08`; `rptr = u32 ptrs+0x00`, ring size (modulus) `= u32 ptrs+0x60` (we write `0x100` at `+0x50` — `+0x60` was `0`, so no wrap), `head = ptrs+0x50` only when `x4 != 0`. It writes `cqi+0x1c = head` and `ptrs+0x30 = head`, then for each `rb[rptr]` calls `0x126e0(cqi, qbit, pipe, wc, x4)`. A return of `1` advances `rptr`; `0` parks the queue in the pending bitmap at `0xfffffc00000be560` (bit `qbit`). Finally it writes `rptr` back to `ptrs+0x00`.

**Per-command switch `0x126e0`.** Tag = `u32 wc+0x000`, jump table at `0xfffffc0000013aa0` (tags `0..0x12`, above that → error). The first action of every case is a cache invalidate of the command with its full size:

| Tag | Command size | `0xc8` Notifier pointer | Other fields read here | Likely meaning |
|---|---|---|---|---|
| 0 | `0x9a0` | `+0x10` | `x3 = u64 wc+0x8ce` | vertex / TA |
| 1 | `0x2240` | **`+0x20`** | `x3 = u64 wc+0x2168` | fragment / 3D (v37 crash: `+0x20 = 0`) |
| 2 | `0x9e0` | `+0x10` | `x3 = u64 wc+0x8f4` | TA variant |
| 3 | `0x1040` | `+0x10` | `x3 = u64 wc+0xf68` | compute (v30..v36 path, `LR=0x12ad8`) |
| 4 | `0x48` | — | `stamp_ptr = u64 wc+0x04` (unaligned), `wait = u32 wc+0x18`; `u32 *stamp_ptr` compared, then `wc+0x0c/+0x14/+0x24/+0x2c` | barrier / wait-for-stamp |
| 5 | `0x18` | — | `u32 wc+0x04`, `ptr = u64 wc+0x0c` → `0x90`-byte object | — |
| 6, 8, 10, 11, 13, 17 | — | — | error path (prints the tag) | invalid |
| 7 | `0x60` | `u64 wc+0x0c` | `x3 = u64 wc+0x28` | — |
| 9 | `0x88` | `u64 wc+0x0c` | — | — |
| 12 | `0x18` | — | `u16 wc+0x04`, `u64 wc+0x06`, `ptr = u64 wc+0x0e` → `0x68`-byte object | — |
| 14 | `0x18` | — | `u16 wc+0x04`, `u16 wc+0x06`, `u64 wc+0x09` | — |
| 15 | `0x88` | — | many packed fields (`+0x04..+0x6e`) | — |
| 16 | `0x18` | — | `u16 wc+0x04`, `u64 wc+0x06`, `u32 wc+0x0e` | — |
| 18 | `0x48` | — | `ptr = u64 wc+0x04`, `u64 wc+0x1c` | — |

For tags `0/1/2/3/7/9` the case ends in `0x19338(pipe, list = cqi+0x10, notifier, x3)`, which **only inserts the `0xc8`-byte Notifier into the stamp-sorted list** at `cqi+0x10` (sort key `u32 notifier+0x08`, "in list" flag `u32 +0x94`, links `+0x98` / `+0xa0`) and returns `1`. These are the 8 `CMDQ_CL` writes seen in v35–v37. The command is not executed in this pass.

**Execution / hardware-event side.** `0xebcc` loops over 32-byte ring descriptors (`+0x08` base, `+0x10` count, `+0x14` stride, `+0x18` index, `+0x1c` read index). The number of new entries comes from a **hardware register** `sgx + 0x21168 + 8*index` (upper 16 bits; inside the slot-17 window `0x2300000000`/`0x21500`). For each entry it calls `0xbfc8` (filter), then `0xc22c(desc, pipe, …)`. There `desc+0x30` is the command (bit 0 is a flag), `desc+0x38` is the CQI (`0x78` bytes), and `desc+0x00` is a packed word (pipe in bits `4..5`). For compute (tag 3), `0xc22c` reads the command tail: `+0xf0a` (bit 4), `+0xf50`, `+0xf54`, `+0xf60`, `+0xf68`, `+0xfac` (u64) and `+0xff9` (u32), passes both to `0x1e2c0`, reads `+0x101d`, and increments `cqi+0x54` only when `+0xff9 != 0`. **So the command runs when an entry appears in a ring driven by GPU hardware, not from the TX ring.** What produces those ring entries (a hardware kick register written from a MicroSequence, or a host write) is still open.

**Hardware check (v38).** The `tag=4` submission crashed exactly where the table predicts: `PC=0xfffffc0000012968` (`ldr w9, [x9]` with `x9 = u64 wc+0x04 = 1`), `FAR=0x1`, `x1=0x48`. In the pre-`INIT` dump, the globals used by the execution path (`0x1096c8`, `0x108888`, `0x109410`, `0x109e1c`) are still `0`: they are set during `INIT`. `gpu-init-probe` v39 submits only a clean compute command (`tag=3`), dumps the image again after the run (`/root/gfx-fw-post.bin`), and logs those globals.

**v39 result and the hardware queue.** v39 ran clean (`tag=3`, no crash, `CL0(r=1,m=1,w=1)`, same 8 `CMDQ_CL` writes). In the post-run dump the whole globals page `0x108000..0x10bfff` is still zero while other data pages changed, so the hot globals stay in the ASC's non-coherent cache and cannot be read through `/dev/mem`. Statically, `[0x1096c8]` is the VA of the **AGX register window** (slot 17, `0x2300000000`, `0x21500`): the firmware uses `+0x10398`, `+0x14008`, `+0x1a800`, `+0x1c860/+0x1c870/+0x1c878` (writes `(id << 8) | 1`), `+0x21140`, `+0x21168 + 8*i` (event-ring write counters), `+0x21230` and `+0xc020/+0xc078/+0xc0f0/+0xc0f8/+0xc120`. The ring consumed by `0xebcc` → `0xc22c` is a **GPU hardware event ring**. `0x153f8` (called from `0x27a98`) reads the current compute command (size `0x1040`) straight from `sgx+0xc0f0`, so compute work runs on a hardware queue and the firmware handles its events. For vertex work (tag 0), `0x25c04` builds a hardware job object whose callback is `0x16a7c` (or `0x17cd4` when `[cfg+0x283e] == 3`), which calls the kick helpers `0x201fc` / `0x1ffa0` / `0x1fddc`. Open: what writes the compute command address into the hardware queue, and on which condition.

**Submission model (static, continued).**

* *INIT handler* `0x21750` (from `0x24bf4`): accepts `ep 0x20` messages with bits `[55:48] = 0x81`, sign-extends the address (`| 0xfffff00000000000`), checks `InitData+0x00 == 0x0c8e4339872804c0` and copies `0xc8` bytes of InitData to `0xfffffc0000108890`. Hence `G[0x108888] = InitData+0x18 = REG_B`, `G[0x10b780] = InitData+0x20`, `G[0x1087b8] = InitData+0xa8`, `G[0x109248] = InitData+0xb0`, `G[0x10b788] = InitData+0xb8`, `G[0x1087b0] = InitData+0xc0`; `u32 InitData+0x2c` must be non-zero.
* *Main loop* `0x29a8c`: event bits collect atomically in `0x1089e8` and are dispatched through a table at `0xfffffc00000782e8` (24-byte entries `{mask, handler, arg}`): `0x2000000 / 0x1000000 / 0x800000 → 0x267c4` (host doorbells; TX queues via `0x271d4` → `0x13aec`, and `0xfeec`); `0x200000 → 0x25c04` (set by the GPU interrupt handler around `0x24204`, which uses `sgx+0x211b0/+0x21238/+0x21240`); `0x80000000 → 0x27a98` (faults, reads `sgx+0xc0f0`); `0x10000000 / 0x40000000 / 0x20000000 / 0x8000000 / 0x100000 / 0x4000000 → 0x27384`; `0x2000000000 → 0x2a56c`; `0x1 / 0x2 / 0x4 → 0x2a560`; `0x20000 → 0x2a538`; `0x80000 → 0x2a3f0`; `0x40000 → 0x2a3e4`.
* *Hardware queue slots* (in the per-command switch `0x126e0`, slot table at `0xfffffc00000b94d0`, 40 bytes per slot, up to `0x80` slots):
  * **tag 15** (`0x88` B) registers a slot: `slot = u16 +0x18`, `addr = u64 +0x08` (32-byte aligned), `a = u32 +0x04`, `b' = u32 +0x1e` (encoded as `b = 3*(4-b') - 2`), `pipe = u32 +0x22` (`< 3`), `u32 +0x1a != 0` (else skipped), optional `u64 +0x2a` (stored when `u32 +0x26 != 0`). Then, **only when `G[0x109e1c] == 0`**, it writes the slot number to `sgx+0x103a8` and `(addr & 0x7ffffffffe0) | (a << 48) | (b << 54) | ((1 + pipe) << 60)` to **`sgx+0x21008`**, and updates the slot bitmasks `+0x21068/+0x21070/+0x21078/+0x21080` (checked against `+0x21038/+0x21040`).
  * **tag 14** (`0x18` B): `slot = u16 +0x04`, `n = u16 +0x06` → `sgx+0x103a8 = slot`, **`sgx+0x21018 = n`** (doorbell: n new entries).
  * **tag 16** (`0x18` B): releases `slot = u16 +0x04` (clears its bit, writes `-1` to `+0x210d8/+0x210e0`).
  * **tag 12** (`0x18` B): `slot = u16 +0x04`, `u64 +0x06`, `ptr = u64 +0x0e` → `0x68`-byte object.
* *Event rings* (GPU → firmware): an array of 4 descriptors at **`HWDATA_0 + 0x2740`** (`*(REG_B+0x000) + 0x2740`; index order `[1, 3, 0, 2]` from `0x48a38`), 32 bytes each: `+0x00` non-zero = active, `+0x08` ring VA, `+0x10` entry count, `+0x14` entry stride, `+0x18` hardware ring index `i`, `+0x1c` read index. The write index comes from `sgx + 0x21168 + 8*i` (bits `[31:16]`), and the hardware ring base register is `sgx + 0x21148 + 8*i`, programmed by `0xfeec` (`0x100b0..0x10144`, rings at `+0x2780`/`+0x27a0`) as `(addr & 0x7ffffffffe0) | (count << 48) | 1`. Each entry is checked by `0xbfc8` and executed by `0xc22c`, which uses `+0x00` (packed: pipe in bits `[5:4]`), `+0x10..+0x28`, `+0x30` (command pointer, bit 0 = flag) and `+0x38` (CQI). **In our InitData `HWDATA_0 + 0x2740..+0x27bf` is zero, so the firmware never consumes GPU events.**
* `G[0x109e1c]` selects the mode: when non-zero, tag 15 skips the hardware write, `0xc22c` inserts notifiers and `0x153f8` invalidates the command. Its source is not known yet.

**v40 result (tag 15 on real hardware).** With the four event-ring descriptors filled and a tag-15 command for slot 0 (`a = 6`, `b' = 1`, `pipe = 2`, ring `HWQ`), the firmware programmed the hardware: `sgx+0x21008 = 0x31c6042000a04001` (ring VA, `a = 6`, `b = 7`, `pipe + 1 = 3`), `+0x21038 = 1`, `+0x21100 = 0x4000000000000000`, `+0x211c0 = 0x11`, and the event-ring bases `+0x21148..+0x21160 = (VA) | 64 << 48 | 1` (`0x400420009ec001` ...). So `G[0x109e1c] == 0` (hardware-queue mode) and the descriptors at `HWDATA_0+0x2740` are accepted. Other changes: `+0x21010: 0x200000c08c18c21 → 0`, `+0x21020 → 0xffffffffff`, `+0x21028 → 0x7fffffffff`, `+0x211c8/+0x211d0: 1 → 0`, `+0x211e0 → 0x3fffffffffffff`. Then the GFX ASC crashed in the cache-flush helper `0x2c8f8` (`PC = 0x48370`, `LR = 0x135e4`, `x0 = 0`, `x1 = 0x88`). Cause: after the register writes, tag 15 continues at `0x135a0` and, **when `u64 +0x3e != -1`**, binds a context: it reads `u32 +0x46` (index into a `0xf0`-byte table at `0x5f7a0`), compares `+0x3e` with the entry's `+0x08`, and flushes and reads the **`0x88`-byte object at `ptr +0x36`** (uses its `+0x08`, `+0x10`, `+0x7c`). Our `+0x3e` was 0 and `+0x36` NULL. More of the tail of tag 15: `u32 +0x32` = an index stored with the binding (also a bit in `sgx+0xd8f0`); `ptr +0x6e` (non-zero) → `0x90`-byte object bound through `u64 +0x76`, `u32 +0x7e` (table at `0x70560`, `0x50` per entry) and bit `u32 +0x82`; `u32 +0x62 != 0` → `sgx+0xd800 = 0x100` and sets (or, with `u32 +0x66 == 0`, clears) bit `+0x32` in `sgx+0xd8f0`; `u32 +0x6a` → a flag byte in the `0x5c428` slot table (`+0x23`); `u32 +0x52 != 0` enables a block at `0x12f74` (`+0x4a`, `+0x56`, `+0x5a`, `+0x5e`). The case returns 1 (command consumed). v41 sets `+0x3e = -1` and leaves the others zero.

**v41 result.** With `+0x3e = -1` tag 15 completes (no crash), and a following tag 14 (`slot 0`, `n = 1`) is consumed as well (`CL0 r = 2`, both ASCs alive, `CPU_STS = 0x6e`, `MMU_FSTS = 0`). The ring entry was all zero; nothing appeared in the event rings (`+0x21168..+0x21180 = 0`) and `HWQ` was untouched. Register changes beyond v40: `+0x21208: 7 → 4` (bits 0..1 cleared; the firmware's idle check `0xf4a4` and `0x6888` test bit 2 of this register together with the event-ring write counters) and `+0x21010` ends as `1 << 49` instead of 0.

**The macOS driver side (AGXG17X, symbols present).** Apple calls these hardware queues **KSM kick queues** (`AGXKSMKickQueue`, 0x80 of them, created by `AGXAccelerator::createKSMKickQueues`), and the four event rings **`KSMCompletionQueue0..3`**. Tag 15 is `AGFIChannelCommandKSMKickQueueConfigUpdate` (built by `AGXCommandDescriptor::initKSMKickQueueConfigUpdateCommand`), tag 14 is `KSMKickQueueAddKicks` (`KSMKickQueue::addKicks(n, ts)`; a direct path writes `0x21018 = n` through a register list), and there is also a `KSMKickQueueEntrySignal` command. The driver fills tag 15 as: `+0x00 = 15`, `+0x04 = 0`, `+0x08` = ring GPU VA (`queue+0x80`), `+0x10` = the same ring mapped for the firmware (`queue+0x88`), `+0x18` = queue id, `+0x1a` = a descriptor flag (bit 0), `+0x1e` = priority (`queue+0x1c`), `+0x22` = pipe (virtual call), `+0x26 = 0`, `+0x2a = 0`, `+0x32` = context id (`desc+0x154`), `+0x36 = 0`, `+0x3e = -1`, `+0x46 = -1`, `+0x4a/+0x52/+0x5a = 0`, `+0x62` = flag (`desc+0x190`), `+0x66` = virtual call, `+0x6a = 0`, `+0x6e = 0`, `+0x76 = -1`, `+0x7e = -1` (8 bytes). The driver can also program a queue directly (`KSMKickQueue::configureHardware`): `0x21008 = (ring & 0x7ffffffffe0) | (3*(4-prio)-2) << 54 | (1+pipe) << 60` for register-list target `qid << 44`. **Kick entries** are `0x200` bytes (firmware `0xbfc8` indexes the firmware ring by `ts & 0xff` times `0x200`): `u64 +0x00 = type (bits 1:0) | ts << 2 (bits 2..41: low byte = ring index, upper bits = wrap count) | qid << 42 | prio << 59`; `+0x10/+0x18` = 128-bit KSM event flag mask; `u64 +0x20` = valid-parents mask, `+0x28` = 32 parent entries (`ts | qid << 40`); `+0x128..+0x147` = `AGXKSMKickQueueEntryPayload` (4 × u64); `+0x180` = parent dependency types (2 bits each). NOP entries have type 2 (`encodeNOPKickEntry`); compute entries come from `encodeCLKickEntry` → `encodeKickEntry` (register lists from the command descriptor). After an entry the driver advances `ts` (index mod entry count, `+0x100` on wrap) and the first entry of a queue normally depends on `ts - 1` of the same queue.

**v42 result and the KSM registers.** With tag 15 built like the driver's (`sgx+0x21008 = 0x31c0042000a04001`, `a = 0`) and a NOP entry (`w0 = 0x0800000000000002`) rung by tag 14 (`n = 1`), the outcome is identical to v41: no crash, no completion event (`EVRING` empty, `+0x21168..+0x21180 = 0`), the entry untouched, `+0x21208: 7 → 4`, `+0x21010 = 1 << 49`, `+0x21020 = 0xffffffffff`, `+0x21028 = 0x7fffffffff`. From the driver: per-queue registers are `0x21008` (config), `0x21010`, `0x21018` (add kicks), `0x21020`, `0x21028`, selected by queue id (the firmware writes the id to `sgx+0x103a8`; the driver uses an indirect address/data pair with selector `qid << 44 | 0x0020080000000000 | reg`); `0x21038/0x21040` = enabled-queue mask (read), `0x21068/0x21070` = enable-set, `0x21078/0x21080` = enable-clear (firmware `0x12dc4..0x12e70`); `0x21108..0x21120` = KSM event-flag set, `0x21128..0x21140` = event-flag clear (`halSetEventFlags`/`halResetEventFlags`); `printKSMKickQueueState` also reads `0x21048..0x21060`, `0x211c8/0x211d0`, `0x211e8/0x211f0`, `0x21208` and `0x21168..0x21180`. Reading `0x21020 = 0xffffffffff` as "last completed ts = -1" fits a queue that was configured and kicked but never ran. The firmware's idle check `0xf4a4` treats `0x21208` bits 0..1 = 0 as busy. Working hypothesis: the KSM front end (`SKSMInGPUCorePowerDomain`) waits for GPU power-up, which the firmware drives from power/perf data we do not supply yet (the ADT `sgx` node carries `perf-states*`, `cs-perf-states`, `gpu-num-perf-states = 13`, `perf-state-table-count = 4`), and some of its power writes land in `io_mappings` slots we back with RAM (`0`, `11`, `20`, `23`, `24`, `46`, `58`). The driver's static PIO table (`AGXAcceleratorX::getPIORelativeOffsetTable`, 20 entries at `0xfffffe0007157028`) lists exactly our 13 static `sgx` slots plus dynamic ones (`20`, `21`, `18`, `19`, `24`, `23`, `59`, `50`) whose addresses are filled at run time; the rest come from `AGXArmFirmware::allocFirmwareData` (`createFWPIOMapping`).

**v43 result: the queue takes the work and stalls.** The AGX time series shows tag 15 resetting the queue (`+0x21010 → 0`, `+0x21020 = 0xffffffffff`, `+0x21028 = 0x7fffffffff`). Within 20 ms of the tag-14 doorbell `+0x21010` becomes `1<<49` and `+0x21208` goes `7 → 4` (busy). Nothing changes after that, at ~0.25 s or at the end. No event, the NOP entry is untouched, no crash, `MMU_FSTS = 0`. So KSM registered the kick and does not execute it. The likely cause is that the GPU core is not powered or clocked. The firmware does write to power/DVFM windows, but in v43 these were RAM dummies.

**Firmware io_mappings slots → kext regions (`AGXAccelerator::configureDevice`, `AGX·PI_300·X·A0·Accelerator(X)::configureDevice`).** The kext keeps a 60-entry table at `acc+0x768`, `0x438` bytes per entry. The fields are: `+0` flags, `+4` count, `+8` PA array, `+0x208` size and `+0x430` name. Its index equals the firmware's io_mappings slot (`HWDATA_0+0x640+slot*0x28`). The table holds 13 static slots (`getPIORelativeOffsetTable`), which are the ones `--real-mmio` already maps. The slots the firmware writes into dummies in v43 are:

| Slot | Name | PA (count × stride) | v43 firmware writes |
|---|---|---|---|
| 0 | AICSWIntRegs | `0x280414000`, `0x4000` | `+0x630 = 0x08000000` (software interrupt to the AP) |
| 11 | PushTelemetryDashboardConfigRegs | `0x284258000`, `0x4000` | `+0x250`, `+0x758` |
| 20 | AFRRegs | `sgx+0x3000000` + i×`0x200000`, `0x40000` each (2/4/8 by chip) | `+0x0 = 0x0001010100000000`, `+0x10 = 1`, `+0x118 = 0x10` (instance 0 and another) |
| 23 | AFR DVFM Regs | `sgx+0xf00000` (+ die×`0x4000000000`), `0x10000` | `1` at `+0x0` of a page above the first |
| 24 | MGPU DVFM Regs | `sgx+0xec0000` + k×`0x10000` (per die) | `1` at `+0x0` of a page above the first |
| 46 | ThrottleStatisticCounterRegs | `sgx+0xe33800`, `0x49c` | counter masks `+0x80..+0x288` |
| 58 | ThrottleStateCountersCS | (not resolved) | same masks as 46 |

Other dynamic slots found on the way: 18 AFRClkGenRegs (`sgx+0xeb4000`), 22 GFXCAXI2AFRegs (`sgx+0x1000000`), 44 MetrologySensorRegs (`sgx+0xe08000` + i×`0x8000`), 52 AFRMetrologySensorRegs (`sgx+0xe48000`), 59 AFRD2DNIRegs (`0x2303580000..`, 4 entries), 3 MCache registers, 4 AICBankedRegisters (`0x280468000`), 9/10 PushTelemetryDashboard(Read)Regs, 14 PMSMetrologySensorRegs (`0x2380300000`).

**v44 plan.** `--real-mmio` additionally maps slots 20, 23, 24 and 46 to the real registers above. Each window is mapped contiguously from its base, so instance i stays at base + i × stride. Slots 0 and 11 stay dummies, since one is an AP interrupt and the other is outside the GPU. `--no-power-mmio` gives v43 behaviour. `--power-peek` reads the touched AFR/DVFM registers from Linux after the run. What to look for: KSM `+0x21208` returning to 7, an event in `EVRING`, or a firmware fault in a power window.

**v44 result: SError on GFX1 in AFRRegs.** With slots 20/23/24/46 real, GFX1 crashed right after the barrier ack, before DC_Init. The crash log shows `ESR = 0xbe000000` (SError) at `FAR = l2c_adr = 0x2303050010`, which is `AFRRegs + 0x50010`. That address lies between the kext's AFR instance 0 (`+0..+0x40000`) and instance 1 (`+0x200000`). So the firmware's instance layout for slot 20 is not the kext's contiguous one: it probably derives the stride from the io_mappings entry. In v43 the same values (`+0x0`, `+0x10`, `+0x118`) went to page 0 and to a "hi" page. Slot 23 and 46 writes went to the real registers with no visible fault. Slot 24 still wrote `1` beyond its `0x40000` real part (sink). GFX stayed up, `MMU_FSTS = 0`, and KSM was untouched because no work was sent.

**v45.** Slot 20 maps only AFR instance 0 (`0x40000`) as real MMIO. Window pages 16..47 of slots 20 and 24 (`+0x40000..+0xbffff`) each get their own RAM page (`IOMAP_HI`, 64 pages, 741 pages in total). The log then prints the exact window offset of every firmware write past the real part, which shows the stride the firmware uses.

**v45 result: no crash, the firmware walks fixed strides.** Both ASCs stayed up (`crash=[]`). Tags 15 and 14 behaved exactly as in v43: `+0x21208: 7 → 4`, `+0x21010 = 1<<49`, no event, NOP untouched. So the real AFR0/AFR-DVFM/throttle windows do not unblock KSM. `IOMAP_HI` shows two layouts:
- Slot 20 (AFRRegs): `0x0001010100000000` at `+0x0`, `1` at `+0x10` and `0x10` at `+0x118`, repeated every `0x10000` (`+0x40000, +0x50000 … +0xb0000`, and more in the sink above `+0xc0000`). The writes inside the real `0x40000` (`+0x0..+0x30000`) did not fault, and v44 showed `+0x40000` does not fault either.
- Slot 24 (MGPU DVFM): `1` at `+0x4000` of every `0x40000` (`+0x44000`, `+0x84000`, more in the sink).

The firmware therefore iterates over many sub-blocks with its own strides. The window must present them in that layout, which is not the contiguous PA layout.

**v46.** The per-page RAM now covers 256 window pages per slot. For slot 20 that is `+0x40000..+0x43ffff`. For slot 24 it is `+0x10000..+0x40ffff`, and its real part shrinks to the first `0x10000`. This counts the instances so that each can be paired with the kext's PA list.

**v46 result: instance counts, and the stride is the io_mappings size field.** No crash; KSM was unchanged (`7 → 4`, no event).
- Slot 20 is written at exactly 16 blocks of `0x10000` (`+0x0..+0xf0000`, each `+0x0/+0x10/+0x118`), with nothing in the sink beyond that. With the size field `0x40000` this reads as 4 AFR instances of 4 sub-blocks. That matches the kext's `0x40000` AFR instances at `sgx+0x3000000 + i×0x200000` with 4 AFRs.
- Slot 24 is written (`1` at `+0x4000`) at `+0x4000, +0x14000, +0x24000, +0x34000`: 4 instances at stride `0x10000`. In v44/v45 the size field was `0x40000` and the same writes landed every `0x40000`. So the firmware takes the instance stride from the io_mappings `+0x10` size field. The v44 contiguous mapping therefore sent instance 1 of MGPU DVFM into AFR DVFM (`sgx+0xf04000`).

**v47.** Both slots use the firmware's layout. Slot 20 maps 4 AFR instances back to back (window `i×0x40000` → `sgx+0x3000000 + i×0x200000`) with size field `0x40000`. Slot 24 maps `sgx+0xec0000..+0x40000` (4 instances) with size field `0x10000`. `IOMAP_HI` moves behind them: slot 20 from `+0x100000`, slot 24 from `+0x40000`. If an AFR instance does not exist, expect an SError like v44's.

**v47 result: all firmware power/DVFM writes reach real hardware, KSM still stalls.** All four AFR instances exist: no SError, both ASCs up, and nothing lands in `IOMAP_HI` or the sink. The only writes left in dummies are slot 0 (AIC software interrupt), slot 11 (telemetry config) and slot 58 (`ThrottleStateCountersCS` masks). KSM behaves exactly as in v43: `+0x21208: 7 → 4`, `+0x21010 = 1<<49`, no event, NOP untouched, `MMU_FSTS = 0`. The missing AFR/DVFM init was therefore not the blocker. Leads for the next step, from static analysis:
- `AGXAccelerator::createKSMKickQueues` allocates a `0x2000`-byte **`fKSMKickQueueSharedState`** (acc+`0x13ba0`: resource, CPU VA, GPU VA; zero-filled). How it reaches the firmware or KSM is not found yet. We provide nothing like it.
- The GPU config description has the flag **`SKSMInGPUCorePowerDomain`**, so KSM sits in the GPU core power domain. Its registers read fine, so the domain is at least partly up.
- macOS fills only some io_mappings slots (12 static PIO slots plus the dynamic ones set in `configureDevice`). Slots like 35 `KSM FE Regs` are never given a PA. We back every slot with a RAM window, so firmware *reads* of unpopulated slots return 0 and cannot be seen in the log.
- The `G[...]` printout from the firmware data dump is useless: the hot globals stay in the ASC cache (known since v39).

**Kext: macOS drives KSM and GPU core power from the CPU.**
- **Queue config and kicks.** `AGX·PI_300·X·A0·KSMKickQueue::configureHardware` and `::addKicks` write the KSM queue registers from the AP, through an indirect window. The address word is `0x0020080000021000+reg | qid<<44` (config `+0x1008`, add-kicks `+0x1018`). The window offsets come from acc+`0x11638/0x1163c/0x11640`. Enable and disable use the `0x21068/0x21078` masks.
- **Fender gating around every access.** Each such access is wrapped in `G17::AGXArmFenderChinook::disableDynamicFenderGating`, which sets `sgx+0xd06030 |= 4`, and `enableDynamicFenderGating`, which does `&= ~6`. The Fender controller comes from `halNewFenderController`, and its region is at `getFenderRegionOffset = 0xd00000`.
- **Core power check.** `AGXArmFirmware::isGPUCorePowerEnabled` reads the GPC performance state `sgx+0xe01000 & 0xf` through `AGXFenderCommon::getGPCPerformanceState` (vtable `+0x10`).
- **Other Fender interfaces.** `ensurePoweredHardware` calls `AGXArmFirmware::changePowerStateTo(1)` and `setGFXDeviceBusy`. The Fender object also has `isPoweredOffWaitingForKicks`, `isPoweredOffWaitingOnHost`, `didGPUWakeUp` and config-RAM commands.
- **Shared state buffer.** `fKSMKickQueueSharedState` (0x2000 B) is a per-queue 0x40-byte block holding a 256-bit bitmap, one bit per entry. `AGXChannel::encodeNops` clears the bit of each NOP entry. How the firmware or KSM gets its GPU VA is still not found.

**v48.** The AGX snapshots add the Fender registers `+0xd06030`, `+0xe01000`, `+0xe01010` and `+0xe01014` (u32). Before the tag-14 doorbell the probe sets `sgx+0xd06030` bit 2 like the driver and keeps it set. `--no-fender-hold` gives v47 behaviour.

## Firmware

* macOS kernelcache kexts: `com.apple.AGXG17X` (`362.5.1`), `com.apple.AGXFirmwareKextG17XRTBuddy` (`1`), `com.apple.AGXFirmwareKextRTBuddy64` (`362.5.1`), `com.apple.iokit.IOGPUFamily` (`162.16.1`).
* Boot firmware objects: `GFX.img4` and `Ap,GFX1Firmware.img4`.
* Both nubs (`iop-gfx-nub` with `firmware-name = "GFX"`, `iop-gfx1-nub` with `firmware-name = "GFX1"`) are marked `pre-loaded = 1` and `no-firmware-service` (firmware is already placed in DRAM by iBoot, like PMP/ANS).
* Both ASCs share `rtkit-private-vm-region-base = 0xfffffc0000000000`, `rtkit-private-vm-region-size = 0x2000000000` (128 GiB).

### `segment-ranges` format and values

Each entry in `segment-ranges` is 32 bytes (`struct adt_segment_ranges` in m1n1 `src/adt.h`):
`u64 phys`, `u64 iova`, `u64 remap`, `u32 size`, `u32 flags`.

| Node | Segment | `phys` | `iova` | `remap` | `size` | `flags` |
|---|---|---|---|---|---|---|
| `gfx-asc` / `iop-gfx-nub` | `__TEXT` | `0x10001014000` | `0xfffffc0000000000` | `0x10001014000` | `0x4c000` | `0x1` |
| `gfx-asc` / `iop-gfx-nub` | `__DATA` | `0x10002704000` | `0xfffffc000004c000` | `0x10002704000` | `0x130000` | `0x0` |
| `gfx1-asc` / `iop-gfx1-nub` | `__TEXT` | `0x10001060000` | `0xfffffc0000000000` | `0x10001060000` | `0x54000` | `0x1` |
| `gfx1-asc` / `iop-gfx1-nub` | `__DATA` | `0x10002834000` | `0xfffffc0000054000` | `0x10002834000` | `0x130000` | `0x0` |

Note that `gfx-asc` `__DATA` matches `/arm-io/sgx` `gfx-data-base`/`gfx-data-size`, and `gfx1-asc` `__DATA` matches `gfx1-data-base`/`gfx1-data-size`.

## UAT / handoff and carveout regions

Properties on `/arm-io/sgx` and matching entries in `/chosen/carveout-memory-map`:

| Purpose | `/arm-io/sgx` property | Address | Size | `carveout-memory-map` |
|---|---|---|---|---|
| UAT handoff | `gfx-handoff-base` / `-size` | `0x108fff20000` | `0x4000` | `region-id-56` |
| Shared L2 region | `gfx-shared-l2-region-base` / `-size` | `0x108fff24000` | `0x4000` | `region-id-217` |
| UAT pagetables (`gfx-shared-region`) | `gfx-shared-region-base` / `-size` | `0x108fff28000` | `0x80000` | `region-id-52` |
| UAT TTBs (`gpu-region`) | `gpu-region-base` / `-size` | `0x108fffa8000` | `0x4000` | `region-id-8` |
| GFX data (`__DATA`) | `gfx-data-base` / `-size` | `0x10002704000` | `0x130000` | — |
| GFX1 data (`__DATA`) | `gfx1-data-base` / `-size` | `0x10002834000` | `0x130000` | — |
| SAPT table | (`/arm-io/sapt` `table-address`) | `0x108d2e2c000` | `0x90000` | `region-id-183` |

* `ttbat-phys-addr-base = 0x423ffea` equals `gpu-region-base >> 14` (`0x108fffa8000 >> 14 = 0x423ffea`), i.e. the 16 KiB page frame number of `gpu-region-base`.
* `gptbat-ready = 1`, `agx-address-space-mgmt-mode = 1`, `has-kf = 1`.
* `gfx-data-shared-ro-base`/`-size`, `gfx-data-shared-rw-base`/`-size`, and the `gfx1-data-shared-*` counterparts are `0`.
* `gpu-uat-probe` verified that all five carveout regions (`gfx-handoff`, `gfx-shared-l2-region`, `gpu-region`, `gfx-shared-region`, `sapt`) are cleanly readable via `/dev/mem` and 100% zero-initialized at Linux boot.

## Differences vs t602x (M2 Pro/Max/Ultra, supported by m1n1 `kboot_gpu.c` / Asahi)

In `m1n1-t6050/src/kboot_gpu.c`, `dt_set_gpu()` currently supports up to `T6022` (`t602x`) and skips `T6050` (`"ADT: GPU: unsupported chip!"`, returning `0`).

| Needed by Asahi / `kboot_gpu.c` (t602x) | Present on t6050? | Notes / t6050 difference |
|---|---|---|
| Single ASC `/arm-io/gfx-asc` | Yes + **second ASC** | Added `/arm-io/gfx1-asc` (`iop-gfx1-nub`, firmware `"GFX1"`), likely separate coprocessor for G17 architecture |
| `gpu,t602x` / `apple,agx-t602x` | `gpu,t6050` | New **G17** generation (`AGXG17X`), not G14 |
| `gfx-handoff-base/-size` → `/reserved-memory/uat-handoff` | Yes | `0x108fff20000`, `0x4000` |
| `gfx-shared-region-base/-size` → `/reserved-memory/uat-pagetables` | Yes | `0x108fff28000`, `0x80000` |
| `gpu-region-base/-size` → `/reserved-memory/uat-ttbs` | Yes + new props | `0x108fffa8000`, `0x4000`; also `gfx-shared-l2-region-*`, `ttbat-phys-addr-base`, `gptbat-ready = 1`, `agx-address-space-mgmt-mode = 1` |
| `gfx-data-base/-size` | Yes + `gfx1-data-*` | `0x10002704000` (`0x130000`) and `0x10002834000` (`0x130000`), matching ASC `__DATA` segments |
| `perf-state-count`, `perf-state-table-count`, `perf-states`, `perf-states-sram` | Yes | `perf-state-count = 14`, `perf-state-table-count = 4`, plus per-table `perf-states1..3` and `perf-states-sram1..3` |
| `afr-perf-states`, `cs-perf-states` | Yes | Both present (`dies = 1`, `count = 14`) |
| Fuse addresses + power model in `calc_power_t600x()` | **Missing** | Fuse bases/bitfields and G17 coefficients are unknown for `t6050` |
| Core count / mask registers (`0xe01500`..`0xe01508` on t602x) | **Verified (G14X offsets)** | Active 32-core mask at `0x2300e01500..08` (`0xfdef6fdb, 0x000000f6, 0x00000000`, popcount 32) |
| `os_firmware` (`apple,firmware-abi`) + `rust_fill_gpu_initdata()` | **Missing** | `m1n1-t6050/src/firmware.h` stops at `V15_6`; `rust/src/gpu/initdata.rs` only covers G13/G14 ABIs |
| `dart`-like IOMMU for `gfx-asc` | Different | `mapper-gfx-asc` (`iommu-mapper,gfx`) + `/arm-io/sapt` instead of a standard DART |

## Why rendering is out of reach right now

1. **Unknown G17 firmware ABI (`InitData`, channels, microsequences):** Asahi's `drm/asahi` does not execute shaders itself — it talks to Apple's proprietary RTKit firmware (`GFX` / `GFX1`) via versioned shared-memory structs (`InitData`, `Channels`, command buffers). That ABI changes on every major macOS / GPU generation and can only be reverse-engineered from live macOS `AGXG17X` MMIO/shared-memory traces under the m1n1 hypervisor.
2. **m1n1 hypervisor is not yet working on t6050:** booting macOS under m1n1 HV currently fails on t6050 (`work/README.md`), blocking live tracing of `AGXG17X` startup and command submission.
3. **Dual ASC architecture (`gfx-asc` + `gfx1-asc`) + `sapt`:** G17 introduces a second GFX ASC coprocessor and new address-space / TTBAT properties (`agx-address-space-mgmt-mode = 1`, `ttbat-phys-addr-base`).
4. **Userspace (Mesa / shader compiler):** even after a kernel DRM/KMS driver submits jobs to the G17 firmware, OpenGL/Vulkan requires Mesa (`agx` Gallium + `asahi` Vulkan + NAK/AGX compiler) support for G17 ISA changes.

## Roadmap

1. **Hardware probe (done):** `gpu-probe` + `gpu-power-probe` verified PMGR group 3 (`0x167`/`0x168`/`0x16a`) power-on/off and `gfx-asc`/`gfx1-asc` `CPU_CONTROL`/`CPU_STATUS`/mailbox at `+0x8000`.
2. **Reserve GPU/ASC memory in m1n1 (`kboot_gpu.c`, done):** `dt_set_gpu_t6050()` active in `m1n1-t6050/src/kboot_gpu.c` (including `u64` `n-entries` for `sapt`) reserving `gfx-asc`/`gfx1-asc` `segment-ranges`, `gfx-handoff`, `gfx-shared-region`, `gfx-shared-l2-region`, `gpu-region`, and `sapt` (`pmgr3` nodes active in `t6050-j714c.dts`).
3. **Minimal `gfx-asc` / `gfx1-asc` RTKit & `sgx` ID probe (done):** `gpu-rtkit-probe` + `gpu-power-probe --sgx` verified RTKit v12 `HELLO`/`EPMAP` (`[0, 1, 32, 33]`) on both `gfx-asc` and `gfx1-asc`, `IORVBAR` addresses, and G17 `sgx` ID / 32-core mask registers (`0x2300e01500..08`).
4. **Stage 4 — `START_EP` (`1`/`32`/`33`), UAT/MMU, & G17 `InitData`/dual-ASC Phase 1 `INIT` (done):** `START_EP(1, 32, 33)`, clean RTKit shutdown (`AP_PWR_STATE 0x10` / `IOP_PWR_STATE 0x0`), carveout zero state (`gpu-uat-probe`), UAT/SAPT/MMU MMIO (`gpu-mmu-probe`), the 16+16 page dual-ASC split of `gfx-shared-region` + auto-linked `L1[2]` (`0x108fff24000`), and bidirectional `mlock`-pinned Linux RAM translation via UAT are hardware-verified. In `gpu-init-probe` v11 (`IMG_2893`, 60 isolated 16 MiB `io_mappings` windows via `L2[1..30]`), **both `GFX` and `GFX1` completed Phase 1 of `ep 0x20 INIT` with ZERO crashes (`crash=[]`)**, zero MMU/SAPT faults, unwritten `0xef` crashlogs, `CPU_STS=0x6e`, `FWSTS_GFX`/`FWSTS_GFX1 +0x0=0x100000000` / `+0x10=0x100000001`, 89 `IOMAP_DUMMY` writes across slots 0/11/20/31 and 11 `IOMAP_SINK` writes across slots 17/20 (`HWDATA_2 +0x0=0x1`, `EXTRA_B0_GFX +0xc910/+0xc920`), and both sent the `ep=32 (type=0x9): 0x0009000000000000` init barrier notification.
5. **Stage 5 — Phase 2 barrier ack, live channels (`DevCtrl` / `FWLog`), & real MMIO blocks (in progress):** In `gpu-init-probe` v12 (`IMG_2897`), both `GFX` and `GFX1` accepted `0x0089000000000000` on `ep 0x21` after their `ep=32 type=0x9` barrier messages with ZERO crashes (`crash=[]`), `CPU_STS=0x6e`, zero MMU/SAPT faults, and `GFX1` wrote `HWD_GFX1_481 + 0x10 = 0x4` (`53/60` unchanged subregions). In `gpu-init-probe` v13 (`IMG_2899`), ringing `0x0084000000000011` on `ep 0x21` also completed with zero crashes (`crash=[]`) and `CPU_STS=0x6e`, with `DevCtrl CH1A0: GFX(r=0, w=1) GFX1(r=0, w=1)` because G17 TX/DevCtrl descriptors in `regionB` use a 32-byte 4-pointer format (`state+0x00`, `state+0x10`, `state+0x20`, `ring`) at `+0x020..+0x19f` (12 TX queues) and `+0x1a0..+0x1bf` (`DevCtrl`), while RX channels at `+0x1c0..+0x1ff` stay 16-byte `(state, ring)` pairs. In `gpu-init-probe` v14 (`IMG_2901`), switching `populate_reg_b_ptrs()` to the 32-byte 4-pointer layout caused **`GFX` to cleanly dequeue and execute `DC_Init` (`0x15`)**: `DevCtrl CH1A0: GFX(r=1, m=1, w=1)` (`CH1A0_STATE_GFX +0x0=0x1, +0x10=0x1`), zero crashes (`rx=2 crash=[]`), zero `MMU_FSTS`/`SAPT_ERR`, unwritten `0xef` crashlogs, `CPU_STS=0x6e`, while `GFX1` stayed at `(r=0, m=0, w=1)`. In `gpu-init-probe` v15 (`IMG_2902`), sequential submission (`GFX` `0x15` → wait `gfx_r=1` → `GFX1` `0x2a` + dual `ep 0x21` doorbell to `GFX1` then `GFX`) with `regionC +0x6a = 3` completed cleanly (`GFX(r=1, m=1, w=1)`, `GFX1(r=0, m=0, w=1)`, zero crashes, quiet RX channels). In `gpu-init-probe` v16 (`IMG_2905`), enabling `SUB200_GFX` / `SUB200_GFX1` (`+0x00 = 0x7ff`, `+0x04 = 1`) also ran with zero crashes (`rx=2 crash=[]`, both `CPU_STS=0x6e`, zero `MMU_FSTS`/`SAPT_ERR`, unwritten `0xef` crashlogs, `GFX(r=1, m=1, w=1)`, `GFX1(r=0, m=0, w=1)`). Verified `t6050` physical MMIO windows for key `io_mappings` slots: slot `17` = `0x2300000000` (size `0x21500`), slot `31` = `0x2300d04000` (size `0x8000`), slot `36` = `0x2300d40000` (size `0x4000`), slot `40` = `0x2300e00000` (size `0x4000`), and slot `50` = `0x2300d24000` (SAPT, size `0x100`). In `gpu-init-probe` v17 (`IMG_2906`), **`GFX` cleanly dequeued and executed BOTH `DC_Init` (`0x15`) AND the `0x3c` companion `DevCtrl` command in slot 1** (`DevCtrl CH1A0: GFX(r=2, m=2, w=2)` `CH1A0_STATE_GFX +0x0=0x2, +0x10=0x2`), writing **`EXTRA_B0_GFX + 0xe718 = 0x1`** right next to the inter-ASC sync block (`+0xe71c/+0xe720`). In `gpu-init-probe` v18 (`IMG_2907`), post-`0x3c` `GFX1` doorbell + `0x0087000000000010` kick completed with zero crashes (`rx=2 crash=[]`, both `CPU_STS=0x6e`, `GFX(r=2, m=2, w=2)`, `GFX1(r=0, m=0, w=1)`). In `gpu-init-probe` v19 (`IMG_2909`, RAM shadow of live `sgx` ID + 32-core mask in slots `31`/`40`), **`IOMAP_DUMMY` writes increased from `89` to `90` (`slot 36`: `33` → `34`)**, confirming the firmware read the real core-mask/`sgx` ID data and reacted in `slot 36` (`0x2300d40000`), with concrete register offsets/values visible across all 11 touched slots (`s0+0x630=0x800000`, `s11+0x250=0x20000000000000`, `s20+0x0=0x1010100000000`, `s31+0x2020=0x1000000001`, `s36+0x0=0x100000000`, `s40+0x1780=0xfe60`, `s46+0x80=0x1f001f`, `s58+0x80=0x1f001f`, `s17+hi+0xa0=0x30000000e60054`, `s20+hi+0x0=0x1010100000000`, `s23+hi+0x0=0x1`, `s24+hi+0x0=0x1`). Running `--real-mmio` without rebooting (`IMG_2910`) hit `EPMAP failed/timeout (init_STS=0x6e, msgs=0)` because `t6050` ASCs only cold-boot once per Linux boot; `gpu-init-probe` v20 adds a warm-ASC guard + `mmio=` mode tag in Step 4 and short wrapper `kernel/rootfs/bin/gp-mmio` (`j gp-mmio`). In `gpu-init-probe` v20 cold-boot `j gp-mmio` (`IMG_2911`, `mmio=REAL(31,40)`), **real `sgx` hardware MMIO slots `31` (`0x2300d04000`, 2 pages) and `40` (`0x2300e00000`, 1 page) were mapped via `PTE_FW_MMIO` (`0x00c0000000000747`) and accessed live with ZERO crashes (`rx=2 crash=[]`)**, both `CPU_STS=0x6e`, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d` (no fault), unwritten `0xef` crashlogs, `DevCtrl CH1A0: GFX(r=2, m=2, w=2) GFX1(r=0, m=0, w=1)`, `EXTRA_B0_GFX +0xe718=0x1`, and `IOMAP_DUMMY` dropped cleanly from `90` (`IMG_2909` RAM shadow) to `86` (`slots={0:1, 11:2, 20:2, 36:34, 46:24, 58:23}` — confirming slots `31`/`40` went to real hardware while `slot 36` stayed at `34` writes). `gpu-init-probe` v21 expands `--real-mmio` (`j gp-mmio`) to map all four active `sgx` MMIO slots `17, 31, 36, 40` (`0x2300000000` 9 pages, `0x2300d04000` 2 pages, `0x2300d40000` 1 page, `0x2300e00000` 1 page) and adds `--mmio-slots` for per-slot bisection. In `gpu-init-probe` v21 cold-boot `j gp-mmio` (`IMG_2914`, `mmio=REAL(17,31,36,40)`), **all 4 active `sgx` windows passed with ZERO crashes (`rx=2 crash=[]`)**, both `CPU_STS=0x6e`, `MMU_FSTS=0`, `MMU_FADR=0`, `SAPT_ERR=0x0000010d` (no fault), unwritten `0xef` crashlogs, `DevCtrl CH1A0: GFX(r=2, m=2, w=2) GFX1(r=0, m=0, w=1)`, `EXTRA_B0_GFX +0xe718=0x1`, `IOMAP_DUMMY` dropped cleanly from `86` to `52` (`86 - 34 = 52`, `slots={0:1, 11:2, 20:2, 46:24, 58:23}`), and `IOMAP_SINK` dropped cleanly from `11` to `4` (`11 - 7 = 4`, `slots={20:2, 23:1, 24:1}`), confirming all writes to slots `17` and `36` hit real hardware with zero out-of-range accesses past page 8. `gpu-init-probe` v22 expands `--real-mmio` (`j gp-mmio`) to all 13 static `sgx`/`sapt` MMIO slots (`17, 31, 33, 34, 36, 37, 38, 39, 40, 42, 48, 50, 53`, 32 real hardware pages with `pa_off` support for `slot 53` `0x2300023d00`) and replaces the unused `0x87` kick on `GFX1` with G17 `ep 0x21` messages `0x0086000000000000` and `0x0083000000000011`. In `gpu-init-probe` v22 cold-boot `j gp-mmio` (`IMG_2915`/`IMG_2916`, `mmio=REAL(13 sgx)`), **all 13 static `sgx`/`sapt` MMIO slots (`32` real hardware pages) passed cleanly through `INIT`, `BARRIER_ACK`, `DC_Init` (`0x15`/`0x2a`/`0x3c`), and `post-0x3c ring`** with zero `MMU_FSTS`/`SAPT_ERR` faults, zero crashes on `GFX` (`CPU_STS=0x6e`, `DevCtrl CH1A0: GFX(r=2, m=2, w=2)`, `EXTRA_B0_GFX +0xe718=0x1`, unwritten `0xef` crashlog), `IOMAP_DUMMY=52` (`slots={0:1, 11:2, 20:2, 46:24, 58:23}`), and `IOMAP_SINK=4` (`slots={20:2, 23:1, 24:1}`); on `GFX1`, `ep 0x21` `0x0086000000000000` woke `GFX1` `task=2` (`CLHE v771`, `PC=0xfffffc000002b29c`, `ESR=0xfffffc0096000004`, `FAR=0x4ad0`, `x0=0x0`, `x1=0x86000000000000`), confirming `0x86` encodes a 44-bit FWVA in bits `[43:0]` like `0x81 INIT` (and crashed on NULL before `0x0083000000000011` ran). `gpu-init-probe` v23 (`656` pages / `10.25 MiB`) adds a 256 KiB UAT-mapped `BUF_86` region, sends `0x0083000000000011` before `(0x86 << 48) | (BUF_86_FWVA & ((1 << 44) - 1))` + a `post-0x86` `0x84` doorbell on `GFX1` (with `--no-kick-86` opt-out). In `gpu-init-probe` v23 cold-boot `j gp-mmio` (`IMG_2917`/`IMG_2918`, `mmio=REAL(13 sgx)`), all 13 static `sgx`/`sapt` MMIO slots remained clean (`MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, `GFX(r=2,m=2,w=2)` zero crashes, `IOMAP_DUMMY=52`, `IOMAP_SINK=4`, `53/61` unchanged subregions), `GFX1` accepted `0x0083000000000011` with zero crashes (`gfx1_r=0`, confirming `0x83|0x11` is not `GFX1` `DevCtrl`), and `(0x86 << 48) | BUF_86_FWVA` (`0x00860c2000978000`) hit the exact same `GFX1` `CLHE v771` Data Abort (`FAR=0x4ad0`, `x0=0x0`, `BUF_86` untouched), proving `x0=0` originates from NULL `INIT_GFX1 + 0xb0` (whereas `INIT_GFX + 0xb0 = EXTRA_B0_GFX` is populated). `gpu-init-probe` v24 (`664` pages / `10.38 MiB`) begins **Stage 6** on `GFX` by removing the `GFX1` `0x83`/`0x86` probes, allocating an 8-page (128 KiB) `CMDQ_CL` region (`CommandQueueInfo` + pointers + ring + job_list + gpu_buf + gpu_context), enqueuing a Compute `RunCmdQueueMsg` on `GFX` `CL_0` (`CH_RING_GFX` slot 2) with `0x0083000000000002`, and testing `0x86(BUF_86)` on `GFX` afterwards (opt-out flags `--no-tx-cl`, `--no-kick-86`). In `gpu-init-probe` v24 cold-boot `j gp-mmio` (`IMG_2921`/`IMG_2922`, `mmio=REAL(13 sgx)`), **BOTH `GFX` (`r=2, m=2, w=2`) AND `GFX1` (`r=1, m=1, w=1`) AND `CL0` (`r=1, m=1, w=1`) AND all 13 static `sgx`/`sapt` MMIO slots completed with ZERO crashes (`rx=2 crash=[]`)**, both `CPU_STS=0x6e`, `MMU_FSTS=0`, `MMU_FADR=0`, `SAPT_ERR=0x0000010d`, unwritten `0xef` crashlogs, `EXTRA_B0_GFX +0xe71c=1` (completing the inter-ASC sync flag), `REG_B_GFX +0x32c=1 / +0x344=0xabcdabcd`, `HWD_GFX1_481 +0x30/+0x78/+0x122e0=1`, `IOMAP_DUMMY=53` (`+1` write in slot 20), and `IOMAP_SINK=5` (`51/62` unchanged subregions). `gpu-init-probe` v25 orders `GFX 0x86(BUF_86)` BEFORE `TX CL_0` (logging `gfx1_r`, `e71c`, `rb344` right before `TX CL_0`) and populates `CMDQ_CL` (`CommandQueuePointers` `cpu_wptr=1`/`rb_size=0x100`, `GPUContextData`, `EventControl`, `WorkCommandCP`, and a minimal 20-byte `MicroSequence` `Write32Cmd(CMDQ_CL + 0x1C800, 0x1337C0DE)` + `EndCmd`) to submit `head=1` on `CL_0`. In `gpu-init-probe` v25 cold-boot `j gp-mmio` (`IMG_2923`/`IMG_2924`, `mmio=REAL(13 sgx)`), `gfx1_r=0, e71c=0, rb344=0x0` after `GFX 0x86(BUF_86)` proved `0x86` was a no-op and **`TX CL_0` (`0x0083000000000002`) alone woke `GFX1` (`GFX1(r=1,m=1,w=1)`), set `EXTRA_B0_GFX +0xe71c=1`, wrote `REG_B_GFX +0x32c=1 / +0x344=0xabcdabcd`, updated `HWD_GFX1_481 +0x30/+0x78/+0x122e0=1`, and executed `CL0(r=1,m=1,w=1)`** with zero crashes (`rx=2 crash=[]`, both `CPU_STS=0x6e`, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, `IOMAP_DUMMY=53`, `IOMAP_SINK=5`), while `CMDQ_CL` remained untouched. `gpu-init-probe` v26 moves `GFX 0x86` behind opt-in `--kick-86` and sequentially probes up to 4 `TX CL_0` ring slots (`s0` packed `t=2`, `s1` post-wake `t=2`, `s2` 8B-aligned `t=2`, `s3` 8B-aligned `t=0`), stopping immediately if `CMDQ_CL` changes. In `gpu-init-probe` v26 cold-boot `j gp-mmio` (`IMG_2925`/`IMG_2926`, `mmio=REAL(13 sgx)`), `s0`/`s1` (`addr@+0x04`) left `CMDQ_CL` untouched (`cl0_r=2`), while **`s2` (`align8 t=2` with 8B-aligned `cmdqueue_addr` at `+0x08`) entered the G17 Compute dispatcher (`CL0(r=2,m=3,w=3)`, `FWSTS_GFX +0x8=0x100000000`)**, hitting `CLHE v771` (`PC=0xfffffc0000013b30`, `FAR=0x0`, `Ccst[task=2]: 0x13b30 <- 0x271d4 <- 0x29c14 <- 0x24e30 <- 0x2be88`) with zero `MMU_FSTS`/`SAPT_ERR` faults and `GFX1` crash-free (`unwritten 0xef`), confirming G17 `CommandQueueInfo` shifts the priority/mask/context fields by `-8` bytes (`+0x30` mask, `+0x98` `gpu_context_addr`). `gpu-init-probe` v27 updates `CMDQ_CL` Page 0 to the G17 `-8B` layout (`+0x24=-1`, `+0x30` mask, `+0x98` `gpu_context_addr` + `+0xa0/+0xa8` fallbacks), narrows `TX CL_0` to 3 slots (`s0 wake t=2`, `s1 align8 t=2`, `s2 align8 t=0`), and prints `x8..x11` in `parse_clhe_crashlog()`. In `gpu-init-probe` v27 cold-boot `j gp-mmio` (`IMG_2927`/`IMG_2928`, `mmio=REAL(13 sgx)`), the new `x8..x11` crash register dump (`x8=CH_STATE_GFX[CL_0]`, `x9=REG_B_GFX`, `x10=CH_RING_GFX[CL_0]+0x30`, `x11=2`, `x5=2`, and `x3=0x9c->0x0` between `v26` and `v27`) proved the G17 TX ring entry stride is **`0x18` (24 bytes)** rather than `0x40`, with the queue pointer at `+0x00`, `type=2` at `+0x10`, and `u16` flags at `+0x16` (explaining why slot 2 read `0` at `+0x30` -> `x0=0` and `FAR=0`). `gpu-init-probe` v28 sets `TX_RING_STRIDE = 0x18` and writes 24-byte `RunCmdQueueMsg` entries (`cmdq_va` at `+0x00`, `head=1` at `+0x08`, `ev=0` at `+0x0c`, `type=2` at `+0x10`, `new=1` at `+0x14`) directly into `CL_0` slots 0/1. In `gpu-init-probe` v28 cold-boot `j gp-mmio` (`IMG_2929`/`IMG_2930`, `mmio=REAL(13 sgx)`), `TX CL_0` slot 0 immediately dispatched `CMDQ_CL` on the very first slot (`x10 = CH_RING_GFX[CL_0]+0x00`, `x11 = 0x2`, `CL0(r=0,m=1,w=1)`) while `GFX1` cleanly completed `DC_Init` (`r=1,m=1,w=1`, `HWD_GFX1_481 chg=3`, `EXTRA_B0_GFX +0xe718=0x100000001`, `REG_B_GFX +0x340=0xabcdabcd00000000`, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`), and `GFX` `Crg8` (`PC=0xfffffc0000013b30`, `ESR=0x96000004`, **`FAR=0x1`**, `x0=0x1`, `x1=0x1`, `x3=0x0`, `x5=0x2`) proved the exact 24-byte (`0x18`) G17 `TX` ring entry layout: `+0x00..+0x07` (`u32, u32`), **`+0x08` (`u64` pointer loaded into `x0`)**, **`+0x10` (`u32` type `2` loaded into `x5`)**, `+0x14` (`u16` `new=1`), and `+0x16` (`u16` loaded into `x3`). `gpu-init-probe` v29 places `va["CMDQ_CL"]` at `+0x08` (`2` at `+0x10`, `1` at `+0x14`) across three progressive slots (`s0`/`s1`/`s2`) and adds a compact `CMDQ_CL` summary (`chg` + `magic@+0x1c800`) to Section 6. In `gpu-init-probe` v29 cold-boot `j gp-mmio` (`IMG_2931`/`IMG_2932`, `mmio=REAL(13 sgx)`), **`GFX` passed `PC=0xfffffc0000013b30` and actually read `CMDQ_CL` Page 0 (`CommandQueueInfo`)**, advancing through `0x13b30..0x13b88` (`LR=0xfffffc0000013b8c`) into the cache-maintenance helper **`PC=0xfffffc0000048370`** (`x4=0x40`, `x0=x9=0xfffffc28009c6100`, `x1=0x1f00`, `x8=0xfffffc28009c8000`) and hitting `ESR=0x96000146` (CM=1 Level 2 Translation Fault) at **`FAR=0xfffffc28009c6100`**, while `GFX1` remained crash-free (`unwritten 0xef`), `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, and all 13 static `sgx`/`sapt` MMIO slots stayed clean. This proved two things on hardware: (1) G17 firmware reads `CMDQ_CL` via the `+32 GiB` (`1 << 35`, `SHARED_L2[1024..2047]`) UAT alias window for cache maintenance (`0xfffffc28009c6100 = (CMDQ_CL | (1 << 35)) + 0x6100`), and (2) `CommandQueueInfo` spans 32 KiB (`Pages 0..1`, `+0x6100..+0x7fff`). `gpu-init-probe` v30 mirrors `SHARED_L2[0..30]` into `SHARED_L2[1024..1054]` (mapped and cleaned up symmetrically) and expands `CMDQ_CL` to 9 pages (`665` RAM pages total) so `CommandQueueInfo` occupies `Pages 0..1` (`+0x0000..+0x7fff`) while `CommandQueuePointers`..`MicroSequence` sit cleanly at `Pages 2..8` (`+0x8000..+0x23fff`). In `gpu-init-probe` v30 cold-boot `j gp-mmio` (`IMG_2933`/`IMG_2934`, `mmio=REAL(13 sgx)`), **`SHARED_L2[1024..1054]` completely cleared the L2 fault (`SHARED_L2 nz=62 chg=62`), `GFX` made its first-ever firmware writes into `CMDQ_CL` (`chg=2 | +0x18=0x1009d4000, +0x8030=0x1`, setting `CommandQueueInfo +0x1c=1` and `CommandQueuePointers +0x30=1`), dequeued `rb[0]`, and entered `WorkCommandCP`** (`Ccst[task=2]: 0x48370 <- 0x12ad4 <- 0x13c10 <- 0x271d4 <- 0x29c14 <- 0x24e30`) while `GFX1` remained crash-free (`unwritten 0xef`), `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, and all 13 `sgx`/`sapt` MMIO slots stayed clean; `Crg8` (`PC=0xfffffc0000048370`, `LR=0xfffffc0000012ad8`, `ESR=0x96000144`, `FAR=0x9d900000000000`, `x1=0xc8`) proved that G17 `CommandQueueInfo +0x18/+0x1c` holds `u32` fields (no 4th pointer) and G17 `WorkCommandCP` reads 8-byte-aligned `event_control_addr` (size `0xc8`) at **`+0x010`** rather than `+0x014`. `gpu-init-probe` v31 clears `CommandQueueInfo +0x18` and moves `WorkCommandCP` `event_control_addr` to `+0x010` (`+0x004` = `u32(1)`). In `gpu-init-probe` v31 cold-boot `j gp-mmio` (`IMG_2935`/`IMG_2936`, `mmio=REAL(13 sgx)`), **`GFX` cleanly completed the `Notifier` cache invalidation (`0x12ad4 -> 0x48370`)**, wrote clean `CMDQ_CL` updates (`+0x18=0x100000000`, `+0x8030=0x1`), and advanced to `0x12c10 -> 0x193ac` with `x0=0x2` (Compute pipe), `x1=0xfffffc20009d0000` (`Page 4` `NotifierList`/`JobList` via `CommandQueueInfo + 0x10`), `x2=0xfffffc20009d9000` (`Notifier`), and `x3=0x0`, hitting a null circular `ListHead` read (`x8=0x0`, `FAR=0x8`, `ESR=0x96000004`) while `GFX1` stayed crash-free (`unwritten 0xef`), `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, and all 13 `sgx`/`sapt` MMIO slots remained clean. `gpu-init-probe` v32 initializes `CMDQ_CL` `Page 4` (`+0x10000`) as a self-linked empty circular `ListHead` (`next=prev=Page 4`) and expands `CMDQ_CL` console change samples to 5 offsets. In `gpu-init-probe` v32 cold-boot `j gp-mmio` (`IMG_2937`/`IMG_2938`, `mmio=REAL(13 sgx)`), `GFX` passed `PC=0xfffffc00000193ac` and advanced `+0x24` bytes to **`PC=0xfffffc00000193d0`** (`LR=0x12c14`, `ESR=0x96000004`, `FAR=0x8`, `x8=0x0`, `x9=0x0`, **`x10=0xff630000`**, `x11=0x1`), while `CMDQ_CL` stayed clean (`+0x18=0x100000000`, `+0x8030=0x1`), `GFX1` crash-free (`unwritten 0xef`), `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, and all 13 `sgx`/`sapt` MMIO slots remained clean; `x10 = (0 - 0x009d0000) & 0xffffffff` proved `Page 4` `+0x00` was dereferenced as a pointer to a sub-struct whose `+0x08` holds a `u32` counter, and `+0x10/+0x18` on `Page 4` were still zero (`x8=x9=0`). `gpu-init-probe` v33 populates `Page 4` `+0x00/+0x08/+0x10/+0x18` with four distinct clean zeroed sub-struct targets (`+0x10100..+0x10400`). In `gpu-init-probe` v33 cold-boot `j gp-mmio` (`IMG_2939`/`IMG_2940`, `mmio=REAL(13 sgx)`), `GFX` passed `PC=0xfffffc00000193ac` and stopped 1 instruction later at **`PC=0xfffffc00000193b0`** (`FAR=0x0`, `x8=0x0`, `x9=0xfffffc20009d9100`, `x10=0x1`, `CMDQ_CL +0x18=0x100000000, +0x8030=0x1`, `GFX1` crash-free, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, all 13 `sgx`/`sapt` MMIO slots clean). Together with v31 (`0x193ac, FAR=0x8`) and v32 (`0x193d0, FAR=0x8, x10=0xff630000`), this completed the exact 2-level pointer chain in `0x193ac..0x193b0`: `Page 4 +0x00 -> pA`, `pA +0x08 -> pB`, `*(u32*)(pB +0x00)`. `gpu-init-probe` v34 wires `pA` (`+0x10100`) `+0x08 -> pB` (`+0x10200`, clean zeroed `u32` at `+0x00`) and populates `pA +0x10/+0x18` and `Page 4 +0x08/+0x10/+0x18` with clean zeroed targets (`+0x10300..+0x10700`). In `gpu-init-probe` v34 cold-boot `j gp-mmio` (`IMG_2941`/`IMG_2942`, `mmio=REAL(13 sgx)`), `GFX` hit the exact same **`PC=0xfffffc00000193b0` (`FAR=0x0`, `x8=0x0`)** even though `pA +0x08` was populated (and unlike v32 where `Page 4 +0x08` was non-zero), proving mathematically that `0x193a8` reads **`Page 4 +0x08` (`pC`)** rather than `Page 4 +0x00` (`pA`), and `0x193ac` reads **`pC +0x08`** (`pB_clean`), while `CMDQ_CL`, `GFX1`, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, and all 13 `sgx`/`sapt` MMIO slots remained clean. `gpu-init-probe` v35 wires `pC` (`+0x10300`) `+0x08 -> pB_clean` (`+0x10800`, clean zeroed `u32` at `+0x00`) and `pC +0x10/+0x18 -> +0x10900/+0x10a00`. In `gpu-init-probe` v35 cold-boot `j gp-mmio` (`IMG_2943`/`IMG_2944`, `mmio=REAL(13 sgx)`), **BOTH `GFX` and `GFX1` completed the full `CL_0` Compute queue submission with ZERO crashes (`rx=2 crash=[]`, both crashlogs `unwritten (0xef fill)`, both `CPU_STS=0x6e`, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, all 13 `sgx`/`sapt` MMIO slots clean, `50/62` unchanged subregions)**: `DevCtrl CH1A0: GFX(r=2, m=2, w=2) GFX1(r=1, m=1, w=1) CL0(r=1, m=1, w=1)`, `CH_STATE_GFX +0x400=0x1/+0x410=0x1`, and **`CMDQ_CL` updated with 8 firmware writes (`chg=8`)** including `CommandQueueInfo +0x1c=1`, `CommandQueuePointers.gpu_rptr=1` (`+0x8000=0x1`) and `+0x8030=0x1`, `Page 4 +0x00=0xfffffc20009d9000` (`Notifier`), and `pA +0xa0=0xfffffc20009d9098` (`Notifier + 0x98`), while `magic@+0x20800` remained `0` (so `MicroSequence` did not execute yet). `gpu-init-probe` v36 raises the `CMDQ_CL` console change limit from `5` to `16`, prints all `s0` changes (`after s0: chg=... magic=...`), and if `magic@+0x20800` is still `0`, follows up with `s1` (`head=1` kick) and `s2` (`rb[1]` `tag=2` `WorkCommand` at `CMDQ_CL + 0x1D000`). In `gpu-init-probe` v36 cold-boot `j gp-mmio` (`IMG_2945`/`IMG_2947`/`IMG_2950`, `mmio=REAL(13 sgx)`), **all 3 slots (`CL0(r=3,m=3,w=3)`) completed with ZERO crashes (`rx=2 crash=[]`, both crashlogs `unwritten 0xef`, `CPU_STS=0x6e`, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`, all 13 `sgx`/`sapt` MMIO slots clean)**, and revealed all 8 `CMDQ_CL` writes from `s0` (`tag=3`): `CommandQueueInfo +0x1c=1`, `gpu_rptr=1` (`+0x8000`), `+0x8030=1`, `Page 4 +0x00=Notifier`, `pA +0xa0=Notifier+0x98`, `Notifier +0x94=1`, `Notifier +0x98=pA`, and `Notifier +0xa0=Page 4`; `s1` made no additional writes, and `s2` (`tag=2`) cleanly bumped `CommandQueueInfo +0x1c=2`, `gpu_rptr=2`, and `+0x8030=2` without launching `MicroSequence`. `gpu-init-probe` v37 sequentially probes `CL_PROBE_TAGS = (0, 1, 4, 5, 6, 7)` on `CL_0` (`write_work_cmd_slot()` + compact wrapped console diff lines) to identify which `WorkCommand` tag executes `WorkCommandCP` / `MicroSequence`. In `gpu-init-probe` v37 cold-boot `j gp-mmio` (2026-12-04, `mmio=REAL(13 sgx)`), `tag=0` (`s0`) completed cleanly with the same 8 `CMDQ_CL` writes as `tag=3` in v36 (`cl0_r=1`, `rptr=1`, `magic=0`), showing those writes are generic queue bookkeeping, while **`tag=1` (`s1`, `WorkCommand` at `CMDQ_CL + 0x1C800`) crashed `GFX`** (`CPU_STS=0x6c`, `CL0(r=1, m=2, w=2)`, `GFX1` clean, `MMU_FSTS=0`, `SAPT_ERR=0x0000010d`) in the cache-maintenance helper `PC=0xfffffc0000048370` called from a new site **`LR=0xfffffc0000012b7c`** (`Ccst: 0x48370 <- 0x12b78 <- 0x13c10 <- 0x271d4`) with `x0=0`, `x1=0xc8`, `x19=` the slot-1 `WorkCommand`, `x20=CMDQ_CL`, `x22=wc+0x8ce`: the tag at `+0x000` selects a different handler, which loads another `0xc8`-byte object pointer (not `+0x010`) from the command, and the `tag=1` command extends past `0x800`. Tags `4..7` were not reached. `gpu-init-probe` v38 copies the `GFX` firmware image (VA `0xfffffc0000000000`, up to 2 MiB, via its private TTBR1; code starts at PA `0x10001180000`) to `/root/gfx-fw.bin` before `INIT` for offline disassembly of `0x12b78`/`0x13c10`, and reorders `CL_PROBE_TAGS = (0, 4, 5, 6, 7, 1)`.
6. **Kernel `drm/asahi` G17 backend + Mesa G17 support.**

## First compute (2026-12-06)

A 64-float add ran on the GPU from Linux user space. All 64 result words matched, with no MMU faults and no GPU fault. This was the first successful compute run. It took about 0.09 s from kick to completion.

### How

- **Firmware backend.** We used the G17G (M5) drm-shim firmware backend of
  [Gravity Linux](https://github.com/ADevWithAnIdea/m1n1) (branch `PUBLIC_m5_drm_shim_27.3`, GPL-2.0), unmodified, and added a local G17X layer on top.
  The firmware and the GPU are driven from a user-space process over an m1n1-style proxy on the
  running Linux kernel. There is no kernel driver yet.
- **Firmware.** The GFX firmware is the one iBoot loads from the macOS 27.3 (26C5035r) system the machine boots from.
  - Both GFX ASCs (`gfx-asc`, `gfx1-asc`) are started.
  - They complete the RTKit management handshake.
  - They acknowledge INITDATA.
- **Reference.** The G17X differences come from comparing Gravity's G17G graph with a dtrace capture of the same job
  under macOS 27.3. Only offsets and constants were taken from it; no Apple code, firmware or captured data
  is in this repository.

### What differs on G17X (M5 Max, 4 clusters) from Gravity's G17G path

1. **Scratch area.** The six scratch-relative registers of the first-compute register program
   (`0x10229`, `0x140A8`, `0x10099`, `0x10091`, `0x0A5C1`, `0x0A5C9`) use offsets about 4× larger: the
   per-cluster arrays scale with the cluster count. The scratch window grows from 8 to 32 pages.
2. **Work-item tail.** The final support structure of the selector-3 work item sits 6 bytes earlier:
   - the shared-control pointer is at `+0xFAC`;
   - `0x03000001` is at `+0xFB4`;
   - `3` is at `+0xFB8`;
   - `0xD9` and `0x01` are at `+0xFBF` and `+0xFC0`;
   - the zero-page pointer is at `+0xFC5`;
   - `2` is at `+0xFCD`;
   - the u16 `0x20` is at `+0xFD4`.
3. **Shared-control object.** It also has the G17X layout: the size field is 4× larger (`0x200000`), there are
   `0x5800`/`0xB`/`0x800` fields, and the client and firmware state pointers have moved.
4. **INITDATA.** Two fixes were needed:
   - The host-mode flag at `HWDATA_0 + 0x2730` must be 0. Otherwise the firmware skips programming the KSM slot,
     and the job never reaches the hardware.
   - Two firmware objects must not overlap the pages Gravity uses for its dispatch records.
5. **Initial register-list length.** It is encoded in the queue context (`+0x350`, bits `[49:43]`) and is 37.
   The first 37 register writes must therefore already form a complete program: `0x0A731` stays 0 there.
   With the list cut short, CDM paused before issuing threads to the shader cores.
6. **CPU cache.** User-space writes to the shared memory pool must be cleaned to the point of coherency
   (`dc civac` from EL0) before the kick.

### Next

- Run longer jobs and several dispatches.
- Read the per-submission values (register `0x14028`, the work-item status fields) the way the macOS driver
  computes them.
- Then a kernel driver, render and Vulkan.

## Kernel driver `agx_g17x` (2026-12-07)

Compute now runs through our own kernel driver, `work/agx-driver/`, without the m1n1 proxy or Python. It is
an out-of-tree DRM driver with the upstream `asahi` UAPI on a render node. See
[`work/agx-driver/README.md`](../../work/agx-driver/README.md).

Device results:
- **GEM and VMs (run 3).** `agx_vm_test` passes 43 checks of create, mmap, bind, partial unbind and replace.
  200 create/bind/destroy cycles leak no memory.
- **Compute (run 5).** `agx_compute_test` submits 4200 add works (64 floats each, new inputs each time).
  All 4200 outputs are bit-exact. The firmware queue is recreated 33 times along the way. Each work takes
  about 1 ms, and the transport setup at queue creation takes 5 ms.
- **An empty queue works on G17X.** The first work can go straight to an empty transport. Gravity's
  first-work graph is not needed.

Still open:
- the zero pages of Gravity's user-range layout are bound by the test (work 0 faults at `0x10000018000`
  without them);
- submit is synchronous, with one queue per firmware boot;
- the add kernel needs the pipeline-support region that macOS sets up;
- there is no render.
