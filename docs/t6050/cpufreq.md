# CPU DVFS (`cpufreq`, `apple,t6050`)

Status: **working on all 18 cores (`apple-cpufreq` + `schedutil`)** — verified on J714c (`policy0` CPUs `0–5` `300–4380 MHz`, `policy6` CPUs `6–11` `300–4380 MHz`, `policy12` CPUs `12–17` `300–4608 MHz`), `6.49–6.62 W` idle battery draw (mostly display backlight, with all 18 cores sleeping in `idle=wfisave`).

## Clusters and MMIO bases

From ADT `/arm-io/pmgr` `reg` windows (`+0x12e8` each):

| Cluster | CPUs | Type | DVFS MMIO base | Boot state observed | OPP count (`opp-level`) |
|---|---|---|---|---|---|
| `M0` | `0`–`5` | `apple,sotra-m` | `0x210e20000` | P-state `6` (`2964 MHz`) | `1` (300 MHz) + `2..16` (1344–4380 MHz) |
| `M1` | `6`–`11` | `apple,sotra-m` | `0x211e20000` | P-state `2` (`1644 MHz`) | `1` (300 MHz) + `2..16` (1344–4380 MHz) |
| `P0` | `12`–`17` | `apple,sotra-p` | `0x212e20000` | P-state `2` (`1620 MHz`) | `1` (300 MHz) + `2..21` (1308–4608 MHz) |

Note: ADT properties `voltage-states22-sram` (`M0`), `voltage-states23-sram` (`M1`), and `voltage-states5-sram` (`P0`) store frequencies in **kHz** (32-bit Hz would overflow above 4.29 GHz). In `t6050-j714c.dts` `opp-hz` uses `/bits/ 64` in Hz (`kHz * 1000`), and per-machine voltage tables are omitted.

## Register layout and compatibility with `apple,t8112-cluster-cpufreq`

All accesses must be **single 64-bit** loads/stores:

* `+0x0020` (`APPLE_DVFS_CMD` / `CLUSTER_PSTATE`):
  * Bits `4:0`: `DESIRED1` (target P-state `opp-level`).
  * Bit `25`: `APPLE_DVFS_CMD_SET`.
  * Bit `31`: `APPLE_DVFS_CMD_BUSY`.
  * Observed idle values: `M0 = 0x400106`, `M1 = 0x400102`, `P0 = 0x400102` (bit 22 `APSC_DIS_M1=1`, bit 23 `APSC_DIS_M2=0`, bit 8=1).
* `+0x0048`: **unimplemented hole — reading hangs the bus.**
* `+0x0050` (`APPLE_DVFS_STATUS`): readable via 64-bit `readq_relaxed`, matches the `t8112` 5-bit layout `CUR_PS` (`bits 9:5`, shift 5) and `TGT_PS` (`bits 4:0`):
  * Observed at boot: `M0 = 0xc6` (`(6 << 5) | 6`, `cur=6, tgt=6`), `M1 = 0x42` (`(2 << 5) | 2`), `P0 = 0x42` (`(2 << 5) | 2`).

Because `+0x0020` and `+0x0050` match the `t8112` bit layout (`apple,t8112-cluster-cpufreq`), Linux's existing `apple-soc-cpufreq` driver drives all 3 clusters (`CONFIG_ARM_APPLE_SOC_CPUFREQ=y`). Patch `kernel/patches/cpufreq_status_readq.py` switches `APPLE_DVFS_STATUS` from 32-bit `readl_relaxed()` to 64-bit `readq_relaxed()` so it cannot hang the bus on t6050.

## Hardware-verified P-state switching (`cpufreq-test`)

Measured deterministic integer loop (`2,299,916` iterations, pinned to one core per cluster):

| Cluster (CPU) | P-state `1` (~300 MHz) | P-state `6` (M: 2964 / P: 2880 MHz) | P-state `10` (M: 3876 / P: 3828 MHz) | Speedup PS1 → PS10 |
|---|---|---|---|---|
| `M0` (`cpu0`) | `1748.3 ms` | `197.8 ms` (`8.84x`) | `141.0 ms` (`12.40x`) | `12.40x` |
| `M1` (`cpu6`) | `1751.0 ms` | `193.8 ms` (`9.03x`) | `141.0 ms` (`12.41x`) | `12.41x` |
| `P0` (`cpu12`) | `1367.1 ms` | `156.9 ms` (`8.71x`) | `109.1 ms` (`12.53x`) | `12.53x` |

Note that `P-state 1` (~300 MHz) runs roughly 9× slower than `P-state 6` and 12.5× slower than `P-state 10`, confirming that `opp-level = <1>` is the low-frequency bypass/idle state while ADT `*-sram` indices `0..N-1` map to `opp-level = <2>..<N+1>`.
