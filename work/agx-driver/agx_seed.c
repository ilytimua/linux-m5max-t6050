// SPDX-License-Identifier: GPL-2.0-only
/*
 * G17X firmware seed closure builder (roots, main configs, status records, sparse + InitData).
 *
 * Seed layout, channel addresses and sparse pages: Derived from Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only).
 */
#include "agx_g17x.h"

#define ROOT_PRIMARY_SIZE   0xB8U
#define ROOT_SECONDARY_SIZE 0xC8U
#define MAIN_CONFIG_SIZE    0x600U
#define STATUS_RECORD_SIZE  0x80U

struct chan_spec {
    u64 s0, s1, s2, ring;
};

static const struct chan_spec primary_channels[17] = {
    {0xFFFFFC20000200C0ULL, 0xFFFFFC20000200D0ULL, 0xFFFFFC20000200E0ULL, 0xFFFFFC20C0799640ULL},
    {0xFFFFFC20000201C0ULL, 0xFFFFFC20000201D0ULL, 0xFFFFFC20000201E0ULL, 0xFFFFFC20C079F640ULL},
    {0xFFFFFC20000202C0ULL, 0xFFFFFC20000202D0ULL, 0xFFFFFC20000202E0ULL, 0xFFFFFC20C07A5640ULL},
    {0xFFFFFC2000020080ULL, 0xFFFFFC2000020090ULL, 0xFFFFFC20000200A0ULL, 0xFFFFFC20C0797E40ULL},
    {0xFFFFFC2000020180ULL, 0xFFFFFC2000020190ULL, 0xFFFFFC20000201A0ULL, 0xFFFFFC20C079DE40ULL},
    {0xFFFFFC2000020280ULL, 0xFFFFFC2000020290ULL, 0xFFFFFC20000202A0ULL, 0xFFFFFC20C07A3E40ULL},
    {0xFFFFFC2000020040ULL, 0xFFFFFC2000020050ULL, 0xFFFFFC2000020060ULL, 0xFFFFFC20C0796640ULL},
    {0xFFFFFC2000020140ULL, 0xFFFFFC2000020150ULL, 0xFFFFFC2000020160ULL, 0xFFFFFC20C079C640ULL},
    {0xFFFFFC2000020240ULL, 0xFFFFFC2000020250ULL, 0xFFFFFC2000020260ULL, 0xFFFFFC20C07A2640ULL},
    {0xFFFFFC2000020000ULL, 0xFFFFFC2000020010ULL, 0xFFFFFC2000020020ULL, 0xFFFFFC20C0794E40ULL},
    {0xFFFFFC2000020100ULL, 0xFFFFFC2000020110ULL, 0xFFFFFC2000020120ULL, 0xFFFFFC20C079AE40ULL},
    {0xFFFFFC2000020200ULL, 0xFFFFFC2000020210ULL, 0xFFFFFC2000020220ULL, 0xFFFFFC20C07A0E40ULL},
    {0xFFFFFC2000020300ULL, 0xFFFFFC2000020310ULL, 0xFFFFFC2000020320ULL, 0xFFFFFC20C07A7300ULL},
    {0xFFFFFC200002F1C0ULL, 0xFFFFFC200002F440ULL, 0xFFFFFC200002F200ULL, 0xFFFFFC2000033C40ULL},
    {0xFFFFFC200002F3C0ULL, 0xFFFFFC20000D5C40ULL, 0xFFFFFC200002F400ULL, 0xFFFFFC20000DEC40ULL},
    {0xFFFFFC200005C440ULL, 0ULL, 0ULL, 0ULL},
    {0ULL, 0ULL, 0ULL, 0ULL},
};

static const struct chan_spec secondary_channels[17] = {
    {0ULL, 0ULL, 0ULL, 0ULL}, {0ULL, 0ULL, 0ULL, 0ULL}, {0ULL, 0ULL, 0ULL, 0ULL},
    {0ULL, 0ULL, 0ULL, 0ULL}, {0ULL, 0ULL, 0ULL, 0ULL}, {0ULL, 0ULL, 0ULL, 0ULL},
    {0ULL, 0ULL, 0ULL, 0ULL}, {0ULL, 0ULL, 0ULL, 0ULL}, {0ULL, 0ULL, 0ULL, 0ULL},
    {0ULL, 0ULL, 0ULL, 0ULL}, {0ULL, 0ULL, 0ULL, 0ULL}, {0ULL, 0ULL, 0ULL, 0ULL},
    {0xFFFFFC2000197700ULL, 0xFFFFFC2000197710ULL, 0xFFFFFC2000197720ULL, 0xFFFFFC20C07AB7C0ULL},
    {0xFFFFFC20000E3480ULL, 0xFFFFFC20000E3700ULL, 0xFFFFFC20000E34C0ULL, 0xFFFFFC20000E7F00ULL},
    {0xFFFFFC20000E3680ULL, 0xFFFFFC2000189F00ULL, 0xFFFFFC20000E36C0ULL, 0xFFFFFC2000192F00ULL},
    {0xFFFFFC2000110700ULL, 0ULL, 0ULL, 0ULL},
    {0ULL, 0ULL, 0ULL, 0ULL},
};

static int write_va_bytes(agx_va_lookup_fn lookup, void *ctx, u64 va, const void *src, size_t len)
{
    const u8 *p = (const u8 *)src;

    while (len > 0) {
        u64 page_va = va & ~((u64)AGX_PAGE_SIZE - 1ULL);
        size_t off = (size_t)(va - page_va);
        size_t chunk = AGX_PAGE_SIZE - off;
        void *page = lookup(ctx, page_va);

        if (!page)
            return -EFAULT;
        if (chunk > len)
            chunk = len;
        memcpy((u8 *)page + off, p, chunk);
        va += chunk;
        p += chunk;
        len -= chunk;
    }
    return 0;
}

int agx_build_root(bool secondary, u64 region_08, u64 main_config, u64 region_20,
                   u32 instance_index, u64 address_a8, u64 address_b0,
                   u64 sec_b8, u64 sec_c0, u8 *out, size_t out_len)
{
    static const u16 version[4] = { 0x04C0U, 0x8728U, 0x4339U, 0x0C8EU };
    static const struct { u8 shift; u16 count; } levels[3] = {
        { 36, 64 }, { 25, 2048 }, { 14, 2048 },
    };
    size_t sz = secondary ? ROOT_SECONDARY_SIZE : ROOT_PRIMARY_SIZE;
    u32 i;

    if (out_len < sz)
        return -EINVAL;
    memset(out, 0, sz);

    for (i = 0; i < 4; i++)
        put_unaligned_le16(version[i], out + i * 2U);
    put_unaligned_le64(region_08, out + 0x08);
    put_unaligned_le64(main_config, out + 0x18);
    put_unaligned_le64(region_20, out + 0x20);
    put_unaligned_le32(instance_index, out + 0x28);
    put_unaligned_le32(1U, out + 0x2C);
    put_unaligned_le16(AGX_PAGE_SIZE, out + 0x30);
    out[0x32] = 14;
    out[0x33] = 3;

    for (i = 0; i < 3; i++) {
        u8 *d = out + 0x34 + i * 0x20U;
        u64 mask = ((u64)(levels[i].count - 1U)) << levels[i].shift;
        d[0] = 8;
        d[1] = 14;
        d[2] = 14;
        d[3] = levels[i].shift;
        put_unaligned_le16(levels[i].count, d + 0x04);
        put_unaligned_le16(AGX_PAGE_SIZE, d + 0x06);
        put_unaligned_le64(1ULL, d + 0x08);
        put_unaligned_le64(0x000003FFFFFFC000ULL, d + 0x10);
        put_unaligned_le64(mask, d + 0x18);
    }

    put_unaligned_le64(address_a8, out + 0xA8);
    put_unaligned_le64(address_b0, out + 0xB0);
    if (secondary) {
        put_unaligned_le64(sec_b8, out + 0xB8);
        put_unaligned_le64(sec_c0, out + 0xC0);
    }
    return 0;
}

int agx_build_main_config(bool secondary, u64 hwdata_va, u64 repeated_va,
                          u64 sec_481_va, u8 *out, size_t out_len)
{
    static const u64 primary_addr_array[5] = {
        0xFFFFFC20C078A880ULL, 0xFFFFFC20C078B4C0ULL, 0xFFFFFC20C078C540ULL,
        0xFFFFFC20C0794500ULL, 0xFFFFFC20C0794580ULL,
    };
    static const struct { u64 addr; u32 val; u32 kind; } pri_triples[3] = {
        { 0xFFFFFC20C07E0000ULL, 0x1838000U, 0x72U },
        { 0xFFFFFC20015E8000ULL, 0x1840000U, 0x72U },
        { 0ULL, 0U, 0U }, /* slot 2 overridden below */
    };
    const struct chan_spec *chans = secondary ? secondary_channels : primary_channels;
    u32 i;

    if (out_len < MAIN_CONFIG_SIZE)
        return -EINVAL;
    memset(out, 0, MAIN_CONFIG_SIZE);

    put_unaligned_le64(hwdata_va, out + 0x00);
    put_unaligned_le64(repeated_va, out + 0x08);
    put_unaligned_le64(repeated_va, out + 0x10);

    for (i = 0; i < 17; i++) {
        u8 *c = out + 0x20 + i * 0x20U;
        put_unaligned_le64(chans[i].s0, c + 0x00);
        put_unaligned_le64(chans[i].s1, c + 0x08);
        put_unaligned_le64(chans[i].s2, c + 0x10);
        put_unaligned_le64(chans[i].ring, c + 0x18);
    }

    if (!secondary) {
        for (i = 0; i < 5; i++)
            put_unaligned_le64(primary_addr_array[i], out + 0x254 + i * 8U);
        for (i = 0; i < 3; i++) {
            u64 addr = (i == 2) ? 0xFFFFFC20015F0000ULL : pri_triples[i].addr;
            u32 val = (i == 2) ? 0U : pri_triples[i].val;
            u32 kind = (i == 2) ? 0U : pri_triples[i].kind;
            u8 *t = out + 0x2D0 + i * 0x10U;
            put_unaligned_le64(addr, t + 0x00);
            put_unaligned_le32(val, t + 0x08);
            put_unaligned_le32(kind, t + 0x0C);
        }
        put_unaligned_le32(0U, out + 0x300);
        put_unaligned_le32(0xFFU, out + 0x3E0);
        put_unaligned_le64(0ULL, out + 0x481);
        put_unaligned_le32(0x15U, out + 0x4C0);
    } else {
        for (i = 0; i < 2; i++) {
            u8 *t = out + 0x2D0 + i * 0x10U;
            put_unaligned_le64(0ULL, t + 0x00);
            put_unaligned_le32(pri_triples[i].val, t + 0x08);
            put_unaligned_le32(pri_triples[i].kind, t + 0x0C);
        }
        put_unaligned_le32(0x0CU, out + 0x300);
        put_unaligned_le32(0U, out + 0x3E0);
        put_unaligned_le64(sec_481_va, out + 0x481);
        put_unaligned_le32(0x2AU, out + 0x4C0);
    }
    return 0;
}

int agx_populate_firmware_seed(const struct agx_sgx_adt *sgx,
                               const struct agx_leakage *lk,
                               const struct agx_power_tables *pwr,
                               u64 boot_time,
                               agx_va_lookup_fn lookup, void *lookup_ctx)
{
    static const struct agx_region_record regions[4] = {
        { 0x100U, 0x1848000U, 0x72U, 0xFFFFFC20C07F8000ULL, 0x800U, 0x40U, 0U },
        { 0x000U, 0x1870000U, 0x72U, 0xFFFFFC20C0820000ULL, 0x800U, 0x40U, 1U },
        { 0x000U, 0x1898000U, 0x72U, 0xFFFFFC20C0848000ULL, 0x800U, 0x40U, 2U },
        { 0x000U, 0x18C0000U, 0x72U, 0xFFFFFC20C0880000ULL, 0x800U, 0x40U, 3U },
    };
    static const u64 status_vas[3] = {
        0xFFFFFC200002F180ULL,
        0xFFFFFC2000020340ULL,
        0xFFFFFC20000E3440ULL,
    };
    const struct agx_page_run *sparse;
    size_t n_sparse, i;
    struct agx_hwdata_host hw_host;
    struct agx_obj481_host ob_host;
    u8 tmp[MAIN_CONFIG_SIZE];
    u8 status[STATUS_RECORD_SIZE];
    u8 *hwbuf;
    u8 *obbuf;
    u64 ap_va = AGX_AP_WORD_VA;
    int rc;

    hwbuf = agx_zalloc(AGX_HWDATA_SIZE);
    obbuf = agx_zalloc(AGX_OBJ481_SIZE);
    if (!hwbuf || !obbuf) {
        agx_free(hwbuf);
        agx_free(obbuf);
        return -ENOMEM;
    }

    /* 1. G17G 27.3 sparse + auxiliary + region_20 constants */
    sparse = agx_chip_sparse_page_runs(&n_sparse);
    for (i = 0; i < n_sparse; i++) {
        rc = write_va_bytes(lookup, lookup_ctx, sparse[i].page_va + sparse[i].off,
                            sparse[i].data, sparse[i].len);
        if (rc)
            goto out;
    }

    /* 2. Primary & secondary roots */
    agx_build_root(false, AGX_REGION_08_VA, AGX_PRIMARY_MAIN_VA, AGX_REGION_20_VA,
                   0U, status_vas[0], status_vas[1], 0ULL, 0ULL, tmp, sizeof(tmp));
    rc = write_va_bytes(lookup, lookup_ctx, AGX_PRIMARY_ROOT_VA, tmp, ROOT_PRIMARY_SIZE);
    if (rc) goto out;

    agx_build_root(true, AGX_REGION_08_VA, AGX_SECONDARY_MAIN_VA, AGX_REGION_20_VA,
                   1U, status_vas[2], 0ULL, 0xFFFFFC200002EA80ULL, 0xFFFFFC2000197740ULL,
                   tmp, sizeof(tmp));
    rc = write_va_bytes(lookup, lookup_ctx, AGX_SECONDARY_ROOT_VA, tmp, ROOT_SECONDARY_SIZE);
    if (rc) goto out;

    /* 3. HWDATA + Primary & Secondary main configs */
    memset(&hw_host, 0, sizeof(hw_host));
    hw_host.header_address_20 = 0x2FFFFFF8000ULL;
    hw_host.header_address_28 = 0xFFFFFC2181400000ULL;
    memcpy(hw_host.regions, regions, sizeof(regions));
    hw_host.address_27d8 = 0xFFFFFC20015E0000ULL;
    hw_host.address_27e0 = 0xFFFFFC20015D8000ULL;
    hw_host.fa0 = AGX_HWDATA_FA0_VA;
    hw_host.ksm_host_mode = 0U;

    rc = agx_build_hwdata(sgx, &hw_host, pwr, hwbuf, AGX_HWDATA_SIZE);
    if (rc) goto out;
    rc = write_va_bytes(lookup, lookup_ctx, AGX_HWDATA_VA, hwbuf, AGX_HWDATA_SIZE);
    if (rc) goto out;

    agx_build_main_config(false, AGX_HWDATA_VA, 0xFFFFFC20C0794E00ULL, 0ULL, tmp, sizeof(tmp));
    rc = write_va_bytes(lookup, lookup_ctx, AGX_PRIMARY_MAIN_VA, tmp, MAIN_CONFIG_SIZE);
    if (rc) goto out;

    agx_build_main_config(true, AGX_HWDATA_VA, 0xFFFFFC20C0794E00ULL, AGX_OBJ481_VA, tmp, sizeof(tmp));
    rc = write_va_bytes(lookup, lookup_ctx, AGX_SECONDARY_MAIN_VA, tmp, MAIN_CONFIG_SIZE);
    if (rc) goto out;

    /* 4. Status records */
    memset(status, 0, sizeof(status));
    put_unaligned_le32(1U, status + 0x04);
    for (i = 0; i < 3; i++) {
        rc = write_va_bytes(lookup, lookup_ctx, status_vas[i], status, sizeof(status));
        if (rc) goto out;
    }

    /* 5. AP busy word pointer (value at AGX_AP_WORD_VA stays 0 = idle) */
    rc = write_va_bytes(lookup, lookup_ctx, 0xFFFFFC200002EA80ULL + 0x788ULL, &ap_va, sizeof(ap_va));
    if (rc) goto out;

    /* 6. Cold secondary +0x481 object */
    ob_host.addr_8284 = AGX_OBJ481_8284_VA;
    ob_host.addr_11a4c = AGX_OBJ481_11A4C_VA;
    ob_host.boot_time = boot_time;
    rc = agx_build_obj481(sgx, &ob_host, lk, pwr->max_power, obbuf, AGX_OBJ481_SIZE);
    if (rc) goto out;
    rc = write_va_bytes(lookup, lookup_ctx, AGX_OBJ481_VA, obbuf, AGX_OBJ481_SIZE);
out:
    agx_free(hwbuf);
    agx_free(obbuf);
    return rc;
}
