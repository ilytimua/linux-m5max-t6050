// SPDX-License-Identifier: GPL-2.0-only
/*
 * Template-free G17X (T6050) InitData builder for HWDATA and secondary +0x481 object.
 *
 * HWDATA layout shared with G17G (register/region records, common constants): Derived from Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only).
 */
#include "agx_initdata.h"
#include "agx_fmath.h"
#include "agx_initdata_chip.h"

#define HW_HEADER_ADDR_20   0x0020U
#define HW_HEADER_ADDR_28   0x0028U
#define HW_REGISTER_ARRAY   0x0640U
#define HW_REGISTER_SIZE    0x28U
#define HW_FA0              0x0FA0U
#define HW_CHIP_ID          0x0FB0U
#define HW_COUNT            0x10E0U
#define HW_MHZ              0x10E4U
#define HW_VOLT             0x1124U
#define HW_SRAM             0x1524U
#define HW_SRAM_SCALE       0x1964U
#define HW_PWR_GPU          0x19E4U
#define HW_PCT_A            0x1A24U
#define HW_PWR_CS           0x1A64U
#define HW_PCT_B            0x1AA4U
#define HW_INDEX            0x1AE4U
#define HW_AFR              0x1CACU
#define HW_AFR_PSC          0x1CB0U
#define HW_AFR_MHZ          0x1CB4U
#define HW_AFR_VOLT         0x1CF4U
#define HW_AFR_SRAM         0x1D74U
#define HW_KSM_HOST_MODE    0x2730U
#define HW_REGION_RECORDS   0x273CU
#define HW_REGION_SIZE      0x20U
#define HW_ADDRESS_27D8     0x27D8U
#define HW_ADDRESS_27E0     0x27E0U

static inline u32 mhz_from_hz(u32 hz)
{
    return (u32)(((u64)hz * 0x431BDE83ULL) >> 50);
}

static inline void put_u32(u8 *d, u32 off, u32 v)
{
    put_unaligned_le32(v, d + off);
}

static inline void put_u64(u8 *d, u32 off, u64 v)
{
    put_unaligned_le64(v, d + off);
}

static void apply_runs(u8 *dst, size_t dst_len, const struct agx_blob_run *runs, size_t nruns)
{
    size_t i;

    for (i = 0; i < nruns; i++) {
        if ((size_t)runs[i].off + runs[i].len <= dst_len)
            memcpy(dst + runs[i].off, runs[i].data, runs[i].len);
    }
}

void agx_decode_efuse_leakage(u32 w198, u32 w19c, u32 w1a0, struct agx_leakage *out)
{
    u32 a03_raw = (w198 >> 8) & 0x3FFFU;
    u32 a12_raw = ((w198 >> 22) & 0x3FFU) | ((w19c & 0xFU) << 10);
    u32 b_raw = (w19c >> 4) & 0xFFFU;
    u32 c0_raw = (((w19c >> 25) | (w1a0 << 7)) & 0xFFFU) * 2U;

    u32 a03 = sf32_from_u32(a03_raw);
    u32 a12 = sf32_from_u32(a12_raw);
    u32 b = sf32_div(sf32_from_u32(b_raw), 0x40800000U /* 4.0f */);
    u32 c0 = sf32_from_u32(c0_raw);

    out->a[0] = a03;
    out->a[1] = a12;
    out->a[2] = a12;
    out->a[3] = a03;

    out->b[0] = b;
    out->b[1] = b;
    out->b[2] = b;
    out->b[3] = b;

    out->c[0] = c0;
    out->c[1] = SF32_ZERO;
}

static u64 eval_leakage_current(const u64 table[8][11], u64 key, u64 v, u64 temp_c)
{
    const u64 *e = table[7];
    u32 i;
    u64 tk, x, x20, a1, a2, r3, a3, a4, mv_e6, mv_e7;
    u64 d_temp, base2, exp2, num3, den3, base3, exp3, dv, tterm;

    for (i = 0; i < 8; i++) {
        /* e[0] == -1.0 (0xBFF0000000000000ULL) or key < e[0] */
        if (table[i][0] == 0xBFF0000000000000ULL || sf64_lt(key, table[i][0])) {
            e = table[i];
            break;
        }
    }

    tk = sf64_add(temp_c, SF64_273P15);
    x = sf64_add(sf64_add(tk, SF64_NEG_358P15), SF64_NEG_20P0);
    a1 = sf64_pow(SF64_2P0, sf64_div(x, e[1]));
    x20 = sf64_div(x, SF64_20P0);

    base2 = sf64_div(sf64_min(v, e[7]), sf64_min(e[7], SF64_0P75));
    exp2 = sf64_mul(e[4], sf64_sub(SF64_ONE, sf64_mul(e[5], x20)));
    a2 = sf64_pow(base2, exp2);

    mv_e6 = sf64_min(v, e[6]);
    num3 = sf64_max(e[7], mv_e6);
    den3 = sf64_max(e[7], sf64_min(e[6], SF64_0P75));
    r3 = sf64_div(num3, den3);

    base3 = sf64_add(sf64_mul(e[2], sf64_sub(SF64_ONE, sf64_mul(e[3], x20))), SF64_ONE);
    exp3 = sf64_div(sf64_sub(sf64_max(v, e[6]), sf64_max(e[6], SF64_0P75)), SF64_0P05);
    a3 = sf64_pow(base3, exp3);

    mv_e7 = sf64_max(v, SF64_1P06);
    dv = sf64_add(mv_e7, SF64_NEG_1P06);
    tterm = sf64_add(sf64_mul(e[10], sf64_div(sf64_pow(x, SF64_2P0), tk)), SF64_ONE);
    d_temp = sf64_mul(sf64_mul(dv, e[8]), tterm);
    a4 = sf64_pow(e[9], d_temp);

    return sf64_mul(sf64_mul(sf64_mul(sf64_mul(sf64_mul(key, a1), a2), r3), a3), a4);
}

static void power_pct(const u32 sums[AGX_PERF_MAX], u32 n, u32 base, u32 out[AGX_PERF_MAX])
{
    u32 i;
    u32 den = sf32_from_u32(sums[n - 1] - sums[base]);

    memset(out, 0, sizeof(u32) * AGX_PERF_MAX);
    for (i = base; i < n; i++) {
        u32 num = sf32_mul(sf32_from_u32(sums[i] - sums[base]), SF32_100);
        out[i] = sf32_div(num, den);
    }
}

void agx_compute_power_model(const struct agx_sgx_adt *sgx,
                             const struct agx_leakage *lk,
                             const u32 cores_per_cluster[4],
                             u32 nclusters,
                             struct agx_power_tables *out)
{
    u32 cs_n = sgx->afr_nstates;
    u32 ncs = sgx->afr_ncols;
    u32 cs[AGX_PERF_MAX][2];
    u32 cs_sums[AGX_PERF_MAX];
    u32 gpu_sums[AGX_PERF_MAX];
    u32 n = sgx->nstates;
    u32 w22 = (ncs > 0) ? (nclusters / ncs) : nclusters;
    u32 i, k, c;

    memset(cs, 0, sizeof(cs));
    memset(cs_sums, 0, sizeof(cs_sums));
    memset(gpu_sums, 0, sizeof(gpu_sums));

    for (i = 0; i < ncs; i++) {
        u64 c_key = sf32_to_f64(lk->c[i]);
        for (k = 1; k < cs_n; k++) {
            u32 v_f32 = sf32_div(sf32_from_u32(sgx->afr_volt[i][k]), SF32_1000);
            u32 dyn_f32 = sf32_mul(sf32_mul(SF32_21P7, sf32_pow(v_f32, SF32_ONE)),
                                   sf32_from_u32(mhz_from_hz(sgx->afr_freqs[k])));
            u64 lkc = eval_leakage_current(agx_leak_afr_table, c_key, sf32_to_f64(v_f32), SF64_110P0);
            u64 d0 = sf64_add(lkc, sf32_to_f64(dyn_f32));
            u32 p32;
            if (sf64_gt(d0, SF64_38600))
                d0 = SF64_38600;
            p32 = sf64_to_f32(sf64_mul(d0, sf32_to_f64(v_f32)));
            cs[k][i] = sf32_to_u32_trunc(p32);
        }
    }
    for (k = 0; k < cs_n; k++)
        cs_sums[k] = cs[k][0] + cs[k][1];

    for (c = 0; c < nclusters && c < 4; c++) {
        u64 key = sf32_to_f64(sf32_add(lk->a[c], lk->b[c]));
        u32 usc = sf32_div(sf32_from_u32(cores_per_cluster[c]), SF32_10);
        u32 t_idx = (c < sgx->ntables) ? c : 0;
        u32 g = (w22 > 0) ? (c / w22) : 0;

        for (k = 1; k < n; k++) {
            u32 v_f32 = sf32_div(sf32_from_u32(sgx->volt[t_idx][k]), SF32_1000);
            u64 lkg = eval_leakage_current(agx_leak_gpu_table, key, sf32_to_f64(v_f32), SF64_110P0);
            u32 dyn_f32 = sf32_mul(usc, sf32_mul(sf32_mul(sf32_pow(v_f32, SF32_1P28), SF32_20P15),
                                                 sf32_from_u32(mhz_from_hz(sgx->freqs[k]))));
            u32 p_f32 = sf64_to_f32(sf64_add(lkg, sf32_to_f64(dyn_f32)));
            u32 kk = (k < cs_n) ? k : (cs_n - 1);
            u32 cs_share;

            if (sf32_gt(p_f32, SF32_48500))
                p_f32 = SF32_48500;
            cs_share = sf32_from_u32((w22 > 0) ? (cs[kk][g] / w22) : 0);
            p_f32 = sf32_add(sf32_mul(v_f32, p_f32), cs_share);
            gpu_sums[k] += sf32_to_u32_trunc(p_f32);
        }
    }

    power_pct(gpu_sums, n, 0, out->gpu_pct);
    power_pct(cs_sums, cs_n, 0, out->cs_pct);
    out->max_power = gpu_sums[n - 1];
}

static void percent_table(const u32 freqs[AGX_PERF_MAX], u32 n, u32 start, u32 out[AGX_PERF_MAX])
{
    u32 i;
    u32 den = sf32_from_u32(freqs[n - 1] - freqs[start]);

    memset(out, 0, sizeof(u32) * AGX_PERF_MAX);
    for (i = start; i + 1 < n; i++) {
        u32 num = sf32_mul(sf32_from_u32(freqs[i] - freqs[start]), SF32_100);
        out[i] = sf32_div(num, den);
    }
    out[n - 1] = SF32_100;
}

int agx_build_hwdata(const struct agx_sgx_adt *sgx,
                     const struct agx_hwdata_host *host,
                     const struct agx_power_tables *pwr,
                     u8 *out_buf, size_t out_len)
{
    u32 pct[AGX_PERF_MAX];
    u32 s, t, i, c, k;

    if (out_len < AGX_HWDATA_SIZE)
        return -EINVAL;

    memset(out_buf, 0, AGX_HWDATA_SIZE);
    apply_runs(out_buf, AGX_HWDATA_SIZE, agx_hw_g17g_runs, ARRAY_SIZE(agx_hw_g17g_runs));
    apply_runs(out_buf, AGX_HWDATA_SIZE, agx_hw_chip_runs, ARRAY_SIZE(agx_hw_chip_runs));

    put_u64(out_buf, HW_HEADER_ADDR_20, host->header_address_20);
    put_u64(out_buf, HW_HEADER_ADDR_28, host->header_address_28);

    for (i = 0; i < ARRAY_SIZE(agx_t6050_reg_records); i++) {
        const struct agx_reg_record *r = &agx_t6050_reg_records[i];
        u32 off = HW_REGISTER_ARRAY + i * HW_REGISTER_SIZE;
        put_u64(out_buf, off + 0x00, r->field_00);
        put_u64(out_buf, off + 0x08, r->field_08);
        put_u32(out_buf, off + 0x10, r->word_10);
        put_u32(out_buf, off + 0x14, r->word_14);
        put_u64(out_buf, off + 0x18, r->field_18);
        put_u32(out_buf, off + 0x20, r->word_20);
        put_u32(out_buf, off + 0x24, r->word_24);
    }

    put_u64(out_buf, HW_FA0, host->fa0);
    put_u32(out_buf, HW_CHIP_ID, 0x6050U);

    /* perf block */
    put_u32(out_buf, HW_COUNT, sgx->nstates - 1);
    for (s = 0; s < sgx->nstates; s++)
        put_u32(out_buf, HW_MHZ + s * 4U, mhz_from_hz(sgx->freqs[s]));

    for (s = 0; s < sgx->nstates; s++) {
        for (t = 0; t < AGX_PERF_MAX; t++) {
            u32 mv = (t < sgx->ntables) ? sgx->volt[t][s] : sgx->volt[0][s];
            u32 sram = (mv >= sgx->sram_floor) ? mv : sgx->sram_floor;
            put_u32(out_buf, HW_VOLT + s * 0x40U + t * 4U, mv);
            put_u32(out_buf, HW_SRAM + s * 0x40U + t * 4U, sram);
        }
    }

    for (s = 0; s < sgx->nstates; s++)
        put_u32(out_buf, HW_SRAM_SCALE + s * 4U, SF32_1P02);

    percent_table(sgx->freqs, sgx->nstates, sgx->gpu_perf_base_pstate, pct);
    for (s = 0; s < AGX_PERF_MAX; s++) {
        put_u32(out_buf, HW_PCT_A + s * 4U, pct[s]);
        put_u32(out_buf, HW_PCT_B + s * 4U, pct[s]);
        put_u32(out_buf, HW_PWR_GPU + s * 4U, pwr->gpu_pct[s]);
        put_u32(out_buf, HW_PWR_CS + s * 4U, pwr->cs_pct[s]);
        put_u32(out_buf, HW_INDEX + s * 4U, s);
    }

    put_u32(out_buf, HW_AFR, sgx->afr_nstates - 1);
    put_u32(out_buf, HW_AFR_PSC, sgx->perf_state_count);
    for (k = 0; k < sgx->afr_nstates; k++)
        put_u32(out_buf, HW_AFR_MHZ + k * 4U, mhz_from_hz(sgx->afr_freqs[k]));
    for (c = 0; c < sgx->afr_ncols; c++) {
        for (k = 0; k < sgx->afr_nstates; k++) {
            u32 mv = sgx->afr_volt[c][k];
            u32 sram = (mv >= sgx->afr_floor[c]) ? mv : sgx->afr_floor[c];
            put_u32(out_buf, HW_AFR_VOLT + 8U * k + 4U * c, mv);
            put_u32(out_buf, HW_AFR_SRAM + 8U * k + 4U * c, sram);
        }
    }

    put_u32(out_buf, HW_KSM_HOST_MODE, host->ksm_host_mode);
    for (i = 0; i < 4; i++) {
        const struct agx_region_record *rr = &host->regions[i];
        u32 off = HW_REGION_RECORDS + i * HW_REGION_SIZE;
        put_u32(out_buf, off + 0x00, rr->word_00);
        put_u32(out_buf, off + 0x04, rr->word_04);
        put_u32(out_buf, off + 0x08, rr->word_08);
        put_u64(out_buf, off + 0x0C, rr->address_0c);
        put_u32(out_buf, off + 0x14, rr->word_14);
        put_u32(out_buf, off + 0x18, rr->word_18);
        put_u32(out_buf, off + 0x1C, rr->word_1c);
    }
    put_u64(out_buf, HW_ADDRESS_27D8, host->address_27d8);
    put_u64(out_buf, HW_ADDRESS_27E0, host->address_27e0);

    return 0;
}

int agx_build_obj481(const struct agx_sgx_adt *sgx,
                     const struct agx_obj481_host *host,
                     const struct agx_leakage *lk,
                     u32 max_power,
                     u8 *out_buf, size_t out_len)
{
    static const u32 max_pstate_x100_offs[] = {
        0x0048, 0x0A08, 0x0A0C, 0x0A4C, 0x0AC0, 0x0B90, 0x22D8, 0x2390,
        0x2394, 0x23D4, 0x2D68, 0x2D6C, 0x2DAC, 0x400E, 0x4052, 0x4124,
        0x41E6, 0x4206, 0x4226, 0x42E4, 0x43A6, 0x43C6, 0x43E6, 0x45D4,
        0x45D8, 0x4764, 0x47A8, 0x4820, 0x49D0, 0x49D4, 0x4ACC, 0x4B34,
        0x4B38, 0x4B44, 0x4B78,
    };
    static const u32 f1_mhz_offs[] = {
        0x00AC, 0x00B0, 0x41DE, 0x41E2, 0x41FE, 0x4202, 0x421E, 0x4222,
        0x439E, 0x43A2, 0x43BE, 0x43C2, 0x43DE, 0x43E2,
    };
    static const u32 max_pwr_u32_offs[] = {
        0x0A18, 0x0AD0, 0x44A4, 0x44A8, 0x44AC, 0x45E4,
    };
    u32 n = sgx->nstates;
    u32 base_x100 = sgx->gpu_perf_base_pstate * 100U;
    u32 max_x100 = (n - 1U) * 100U;
    u32 f1_bits = (n > 1U) ? sf32_from_u32(mhz_from_hz(sgx->freqs[1])) : 0U;
    u32 aic_clks = sgx->pwr_sample_period_aic_clks;
    u32 sample_us = sgx->gpu_power_sample_period * 1000U;
    u32 pmax_f = sf32_from_u32(max_power);
    u32 neg_slope = sf32_div(sf32_neg(sf32_from_u32(max_x100)), pmax_f);
    u64 m0 = 0, m1 = 0;
    u32 i;

    if (out_len < AGX_OBJ481_SIZE)
        return -EINVAL;

    memset(out_buf, 0, AGX_OBJ481_SIZE);
    apply_runs(out_buf, AGX_OBJ481_SIZE, agx_ob_chip_runs, ARRAY_SIZE(agx_ob_chip_runs));

    put_u32(out_buf, 0x0004, aic_clks);
    put_u32(out_buf, 0x0008, aic_clks);
    put_u32(out_buf, 0x406E, aic_clks / 1000U);
    put_u32(out_buf, 0x4770, sf32_from_u32(sample_us));
    put_u32(out_buf, 0x47C4, sample_us);

    for (i = 0; i < n; i++)
        put_u32(out_buf, 0x00D4 + i * 4U, SF32_1P02);

    for (i = 0; i < 512; i++)
        put_unaligned_le16(0x7FFFU, out_buf + 0x1CAB + i * 2U);

    put_u32(out_buf, 0x22B4, sf32_from_u32(max_x100));
    put_u32(out_buf, 0x22B8, mhz_from_hz(sgx->freqs[n - 1]));
    put_u32(out_buf, 0x4B90 + (n - 1U) * 4U, SF32_100);
    put_u32(out_buf, 0x4BFC, sgx->volt[0][0]);

    put_u32(out_buf, 0x0044, 1U);
    put_u32(out_buf, 0x0084, 1U);
    put_u32(out_buf, 0x0088, max_x100);
    put_u32(out_buf, 0x4AC8, max_x100);

    put_u32(out_buf, 0x0040, base_x100);
    put_u32(out_buf, 0x0080, base_x100);
    put_u32(out_buf, 0x0B94, base_x100);

    for (i = 0; i < ARRAY_SIZE(max_pstate_x100_offs); i++)
        put_u32(out_buf, max_pstate_x100_offs[i], max_x100);

    put_u32(out_buf, 0x0B04, max_x100 - 1U);
    put_u32(out_buf, 0x4618, max_x100 - 1U);
    put_u32(out_buf, 0x4864, max_x100 - 1U);

    put_u32(out_buf, 0x0AD4, n - 1U);
    put_u32(out_buf, 0x0B1C, n - 1U);
    put_u32(out_buf, 0x45E8, n - 1U);
    put_u32(out_buf, 0x4630, n - 1U);
    put_u32(out_buf, 0x477C, n);

    for (i = 0; i < ARRAY_SIZE(f1_mhz_offs); i++)
        put_u32(out_buf, f1_mhz_offs[i], f1_bits);

    if (sgx->aon_ptd_table && sgx->aon_ptd_len >= 12U) {
        for (i = 0; i + 12U <= sgx->aon_ptd_len; i += 12U) {
            const u8 *tag = sgx->aon_ptd_table + i;
            if (memcmp(tag, "RT0g", 4) == 0) m0 |= 1ULL << 0;
            if (memcmp(tag, "RT1g", 4) == 0) m0 |= 1ULL << 1;
            if (memcmp(tag, "RT0r", 4) == 0) m1 |= 1ULL << 0;
        }
    }
    memcpy(out_buf + 0x11A4C + 0x08, "RT0g", 4);
    memcpy(out_buf + 0x11A4C + 0x0C, "RT1g", 4);
    put_u64(out_buf, 0x11A4C + 0x48, m0);
    memcpy(out_buf + 0x11A4C + 0x50, "RT0r", 4);
    put_u64(out_buf, 0x11A4C + 0x58, m1);
    put_u32(out_buf, 0x11A4C + 0xB0, (m0 || m1) ? 1U : 0U);

    put_u64(out_buf, 0x8284, host->addr_8284);
    put_u64(out_buf, 0x11A4C, host->addr_11a4c);
    put_u64(out_buf, 0x12188, host->boot_time);

    for (i = 0; i < 4; i++) {
        put_u32(out_buf, AGX_OBJ481_LEAKAGE_A + i * 4U, lk->a[i]);
        put_u32(out_buf, AGX_OBJ481_LEAKAGE_B + i * 4U, lk->b[i]);
    }
    put_u32(out_buf, AGX_OBJ481_LEAKAGE_C, lk->c[0]);

    put_u32(out_buf, 0x09F4, pmax_f);
    put_u32(out_buf, 0x0A00, neg_slope);
    for (i = 0; i < ARRAY_SIZE(max_pwr_u32_offs); i++)
        put_u32(out_buf, max_pwr_u32_offs[i], max_power);
    put_u32(out_buf, 0x44B0, 0U);
    put_u32(out_buf, 0x44B4, pmax_f);
    put_u32(out_buf, 0x45E0, pmax_f);

    return 0;
}

const struct agx_reg_record *agx_chip_reg_records(size_t *count)
{
    *count = ARRAY_SIZE(agx_t6050_reg_records);
    return agx_t6050_reg_records;
}

const struct agx_ram_run_desc *agx_chip_stable_ram_runs(size_t *count)
{
    *count = ARRAY_SIZE(agx_stable_ram_runs);
    return agx_stable_ram_runs;
}

const struct agx_page_run *agx_chip_sparse_page_runs(size_t *count)
{
    *count = ARRAY_SIZE(agx_sparse_page_runs);
    return agx_sparse_page_runs;
}
