// SPDX-License-Identifier: GPL-2.0-only
#include "agx_adt.h"

struct adt_ctx {
    const u8 *blob;
    size_t blob_len;
    const char *target_suffix;
    size_t target_suffix_len;
    const char *prop_name;
    struct agx_adt_prop *out;
    bool found;
};

static bool ends_with(const char *path, size_t plen, const char *suffix, size_t slen)
{
    if (plen < slen)
        return false;
    return memcmp(path + plen - slen, suffix, slen) == 0;
}

static int walk_node(struct adt_ctx *ctx, size_t *offp, char *path, size_t path_len, int depth)
{
    size_t off = *offp;
    u32 nprops, nchild, i;
    const char *node_name = NULL;
    size_t node_name_len = 0;
    const u8 *hit_data = NULL;
    u32 hit_size = 0;
    size_t saved_len = path_len;

    if (depth > 16 || off + 8 > ctx->blob_len)
        return -EINVAL;

    nprops = get_unaligned_le32(ctx->blob + off);
    nchild = get_unaligned_le32(ctx->blob + off + 4);
    off += 8;

    for (i = 0; i < nprops; i++) {
        const char *pn;
        u32 raw_size, psize, aligned;
        const u8 *val;

        if (off + 36 > ctx->blob_len)
            return -EINVAL;
        pn = (const char *)(ctx->blob + off);
        raw_size = get_unaligned_le32(ctx->blob + off + 32);
        psize = raw_size & 0x7FFFFFFFU;
        aligned = (psize + 3U) & ~3U;
        off += 36;
        if (off + aligned > ctx->blob_len)
            return -EINVAL;
        val = ctx->blob + off;
        off += aligned;

        if (strnlen(pn, 32) == 4 && memcmp(pn, "name", 4) == 0) {
            node_name = (const char *)val;
            node_name_len = strnlen(node_name, psize);
        }
        if (strcmp(pn, ctx->prop_name) == 0) {
            hit_data = val;
            hit_size = psize;
        }
    }

    if (node_name) {
        if (path_len + 1 + node_name_len >= 256)
            return -ENAMETOOLONG;
        path[path_len++] = '/';
        memcpy(path + path_len, node_name, node_name_len);
        path_len += node_name_len;
        path[path_len] = '\0';
    }

    if (!ctx->found && ends_with(path, path_len, ctx->target_suffix, ctx->target_suffix_len)) {
        if (hit_data) {
            ctx->out->name = ctx->prop_name;
            ctx->out->data = hit_data;
            ctx->out->size = hit_size;
            ctx->found = true;
        }
    }

    for (i = 0; i < nchild; i++) {
        int rc = walk_node(ctx, &off, path, path_len, depth + 1);
        if (rc)
            return rc;
    }

    path[saved_len] = '\0';
    *offp = off;
    return 0;
}

int agx_adt_find_prop(const u8 *blob, size_t blob_len, const char *node_suffix,
                      const char *prop_name, struct agx_adt_prop *out)
{
    char path[256];
    size_t off = 0;
    struct adt_ctx ctx = {
        .blob = blob,
        .blob_len = blob_len,
        .target_suffix = node_suffix,
        .target_suffix_len = strlen(node_suffix),
        .prop_name = prop_name,
        .out = out,
        .found = false,
    };
    int rc;

    path[0] = '\0';
    rc = walk_node(&ctx, &off, path, 0, 0);
    if (rc)
        return rc;
    return ctx.found ? 0 : -ENOENT;
}

static int adt_read_u32(const u8 *blob, size_t blob_len, const char *node,
                        const char *prop, u32 *val)
{
    struct agx_adt_prop p;
    int rc = agx_adt_find_prop(blob, blob_len, node, prop, &p);
    if (rc)
        return rc;
    if (p.size < 4)
        return -EINVAL;
    *val = get_unaligned_le32(p.data);
    return 0;
}

static int adt_read_u64(const u8 *blob, size_t blob_len, const char *node,
                        const char *prop, u64 *val)
{
    struct agx_adt_prop p;
    int rc = agx_adt_find_prop(blob, blob_len, node, prop, &p);
    if (rc)
        return rc;
    if (p.size < 8)
        return -EINVAL;
    *val = get_unaligned_le64(p.data);
    return 0;
}

static u64 adt_translate_arm_io(const u8 *blob, size_t blob_len, u64 child_addr)
{
    struct agx_adt_prop p;
    u32 i;

    if (agx_adt_find_prop(blob, blob_len, "/arm-io", "ranges", &p) != 0)
        return child_addr;
    for (i = 0; i + 24U <= p.size; i += 24U) {
        u64 child = get_unaligned_le64(p.data + i);
        u64 parent = get_unaligned_le64(p.data + i + 8U);
        u64 sz = get_unaligned_le64(p.data + i + 16U);
        if (child_addr >= child && (child_addr - child) < sz)
            return parent + (child_addr - child);
    }
    return child_addr;
}

static int parse_domain(const u8 *blob, size_t blob_len, const char *prop_name,
                        u32 *ncols_out, u32 *nstates_out,
                        u32 freqs[AGX_PERF_MAX], u32 volt[2][AGX_PERF_MAX],
                        u32 floor_mv[2])
{
    struct agx_adt_prop p;
    u64 ncols, n;
    u32 c, k;
    int rc;

    rc = agx_adt_find_prop(blob, blob_len, "/arm-io/sgx", prop_name, &p);
    if (rc)
        return rc;
    if (p.size < 16)
        return -EINVAL;
    ncols = get_unaligned_le64(p.data);
    n = get_unaligned_le64(p.data + 8);
    if (ncols < 1 || ncols > 2 || n < 1 || n > AGX_PERF_MAX)
        return -EINVAL;
    if (p.size < (2 + ncols * (2 * n + 1)) * 8)
        return -EINVAL;

    for (k = 0; k < (u32)n; k++)
        freqs[k] = (u32)get_unaligned_le64(p.data + (3 + 2 * k) * 8);

    for (c = 0; c < (u32)ncols; c++) {
        for (k = 0; k < (u32)n; k++) {
            u64 uv = get_unaligned_le64(p.data + (2 + c * 2 * n + 2 * k) * 8);
            volt[c][k] = (u32)(uv / 1000ULL);
        }
        floor_mv[c] = (u32)(get_unaligned_le64(p.data + (2 + ncols * 2 * n + c) * 8) / 1000ULL);
    }

    *ncols_out = (u32)ncols;
    *nstates_out = (u32)n;
    return 0;
}

int agx_adt_parse_sgx(const u8 *blob, size_t blob_len, struct agx_sgx_adt *out)
{
    struct agx_adt_prop p;
    u32 num_m1, t, s;
    u32 cs_ncols = 0, cs_n = 0;
    u32 cs_freqs[AGX_PERF_MAX], cs_volt[2][AGX_PERF_MAX], cs_floor[2];
    int rc;

    memset(out, 0, sizeof(*out));

    rc = adt_read_u32(blob, blob_len, "/chosen", "chip-id", &out->chip_id);
    if (rc)
        return rc;

    if (agx_adt_find_prop(blob, blob_len, "/arm-io/sgx", "reg", &p) == 0 && p.size >= 16) {
        out->sgx_reg_pa = adt_translate_arm_io(blob, blob_len, get_unaligned_le64(p.data));
        out->sgx_reg_size = get_unaligned_le64(p.data + 8);
    }
    if (agx_adt_find_prop(blob, blob_len, "/arm-io/gfx-asc", "reg", &p) == 0 && p.size >= 8)
        out->gfx_asc_pa = adt_translate_arm_io(blob, blob_len, get_unaligned_le64(p.data));
    if (agx_adt_find_prop(blob, blob_len, "/arm-io/gfx1-asc", "reg", &p) == 0 && p.size >= 8)
        out->gfx1_asc_pa = adt_translate_arm_io(blob, blob_len, get_unaligned_le64(p.data));

    rc = adt_read_u64(blob, blob_len, "/arm-io/sgx", "gfx-shared-region-base", &out->gfx_shared_region_base);
    if (rc) return rc;
    rc = adt_read_u64(blob, blob_len, "/arm-io/sgx", "gfx-shared-region-size", &out->gfx_shared_region_size);
    if (rc) return rc;
    rc = adt_read_u64(blob, blob_len, "/arm-io/sgx", "gfx-shared-l2-region-base", &out->gfx_shared_l2_region_base);
    if (rc) return rc;
    rc = adt_read_u64(blob, blob_len, "/arm-io/sgx", "gfx-handoff-base", &out->gfx_handoff_base);
    if (rc) return rc;
    if (adt_read_u64(blob, blob_len, "/arm-io/sgx", "gfx-handoff-size", &out->gfx_handoff_size))
        out->gfx_handoff_size = 0x4000;
    rc = adt_read_u64(blob, blob_len, "/arm-io/sgx", "gpu-region-base", &out->gpu_region_base);
    if (rc) return rc;
    if (adt_read_u64(blob, blob_len, "/arm-io/sgx", "gpu-region-size", &out->gpu_region_size))
        out->gpu_region_size = 0x4000;

    rc = adt_read_u32(blob, blob_len, "/arm-io/sgx", "gpu-num-perf-states", &num_m1);
    if (rc) return rc;
    rc = adt_read_u32(blob, blob_len, "/arm-io/sgx", "perf-state-table-count", &out->ntables);
    if (rc) return rc;
    out->nstates = num_m1 + 1;
    if (out->nstates < 1 || out->nstates > AGX_PERF_MAX ||
        out->ntables < 1 || out->ntables > AGX_PERF_MAX)
        return -EINVAL;

    rc = adt_read_u32(blob, blob_len, "/arm-io/sgx", "gpu-perf-base-pstate", &out->gpu_perf_base_pstate);
    if (rc) return rc;
    rc = adt_read_u32(blob, blob_len, "/arm-io/sgx", "perf-state-count", &out->perf_state_count);
    if (rc) return rc;
    rc = adt_read_u32(blob, blob_len, "/arm-io/sgx", "gpu-pwr-sample-period-aic-clks", &out->pwr_sample_period_aic_clks);
    if (rc) return rc;
    rc = adt_read_u32(blob, blob_len, "/arm-io/sgx", "gpu-power-sample-period", &out->gpu_power_sample_period);
    if (rc) return rc;

    rc = agx_adt_find_prop(blob, blob_len, "/arm-io/sgx", "perf-states", &p);
    if (rc) return rc;
    if (p.size < out->nstates * out->ntables * 8U)
        return -EINVAL;
    for (t = 0; t < out->ntables; t++) {
        for (s = 0; s < out->nstates; s++) {
            u32 idx = (t * out->nstates + s) * 8U;
            u32 freq = get_unaligned_le32(p.data + idx);
            u32 mv = get_unaligned_le32(p.data + idx + 4);
            if (t == 0)
                out->freqs[s] = freq;
            out->volt[t][s] = mv;
        }
    }

    rc = parse_domain(blob, blob_len, "afr-perf-states",
                      &out->afr_ncols, &out->afr_nstates,
                      out->afr_freqs, out->afr_volt, out->afr_floor);
    if (rc)
        return rc;
    out->sram_floor = out->afr_floor[0];

    if (parse_domain(blob, blob_len, "cs-perf-states",
                     &cs_ncols, &cs_n, cs_freqs, cs_volt, cs_floor) == 0) {
        if (cs_floor[0] != out->sram_floor)
            return -EINVAL;
    }

    if (agx_adt_find_prop(blob, blob_len, "/arm-io/aon-ptd", "ptd_data_table", &p) == 0) {
        out->aon_ptd_table = p.data;
        out->aon_ptd_len = p.size;
    }

    return 0;
}
