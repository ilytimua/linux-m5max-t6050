// SPDX-License-Identifier: GPL-2.0-only
/*
 * G17X UAT page-table, reserved-region, and firmware-seed manager.
 *
 * Firmware mapping policy: Derived from Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only).
 */
#include <linux/io.h>
#include <linux/mm.h>
#include <linux/slab.h>
#include <linux/sort.h>
#include <clocksource/arm_arch_timer.h>

#include "agx_g17x.h"

static inline u64 uat_leaf_pte(u64 pa, u32 attr, u32 ap, u32 ng, u32 uxn)
{
    return (pa & 0x0000FFFFFFFFC000ULL) |
           (1ULL << 55) |           /* OS = 1 */
           ((u64)uxn << 54) |      /* UXN */
           ((u64)ng << 11) |       /* nG */
           (1ULL << 10) |          /* AF = 1 */
           ((u64)ap << 6) |        /* AP */
           ((u64)attr << 2) |      /* AttrIndex */
           3ULL;                   /* VALID=1, TYPE=1 */
}

static inline u64 uat_ram_pte(u64 pa, u32 flag_class)
{
    /* 0=shared_exec, 1=shared_uxn, 2=normal_uxn */
    u32 attr = (flag_class == 2U) ? 0U : 2U;
    u32 uxn = (flag_class == 0U) ? 0U : 1U;
    return uat_leaf_pte(pa, attr, 1U, 0U, uxn);
}

static inline u64 uat_io_pte(u64 pa, u32 word_20)
{
    return uat_leaf_pte(pa, 1U, 1U, 0U, (word_20 == 0U) ? 0U : 1U);
}

static inline u64 uat_ctx0_pte(u64 pa, bool uxn)
{
    return uat_leaf_pte(pa, 2U, 2U, 1U, uxn ? 1U : 0U);
}

void agx_dc_civac_range(const void *addr, size_t len)
{
    u64 ctr, step, p, end;

    if (!len)
        return;
    asm volatile("mrs %0, ctr_el0" : "=r"(ctr));
    step = 4ULL << ((ctr >> 16) & 0xFULL);
    p = (u64)addr & ~(step - 1ULL);
    end = (u64)addr + len;
    for (; p < end; p += step)
        asm volatile("dc civac, %0" :: "r"(p) : "memory");
    dsb(sy);
    isb();
}

static void *alloc_pt_page(struct agx_uat *uat, u64 *pa_out)
{
    struct page *pg;
    void *ka;

    if (uat->n_pt >= AGX_MAX_PT_PAGES)
        return NULL;
    pg = alloc_page(GFP_KERNEL | __GFP_ZERO);
    if (!pg)
        return NULL;
    ka = page_address(pg);
    *pa_out = page_to_phys(pg);
    uat->pt_pages[uat->n_pt] = pg;
    uat->pt_kaddrs[uat->n_pt] = ka;
    uat->n_pt++;
    return ka;
}

static struct agx_ram_page *find_ram_page(const struct agx_uat *uat, u64 page_va, bool sorted)
{
    u32 i;

    if (!sorted) {
        for (i = 0; i < uat->n_ram; i++) {
            if (uat->ram[i].va == page_va)
                return &uat->ram[i];
        }
        return NULL;
    }

    {
        u32 lo = 0, hi = uat->n_sorted;
        while (lo < hi) {
            u32 mid = lo + (hi - lo) / 2U;
            if (uat->ram[mid].va < page_va)
                lo = mid + 1U;
            else if (uat->ram[mid].va > page_va)
                hi = mid;
            else
                return &uat->ram[mid];
        }
    }
    for (i = uat->n_sorted; i < uat->n_ram; i++) {
        if (uat->ram[i].va == page_va)
            return &uat->ram[i];
    }
    return NULL;
}

static void *uat_lookup_kaddr(void *ctx, u64 page_va)
{
    struct agx_ram_page *rp = find_ram_page((const struct agx_uat *)ctx, page_va, true);
    return rp ? rp->kaddr : NULL;
}

static int add_ram_run(struct agx_uat *uat, u64 va, u32 count, u32 flag_class)
{
    u32 i;

    for (i = 0; i < count; i++) {
        u64 page_va = va + (u64)i * AGX_PAGE_SIZE;
        struct agx_ram_page *dup = find_ram_page(uat, page_va, false);
        struct page *pg;

        if (dup) {
            if (dup->flag_class != flag_class)
                return -EINVAL;
            continue;
        }
        if (uat->n_ram >= AGX_MAX_RAM_PAGES)
            return -ENOMEM;
        pg = alloc_page(GFP_KERNEL | __GFP_ZERO);
        if (!pg)
            return -ENOMEM;
        uat->ram[uat->n_ram].va = page_va;
        uat->ram[uat->n_ram].pa = page_to_phys(pg);
        uat->ram[uat->n_ram].flag_class = flag_class;
        uat->ram[uat->n_ram].pg = pg;
        uat->ram[uat->n_ram].kaddr = page_address(pg);
        uat->n_ram++;
    }
    return 0;
}

static int cmp_ram_page(const void *a, const void *b)
{
    const struct agx_ram_page *pa = a;
    const struct agx_ram_page *pb = b;

    if (pa->va < pb->va) return -1;
    if (pa->va > pb->va) return 1;
    return 0;
}

static void *pa_to_kaddr_pt(const struct agx_uat *uat, u64 pa)
{
    u32 i;

    for (i = 0; i < uat->n_pt; i++) {
        if (page_to_phys(uat->pt_pages[i]) == pa)
            return uat->pt_kaddrs[i];
    }
    return NULL;
}

static int map_into_l2(struct agx_uat *uat, u64 *l2_tbl, u64 va, u64 leaf_pte)
{
    u32 l2_idx = (u32)((va >> 25) & 2047ULL);
    u32 l3_idx = (u32)((va >> 14) & 2047ULL);
    u64 *l3_tbl;

    if (l2_tbl[l2_idx] == 0ULL) {
        u64 l3_pa = 0;
        l3_tbl = alloc_pt_page(uat, &l3_pa);
        if (!l3_tbl)
            return -ENOMEM;
        l2_tbl[l2_idx] = l3_pa | 3ULL;
    } else {
        l3_tbl = pa_to_kaddr_pt(uat, l2_tbl[l2_idx] & 0x0000FFFFFFFFC000ULL);
        if (!l3_tbl)
            return -EFAULT;
    }
    l3_tbl[l3_idx] = leaf_pte;
    return 0;
}

static int map_into_l1(struct agx_uat *uat, u64 *l1_tbl, u64 va, u64 leaf_pte)
{
    u32 l1_idx = (u32)((va >> 36) & 63ULL);
    u64 *l2_tbl;

    if (l1_tbl[l1_idx] == 0ULL) {
        u64 l2_pa = 0;
        l2_tbl = alloc_pt_page(uat, &l2_pa);
        if (!l2_tbl)
            return -ENOMEM;
        l1_tbl[l1_idx] = l2_pa | 3ULL;
    } else {
        l2_tbl = pa_to_kaddr_pt(uat, l1_tbl[l1_idx] & 0x0000FFFFFFFFC000ULL);
        if (!l2_tbl)
            return -EFAULT;
    }
    return map_into_l2(uat, l2_tbl, va, leaf_pte);
}

int agx_uat_init(struct agx_g17x_dev *gdev)
{
    static const u64 dyn_vas[3] = {
        0xFFFFFC20C07F8000ULL, 0xFFFFFC20C0820000ULL, 0xFFFFFC20C0848000ULL,
    };
    static const struct { u64 low; u64 high; u32 count; bool uxn; } ctx0_runs[10] = {
        { 0x7200000000ULL, 0xFFFFFC20C0018000ULL, 37U,  false },
        { 0x7200098000ULL, 0xFFFFFC20C00B0000ULL, 129U, false },
        { 0x72002A0000ULL, 0xFFFFFC20C02B8000ULL, 38U,  false },
        { 0x7200340000ULL, 0xFFFFFC20C0358000ULL, 61U,  false },
        { 0x7201838000ULL, 0xFFFFFC20015E8000ULL, 1U,   true  },
        { 0x7201840000ULL, 0xFFFFFC20015F0000ULL, 1U,   true  },
        { 0x7201848000ULL, 0xFFFFFC20C07F8000ULL, 8U,   true  },
        { 0x7201870000ULL, 0xFFFFFC20C0820000ULL, 8U,   true  },
        { 0x7201898000ULL, 0xFFFFFC20C0848000ULL, 8U,   true  },
        { 0x72018C0000ULL, 0xFFFFFC20C0880000ULL, 8U,   true  },
    };
    struct agx_uat *uat = &gdev->uat;
    const struct agx_ram_run_desc *stable;
    const struct agx_reg_record *regs;
    size_t n_stable, n_regs, i;
    u64 *ctx0_low, *l2_tbl, *gpu_reg;
    void *ctx0_high;
    u64 fw_magic, magic_ap;
    u32 j;
    int rc;

    BUILD_BUG_ON(PAGE_SIZE != AGX_PAGE_SIZE);

    uat->ram = kcalloc(AGX_MAX_RAM_PAGES, sizeof(*uat->ram), GFP_KERNEL);
    uat->pt_pages = kcalloc(AGX_MAX_PT_PAGES, sizeof(*uat->pt_pages), GFP_KERNEL);
    uat->pt_kaddrs = kcalloc(AGX_MAX_PT_PAGES, sizeof(*uat->pt_kaddrs), GFP_KERNEL);
    if (!uat->ram || !uat->pt_pages || !uat->pt_kaddrs)
        return -ENOMEM;

    uat->gpu_region_pa = gdev->adt.gpu_region_base;
    uat->shared_l2_pa = gdev->adt.gfx_shared_l2_region_base;
    uat->handoff_pa = gdev->adt.gfx_handoff_base;
    uat->fw_root_pa[0] = gdev->adt.gfx_shared_region_base;
    uat->fw_root_pa[1] = gdev->adt.gfx_shared_region_base + (gdev->adt.gfx_shared_region_size / 2ULL);

    uat->gpu_region_va = memremap(uat->gpu_region_pa, AGX_PAGE_SIZE, MEMREMAP_WB);
    uat->shared_l2_va = memremap(uat->shared_l2_pa, AGX_PAGE_SIZE, MEMREMAP_WB);
    uat->handoff_va = memremap(uat->handoff_pa, AGX_PAGE_SIZE, MEMREMAP_WB);
    uat->fw_root_va[0] = memremap(uat->fw_root_pa[0], AGX_PAGE_SIZE, MEMREMAP_WB);
    uat->fw_root_va[1] = memremap(uat->fw_root_pa[1], AGX_PAGE_SIZE, MEMREMAP_WB);
    if (!uat->gpu_region_va || !uat->shared_l2_va || !uat->handoff_va ||
        !uat->fw_root_va[0] || !uat->fw_root_va[1])
        return -ENOMEM;

    /* Allocate 623 RAM pages */
    stable = agx_chip_stable_ram_runs(&n_stable);
    for (i = 0; i < n_stable; i++) {
        rc = add_ram_run(uat, stable[i].va, stable[i].page_count, stable[i].flag_class);
        if (rc) return rc;
    }
    for (i = 0; i < 3; i++) {
        rc = add_ram_run(uat, dyn_vas[i], 6U, 2U);
        if (rc) return rc;
    }
    rc = add_ram_run(uat, AGX_OBJ481_VA, AGX_OBJ481_PAGES, 2U);
    if (rc) return rc;
    rc = add_ram_run(uat, AGX_HWDATA_FA0_VA, 1U, 2U);
    if (rc) return rc;
    rc = add_ram_run(uat, AGX_OBJ481_11A4C_VA, AGX_OBJ481_11A4C_PAGES, 2U);
    if (rc) return rc;
    rc = add_ram_run(uat, AGX_AP_WORD_VA, 1U, 2U);
    if (rc) return rc;

    if (uat->n_ram != 623U) {
        dev_err(gdev->dev, "unexpected RAM page count %u (expected 623)\n", uat->n_ram);
        return -EINVAL;
    }
    sort(uat->ram, uat->n_ram, sizeof(*uat->ram), cmp_ram_page, NULL);
    uat->n_sorted = uat->n_ram;

    /* Populate all firmware seed objects in RAM pages */
    rc = agx_populate_firmware_seed(&gdev->adt, &gdev->leakage, &gdev->power,
                                    arch_timer_read_counter(), uat_lookup_kaddr, uat);
    if (rc)
        return rc;

    /* Map RAM + I/O into common L2 */
    memset(uat->shared_l2_va, 0, AGX_PAGE_SIZE);
    l2_tbl = (u64 *)uat->shared_l2_va;
    uat->high_index = (u32)((AGX_PRIMARY_ROOT_VA >> 36) & 63ULL);

    for (j = 0; j < uat->n_ram; j++) {
        if (((uat->ram[j].va >> 36) & 63ULL) != uat->high_index)
            return -EINVAL;
        rc = map_into_l2(uat, l2_tbl, uat->ram[j].va,
                         uat_ram_pte(uat->ram[j].pa, uat->ram[j].flag_class));
        if (rc) return rc;
    }

    regs = agx_chip_reg_records(&n_regs);
    for (i = 0; i < n_regs; i++) {
        u64 pa0 = regs[i].field_00;
        u64 va0 = regs[i].field_08;
        u32 sz = regs[i].word_10;
        u32 elem = regs[i].word_14;
        u64 start_va, end_va, start_pa, va;

        if (!pa0 && !va0 && !sz)
            continue;
        start_va = va0 & ~((u64)AGX_PAGE_SIZE - 1ULL);
        start_pa = pa0 & ~((u64)AGX_PAGE_SIZE - 1ULL);
        end_va = (va0 + sz + AGX_PAGE_SIZE - 1ULL) & ~((u64)AGX_PAGE_SIZE - 1ULL);

        for (va = start_va; va < end_va; va += AGX_PAGE_SIZE) {
            u64 off = va - start_va;
            u64 pa = start_pa + off;
            if (i == AGX_AFR_SLOT && pa0 == AGX_AFR_PA && elem && (sz % elem) == 0U)
                pa = AGX_AFR_PA + (off / elem) * AGX_AFR_STRIDE + (off % elem);
            rc = map_into_l2(uat, l2_tbl, va, uat_io_pte(pa, regs[i].word_20));
            if (rc) return rc;
        }
    }

    /* Context 0 low & high roots */
    ctx0_low = alloc_pt_page(uat, &uat->ctx0_low_root_pa);
    ctx0_high = alloc_pt_page(uat, &uat->ctx0_high_root_pa);
    if (!ctx0_low || !ctx0_high)
        return -ENOMEM;
    uat->ctx0_low_kaddr = ctx0_low;

    for (i = 0; i < ARRAY_SIZE(ctx0_runs); i++) {
        for (j = 0; j < ctx0_runs[i].count; j++) {
            u64 low_va = ctx0_runs[i].low + (u64)j * AGX_PAGE_SIZE;
            u64 high_va = ctx0_runs[i].high + (u64)j * AGX_PAGE_SIZE;
            struct agx_ram_page *rp = find_ram_page(uat, high_va, true);
            if (!rp)
                return -EFAULT;
            rc = map_into_l1(uat, ctx0_low, low_va, uat_ctx0_pte(rp->pa, ctx0_runs[i].uxn));
            if (rc) return rc;
        }
    }

    /* Handoff page: preserve MAGIC_FW if present, then program G17X MAGIC_AP + +0x638=0 */
    fw_magic = get_unaligned_le64((const u8 *)uat->handoff_va + 8);
    uat->fw_magic_before = fw_magic;
    memset(uat->handoff_va, 0, AGX_PAGE_SIZE);
    magic_ap = fw_magic ? fw_magic : AGX_PPL_MAGIC_G17X;
    put_unaligned_le64(magic_ap, (u8 *)uat->handoff_va + 0x00);
    if (fw_magic)
        put_unaligned_le64(fw_magic, (u8 *)uat->handoff_va + 0x08);
    put_unaligned_le32(0xFFFFU, (u8 *)uat->handoff_va + 0x18);
    put_unaligned_le32(0U, (u8 *)uat->handoff_va + 0x638);
    put_unaligned_le64(0ULL, (u8 *)uat->handoff_va + 0x640);

    /* Context 0 TTBAT */
    gpu_reg = (u64 *)uat->gpu_region_va;
    gpu_reg[0] = (uat->ctx0_low_root_pa & ~1ULL) | 1ULL;
    gpu_reg[1] = (uat->ctx0_high_root_pa & ~1ULL) | 1ULL;

    /* Link L1[high_index] = shared_l2_pa | 3 on both firmware roots if empty */
    for (j = 0; j < 2; j++) {
        u64 *r = (u64 *)uat->fw_root_va[j];
        u64 want = uat->shared_l2_pa | AGX_L1_LINK;
        if (r[uat->high_index] == 0ULL)
            r[uat->high_index] = want;
        else if (r[uat->high_index] != want)
            dev_warn(gdev->dev, "fw root %u L1[%u] = 0x%llx (expected 0x%llx)\n",
                     j, uat->high_index, r[uat->high_index], want);
    }

    /* Clean + invalidate DCache for all firmware-visible pages */
    for (j = 0; j < uat->n_ram; j++)
        agx_dc_civac_range(uat->ram[j].kaddr, AGX_PAGE_SIZE);
    for (j = 0; j < uat->n_pt; j++)
        agx_dc_civac_range(uat->pt_kaddrs[j], AGX_PAGE_SIZE);
    agx_dc_civac_range(uat->shared_l2_va, AGX_PAGE_SIZE);
    agx_dc_civac_range(uat->gpu_region_va, AGX_PAGE_SIZE);
    agx_dc_civac_range(uat->handoff_va, AGX_PAGE_SIZE);
    agx_dc_civac_range(uat->fw_root_va[0], AGX_PAGE_SIZE);
    agx_dc_civac_range(uat->fw_root_va[1], AGX_PAGE_SIZE);

    asm volatile(
        ".arch armv8.4-a\n\t"
        "tlbi vmalle1os\n\t"
        "dsb sy\n\t"
        "isb"
        ::: "memory"
    );
    writel(0U, gdev->sgx_mmio + AGX_SGX_UAT_TLB_INV);
    wmb();

    dev_info(gdev->dev, "UAT prepared: %u RAM pages, %u PT pages, handoff=0x%llx (fw=0x%llx)\n",
             uat->n_ram, uat->n_pt, magic_ap, fw_magic);
    return 0;
}

void agx_uat_fini(struct agx_g17x_dev *gdev)
{
    struct agx_uat *uat = &gdev->uat;
    u32 i;

    if (uat->gpu_region_va) memunmap(uat->gpu_region_va);
    if (uat->shared_l2_va) memunmap(uat->shared_l2_va);
    if (uat->handoff_va) memunmap(uat->handoff_va);
    if (uat->fw_root_va[0]) memunmap(uat->fw_root_va[0]);
    if (uat->fw_root_va[1]) memunmap(uat->fw_root_va[1]);

    if (uat->ram) {
        for (i = 0; i < uat->n_ram; i++) {
            if (uat->ram[i].pg)
                __free_page(uat->ram[i].pg);
        }
        kfree(uat->ram);
    }
    if (uat->pt_pages) {
        for (i = 0; i < uat->n_pt; i++) {
            if (uat->pt_pages[i])
                __free_page(uat->pt_pages[i]);
        }
        kfree(uat->pt_pages);
    }
    kfree(uat->pt_kaddrs);
    memset(uat, 0, sizeof(*uat));
}

void *agx_uat_fw_lookup(struct agx_g17x_dev *gdev, u64 page_va)
{
    struct agx_ram_page *rp = find_ram_page(&gdev->uat, page_va & ~((u64)AGX_PAGE_SIZE - 1ULL), true);

    return rp ? rp->kaddr : NULL;
}

void *agx_uat_fw_alloc_map(struct agx_g17x_dev *gdev, u64 page_va, u32 flag_class)
{
    struct agx_uat *uat = &gdev->uat;
    u64 pva = page_va & ~((u64)AGX_PAGE_SIZE - 1ULL);
    struct agx_ram_page *existing = find_ram_page(uat, pva, true);
    struct page *pg;
    u64 pa;
    void *kaddr;
    int rc;

    if (existing)
        return existing->kaddr;

    if (((pva >> 36) & 63ULL) != uat->high_index) {
        dev_err(gdev->dev, "fw VA 0x%llx outside shared_l2 high_index %u\n", pva, uat->high_index);
        return NULL;
    }
    if (uat->n_ram >= AGX_MAX_RAM_PAGES) {
        dev_err(gdev->dev, "fw RAM page pool full (%u)\n", uat->n_ram);
        return NULL;
    }

    pg = alloc_page(GFP_KERNEL | __GFP_ZERO);
    if (!pg)
        return NULL;
    kaddr = page_address(pg);
    pa = page_to_phys(pg);

    uat->ram[uat->n_ram].va = pva;
    uat->ram[uat->n_ram].pa = pa;
    uat->ram[uat->n_ram].flag_class = flag_class;
    uat->ram[uat->n_ram].pg = pg;
    uat->ram[uat->n_ram].kaddr = kaddr;
    uat->n_ram++;

    rc = map_into_l2(uat, (u64 *)uat->shared_l2_va, pva, uat_ram_pte(pa, flag_class));
    if (rc)
        return NULL;
    agx_dc_civac_range(kaddr, AGX_PAGE_SIZE);
    return kaddr;
}

int agx_uat_fw_unmap_page(struct agx_g17x_dev *gdev, u64 page_va)
{
    struct agx_uat *uat = &gdev->uat;
    u64 pva = page_va & ~((u64)AGX_PAGE_SIZE - 1ULL);
    u64 *l2_tbl = (u64 *)uat->shared_l2_va;
    u32 l2_idx = (u32)((pva >> 25) & 2047ULL);
    u32 l3_idx = (u32)((pva >> 14) & 2047ULL);
    u64 *l3_tbl;

    if (((pva >> 36) & 63ULL) != uat->high_index)
        return -EINVAL;
    if (l2_tbl[l2_idx] == 0ULL)
        return -ENOENT;
    l3_tbl = pa_to_kaddr_pt(uat, l2_tbl[l2_idx] & 0x0000FFFFFFFFC000ULL);
    if (!l3_tbl)
        return -EFAULT;
    l3_tbl[l3_idx] = 0ULL;
    agx_dc_civac_range(&l3_tbl[l3_idx], sizeof(u64));
    return 0;
}

int agx_uat_fw_write(struct agx_g17x_dev *gdev, u64 va, const void *src, size_t len)
{
    const u8 *p = (const u8 *)src;

    while (len > 0) {
        u64 pva = va & ~((u64)AGX_PAGE_SIZE - 1ULL);
        size_t off = (size_t)(va - pva);
        size_t chunk = min_t(size_t, AGX_PAGE_SIZE - off, len);
        u8 *ka = (u8 *)agx_uat_fw_lookup(gdev, pva);

        if (!ka) {
            dev_err(gdev->dev, "fw_write unmapped VA 0x%llx\n", pva);
            return -EFAULT;
        }
        memcpy(ka + off, p, chunk);
        agx_dc_civac_range(ka + off, chunk);
        va += chunk;
        p += chunk;
        len -= chunk;
    }
    return 0;
}

int agx_uat_fw_read(struct agx_g17x_dev *gdev, u64 va, void *dst, size_t len)
{
    u8 *p = (u8 *)dst;

    while (len > 0) {
        u64 pva = va & ~((u64)AGX_PAGE_SIZE - 1ULL);
        size_t off = (size_t)(va - pva);
        size_t chunk = min_t(size_t, AGX_PAGE_SIZE - off, len);
        const u8 *ka = (const u8 *)agx_uat_fw_lookup(gdev, pva);

        if (!ka)
            return -EFAULT;
        agx_dc_civac_range(ka + off, chunk);
        memcpy(p, ka + off, chunk);
        va += chunk;
        p += chunk;
        len -= chunk;
    }
    return 0;
}

int agx_uat_ctx0_alias(struct agx_g17x_dev *gdev, u64 low_va, u64 high_va, bool uxn)
{
    struct agx_uat *uat = &gdev->uat;
    struct agx_ram_page *rp;

    rp = find_ram_page(uat, high_va & ~((u64)AGX_PAGE_SIZE - 1ULL), true);
    if (!rp)
        return -EFAULT;
    return map_into_l1(uat, uat->ctx0_low_kaddr, low_va & ~((u64)AGX_PAGE_SIZE - 1ULL),
                       uat_ctx0_pte(rp->pa, uxn));
}

void agx_uat_flush_all(struct agx_g17x_dev *gdev)
{
    struct agx_uat *uat = &gdev->uat;
    u32 j;

    for (j = 0; j < uat->n_pt; j++)
        agx_dc_civac_range(uat->pt_kaddrs[j], AGX_PAGE_SIZE);
    agx_dc_civac_range(uat->shared_l2_va, AGX_PAGE_SIZE);
    agx_dc_civac_range(uat->gpu_region_va, AGX_PAGE_SIZE);

    asm volatile(
        ".arch armv8.4-a\n\t"
        "tlbi vmalle1os\n\t"
        "dsb sy\n\t"
        "isb"
        ::: "memory"
    );
    writel(0U, gdev->sgx_mmio + AGX_SGX_UAT_TLB_INV);
    wmb();
}

void agx_uat_set_ttbat(struct agx_g17x_dev *gdev, u32 ctx_id, u64 root0_pa, u64 root1_pa)
{
    struct agx_uat *uat = &gdev->uat;
    u64 *gpu_reg = (u64 *)uat->gpu_region_va;
    u64 tlbi_arg = (u64)ctx_id << 48;

    if (root0_pa && root1_pa) {
        gpu_reg[ctx_id * 2U + 0U] = ((u64)ctx_id << 48) | (root0_pa & 0x0000FFFFFFFFC000ULL) | 1ULL;
        gpu_reg[ctx_id * 2U + 1U] = ((u64)ctx_id << 48) | (root1_pa & 0x0000FFFFFFFFC000ULL) | 1ULL;
    } else {
        gpu_reg[ctx_id * 2U + 0U] = 0ULL;
        gpu_reg[ctx_id * 2U + 1U] = 0ULL;
    }
    agx_dc_civac_range(&gpu_reg[ctx_id * 2U], 16U);

    asm volatile(
        ".arch armv8.4-a\n\t"
        "tlbi aside1os, %0\n\t"
        "dsb sy\n\t"
        "isb"
        :: "r"(tlbi_arg) : "memory"
    );
    writel(0U, gdev->sgx_mmio + AGX_SGX_UAT_TLB_INV);
    wmb();
}

u64 agx_uat_ctx_pte(u64 pa, bool writable)
{
    return uat_ctx0_pte(pa, writable);
}

/* Invalidate one context's cached translations (after a page-table change in that context). */
void agx_uat_tlb_inval_ctx(struct agx_g17x_dev *gdev, u32 ctx_id)
{
    u64 tlbi_arg = (u64)ctx_id << 48;

    asm volatile(
        ".arch armv8.4-a\n\t"
        "dsb sy\n\t"
        "tlbi aside1os, %0\n\t"
        "dsb sy\n\t"
        "isb"
        :: "r"(tlbi_arg) : "memory"
    );
    writel(0U, gdev->sgx_mmio + AGX_SGX_UAT_TLB_INV);
    wmb();
}
