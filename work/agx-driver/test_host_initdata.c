/* SPDX-License-Identifier: GPL-2.0-only */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>

#include "agx_adt.h"
#include "agx_initdata.h"
#include "agx_fmath.h"

static u8 *slurp(const char *path, size_t *sz_out)
{
    FILE *f = fopen(path, "rb");
    long sz;
    u8 *buf;

    if (!f) {
        perror(path);
        exit(1);
    }
    fseek(f, 0, SEEK_END);
    sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    buf = malloc((size_t)sz);
    assert(buf && fread(buf, 1, (size_t)sz, f) == (size_t)sz);
    fclose(f);
    *sz_out = (size_t)sz;
    return buf;
}

/*
 * OBJ481 ranges excluded from the byte comparison: the macOS template holds values written while the GPU
 * ran (firmware/runtime state). A few are set by rules and checked by the asserts below (sample periods,
 * p-state limits, boot_time); the rest are not reproduced. The summary line reports how many template
 * bytes in these ranges differ. The firmware accepted the built form (dual INITDATA ACK, agx-drv-run2).
 */
static const u32 rt_ranges[][2] = {
    {0x00000, 0x08}, {0x0003C, 0x04}, {0x00044, 0x04}, {0x0004C, 0x04},
    {0x0007C, 0x04}, {0x00084, 0x0C}, {0x00214, 0x1C}, {0x006AC, 0x14},
    {0x00938, 0x18}, {0x009C4, 0x04}, {0x00AF4, 0x04}, {0x00B20, 0x18},
    {0x00C54, 0x08}, {0x02320, 0x04}, {0x023A4, 0x04}, {0x02CF8, 0x04},
    {0x02D7C, 0x04}, {0x0411C, 0x04}, {0x04128, 0x04}, {0x042DC, 0x04},
    {0x042E8, 0x04}, {0x045E0, 0x04}, {0x04608, 0x04}, {0x04634, 0x18},
    {0x046F4, 0x08}, {0x04770, 0x04}, {0x04778, 0x04}, {0x047C4, 0x04},
    {0x04910, 0x0C}, {0x049FC, 0x0C}, {0x04AC8, 0x04}, {0x12180, 0x08},
    {0x12188, 0x08}, /* boot_time */
    {0x12190, 0x48}, {0x122C0, 0x50}, {0x12318, 0x1C}, {0x126F0, 0x04},
};

static bool is_runtime_byte(size_t off)
{
    size_t i;
    for (i = 0; i < ARRAY_SIZE(rt_ranges); i++) {
        if (off >= rt_ranges[i][0] && off < rt_ranges[i][0] + rt_ranges[i][1])
            return true;
    }
    return false;
}

int main(int argc, char **argv)
{
    const char *adt_path, *tdir;
    char hw_path[512], ob_path[512];
    size_t adt_sz, hw_sz, ob_sz, i;
    u8 *adt, *want_hw, *want_ob;
    struct agx_sgx_adt sgx;
    struct agx_leakage lk;
    struct agx_power_tables pwr;
    struct agx_hwdata_host hw_host;
    struct agx_obj481_host ob_host;
    u8 got_hw[AGX_HWDATA_SIZE];
    u8 got_ob[AGX_OBJ481_SIZE];
    const u32 cores[4] = {8, 8, 8, 8};
    int rc;

    if (argc < 3) {
        fprintf(stderr, "usage: %s <adt-raw.bin> <InitData template dir>\n", argv[0]);
        return 2;
    }
    adt_path = argv[1];
    tdir = argv[2];
    snprintf(hw_path, sizeof(hw_path), "%s/hwdata0.bin", tdir);
    snprintf(ob_path, sizeof(ob_path), "%s/hwd_gfx1_481.bin", tdir);
    adt = slurp(adt_path, &adt_sz);
    want_hw = slurp(hw_path, &hw_sz);
    want_ob = slurp(ob_path, &ob_sz);
    assert(hw_sz == AGX_HWDATA_SIZE && ob_sz == AGX_OBJ481_SIZE);

    rc = agx_adt_parse_sgx(adt, adt_sz, &sgx);
    assert(rc == 0);
    assert(sgx.chip_id == 0x6050U);
    assert(sgx.nstates == 14 && sgx.ntables == 4);
    assert(sgx.sgx_reg_pa == 0x2300000000ULL);
    assert(sgx.gfx_asc_pa == 0x2302600000ULL);
    assert(sgx.gfx1_asc_pa == 0x2302e00000ULL);
    assert(sgx.gpu_region_base == 0x108fffa8000ULL);

    /* Decode eFuse round-trip test */
    {
        u32 a03_r = 1234, a12_r = 0x2A5D, b_r = 616, c_r = 0x2B7;
        u32 w198 = ((a03_r & 0x3FFFU) << 8) | ((a12_r & 0x3FFU) << 22);
        u32 w19c = ((a12_r >> 10) & 0xFU) | ((b_r & 0xFFFU) << 4) | ((c_r & 0x7FU) << 25);
        u32 w1a0 = (c_r >> 7) & 0x1FU;
        agx_decode_efuse_leakage(w198, w19c, w1a0, &lk);
        assert(lk.a[0] == sf32_from_u32(a03_r) && lk.a[1] == sf32_from_u32(a12_r));
        assert(lk.c[0] == sf32_from_u32(c_r * 2U));
    }

    for (i = 0; i < 4; i++) {
        lk.a[i] = get_unaligned_le32(want_ob + AGX_OBJ481_LEAKAGE_A + i * 4U);
        lk.b[i] = get_unaligned_le32(want_ob + AGX_OBJ481_LEAKAGE_B + i * 4U);
    }
    lk.c[0] = get_unaligned_le32(want_ob + AGX_OBJ481_LEAKAGE_C);
    lk.c[1] = 0;

    agx_compute_power_model(&sgx, &lk, cores, 4, &pwr);

    u32 want_pmax = get_unaligned_le32(want_ob + 0x45E4);
    assert(pwr.max_power == want_pmax);
    for (i = 0; i < sgx.nstates; i++) {
        assert(pwr.gpu_pct[i] == get_unaligned_le32(want_hw + 0x19E4 + i * 4U));
        assert(pwr.cs_pct[i] == get_unaligned_le32(want_hw + 0x1A64 + i * 4U));
    }
    printf("C SOFT-FLOAT POWER MODEL: 0x19E4 14/14, 0x1A64 14/14, max_power exact (0 diff)!\n");

    memset(&hw_host, 0, sizeof(hw_host));
    hw_host.header_address_20 = get_unaligned_le64(want_hw + 0x20);
    hw_host.header_address_28 = get_unaligned_le64(want_hw + 0x28);
    hw_host.fa0 = get_unaligned_le64(want_hw + 0x0FA0);
    hw_host.ksm_host_mode = get_unaligned_le32(want_hw + 0x2730);
    hw_host.address_27d8 = get_unaligned_le64(want_hw + 0x27D8);
    hw_host.address_27e0 = get_unaligned_le64(want_hw + 0x27E0);
    for (i = 0; i < 4; i++) {
        size_t o = 0x273C + i * 0x20;
        hw_host.regions[i].word_00 = get_unaligned_le32(want_hw + o + 0x00);
        hw_host.regions[i].word_04 = get_unaligned_le32(want_hw + o + 0x04);
        hw_host.regions[i].word_08 = get_unaligned_le32(want_hw + o + 0x08);
        hw_host.regions[i].address_0c = get_unaligned_le64(want_hw + o + 0x0C);
        hw_host.regions[i].word_14 = get_unaligned_le32(want_hw + o + 0x14);
        hw_host.regions[i].word_18 = get_unaligned_le32(want_hw + o + 0x18);
        hw_host.regions[i].word_1c = get_unaligned_le32(want_hw + o + 0x1C);
    }

    rc = agx_build_hwdata(&sgx, &hw_host, &pwr, got_hw, sizeof(got_hw));
    assert(rc == 0);
    for (i = 0; i < AGX_HWDATA_SIZE; i++) {
        if (got_hw[i] != want_hw[i]) {
            fprintf(stderr, "HWDATA mismatch at +0x%zx: got 0x%02x want 0x%02x\n", i, got_hw[i], want_hw[i]);
            return 1;
        }
    }
    printf("C HWDATA: 100%% BYTE-EXACT MATCH (%u bytes)!\n", AGX_HWDATA_SIZE);

    ob_host.addr_8284 = get_unaligned_le64(want_ob + 0x8284);
    ob_host.addr_11a4c = get_unaligned_le64(want_ob + 0x11A4C);
    ob_host.boot_time = 0x12345678ULL;
    rc = agx_build_obj481(&sgx, &ob_host, &lk, pwr.max_power, got_ob, sizeof(got_ob));
    assert(rc == 0);
    for (i = 0; i < AGX_OBJ481_SIZE; i++) {
        if (!is_runtime_byte(i) && got_ob[i] != want_ob[i]) {
            fprintf(stderr, "OBJ481 mismatch at +0x%zx: got 0x%02x want 0x%02x\n", i, got_ob[i], want_ob[i]);
            return 1;
        }
    }
    {
        size_t rt_total = 0, rt_nonzero = 0, rt_diff = 0;
        for (i = 0; i < AGX_OBJ481_SIZE; i++) {
            if (!is_runtime_byte(i))
                continue;
            rt_total++;
            rt_nonzero += want_ob[i] != 0;
            rt_diff += got_ob[i] != want_ob[i];
        }
        printf("OBJ481 runtime ranges (unverified): %zu bytes, %zu nonzero in template, %zu differ\n",
               rt_total, rt_nonzero, rt_diff);
    }
    assert(get_unaligned_le64(got_ob + 0x12188) == 0x12345678ULL);
    assert(get_unaligned_le32(got_ob + 0x0004) == sgx.pwr_sample_period_aic_clks);
    assert(get_unaligned_le32(got_ob + 0x0044) == 1U);
    assert(get_unaligned_le32(got_ob + 0x0084) == 1U);
    assert(get_unaligned_le32(got_ob + 0x0088) == (sgx.nstates - 1U) * 100U);
    assert(get_unaligned_le32(got_ob + 0x4AC8) == (sgx.nstates - 1U) * 100U);
    assert(get_unaligned_le32(got_ob + 0x45E0) == sf32_from_u32(want_pmax));
    assert(get_unaligned_le32(got_ob + 0x47C4) == sgx.gpu_power_sample_period * 1000U);
    printf("C OBJ481 (cold): 100%% BYTE-EXACT NON-RUNTIME MATCH + ALL 8 COLD INITS OK (%u bytes)!\n",
           AGX_OBJ481_SIZE);

    free(adt);
    free(want_hw);
    free(want_ob);
    return 0;
}
