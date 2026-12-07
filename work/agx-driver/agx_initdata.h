/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef AGX_INITDATA_H
#define AGX_INITDATA_H

#include "agx_adt.h"

#define AGX_HWDATA_SIZE         0x2850U
#define AGX_OBJ481_SIZE         0x12728U
#define AGX_PAGE_SIZE           0x4000U

#define AGX_EFUSE_PA            0x2388374000ULL
#define AGX_EFUSE_OFF_198       0x198U
#define AGX_EFUSE_OFF_19C       0x19CU
#define AGX_EFUSE_OFF_1A0       0x1A0U

#define AGX_OBJ481_LEAKAGE_A    0x121E0U
#define AGX_OBJ481_LEAKAGE_B    0x12260U
#define AGX_OBJ481_LEAKAGE_C    0x122B0U

struct agx_leakage {
    u32 a[4]; /* IEEE-754 f32 bits */
    u32 b[4]; /* IEEE-754 f32 bits */
    u32 c[2]; /* IEEE-754 f32 bits */
};

struct agx_power_tables {
    u32 gpu_pct[AGX_PERF_MAX]; /* IEEE-754 f32 bits */
    u32 cs_pct[AGX_PERF_MAX];  /* IEEE-754 f32 bits */
    u32 max_power;             /* u32 mW */
};

struct agx_region_record {
    u32 word_00;
    u32 word_04;
    u32 word_08;
    u64 address_0c;
    u32 word_14;
    u32 word_18;
    u32 word_1c;
};

struct agx_hwdata_host {
    u64 header_address_20;
    u64 header_address_28;
    struct agx_region_record regions[4];
    u64 address_27d8;
    u64 address_27e0;
    u64 fa0;
    u32 ksm_host_mode;
};

struct agx_obj481_host {
    u64 addr_8284;
    u64 addr_11a4c;
    u64 boot_time;
};

struct agx_page_run {
    u64 page_va;
    u32 off;
    u32 len;
    const u8 *data;
};

struct agx_reg_record {
    u64 field_00;
    u64 field_08;
    u32 word_10;
    u32 word_14;
    u64 field_18;
    u32 word_20;
    u32 word_24;
};

struct agx_ram_run_desc {
    u64 va;
    u32 page_count;
    u32 flag_class; /* 0=shared_exec, 1=shared_uxn, 2=normal_uxn */
};

const struct agx_reg_record *agx_chip_reg_records(size_t *count);
const struct agx_ram_run_desc *agx_chip_stable_ram_runs(size_t *count);
const struct agx_page_run *agx_chip_sparse_page_runs(size_t *count);

void agx_decode_efuse_leakage(u32 w198, u32 w19c, u32 w1a0, struct agx_leakage *out);

void agx_compute_power_model(const struct agx_sgx_adt *sgx,
                             const struct agx_leakage *lk,
                             const u32 cores_per_cluster[4],
                             u32 nclusters,
                             struct agx_power_tables *out);

int agx_build_hwdata(const struct agx_sgx_adt *sgx,
                     const struct agx_hwdata_host *host,
                     const struct agx_power_tables *pwr,
                     u8 *out_buf, size_t out_len);

int agx_build_obj481(const struct agx_sgx_adt *sgx,
                     const struct agx_obj481_host *host,
                     const struct agx_leakage *lk,
                     u32 max_power,
                     u8 *out_buf, size_t out_len);

#endif /* AGX_INITDATA_H */
