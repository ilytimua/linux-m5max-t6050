/* SPDX-License-Identifier: GPL-2.0-only */
/* Binary Apple Device Tree (ADT) reader for G17X driver and host tests. */
#ifndef AGX_ADT_H
#define AGX_ADT_H

#include "agx_compat.h"

#define AGX_PERF_MAX 16U

struct agx_adt_prop {
    const char *name;
    const u8 *data;
    u32 size;
};

struct agx_sgx_adt {
    u32 chip_id;
    u64 sgx_reg_pa;
    u64 sgx_reg_size;
    u64 gfx_asc_pa;
    u64 gfx1_asc_pa;
    u64 gfx_shared_region_base;
    u64 gfx_shared_region_size;
    u64 gfx_shared_l2_region_base;
    u64 gfx_handoff_base;
    u64 gfx_handoff_size;
    u64 gpu_region_base;
    u64 gpu_region_size;

    u32 nstates;
    u32 ntables;
    u32 gpu_perf_base_pstate;
    u32 perf_state_count;
    u32 pwr_sample_period_aic_clks;
    u32 gpu_power_sample_period;
    u32 freqs[AGX_PERF_MAX];
    u32 volt[AGX_PERF_MAX][AGX_PERF_MAX]; /* [table][state], mV */
    u32 sram_floor;

    u32 afr_ncols;
    u32 afr_nstates;
    u32 afr_freqs[AGX_PERF_MAX];
    u32 afr_volt[2][AGX_PERF_MAX];
    u32 afr_floor[2];

    const u8 *aon_ptd_table;
    u32 aon_ptd_len;
};

int agx_adt_find_prop(const u8 *blob, size_t blob_len, const char *node_suffix,
                      const char *prop_name, struct agx_adt_prop *out);
int agx_adt_parse_sgx(const u8 *blob, size_t blob_len, struct agx_sgx_adt *out);

#endif /* AGX_ADT_H */
