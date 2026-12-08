// SPDX-License-Identifier: GPL-2.0-only
/*
 * G17X GPU address spaces (VMs), GEM objects, and the VM/GEM part of the asahi UAPI.
 *
 * Each VM owns one UAT context slot. Its low half (root0) is a three-level table of 16 KiB pages
 * (L1 bits [41:36], L2 [35:25], L3 [24:14]); its high half (root1) stays empty. Leaf classes: GPU
 * read/write (OS=1, AP=2, nG=1, UXN=1) and GPU read-only/executable (UXN=0), as characterised in
 * Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only).
 *
 * The VA range [kernel_start, kernel_end) chosen at VM creation belongs to the driver: user binds may
 * not touch it, and the driver maps its own private pages there (agx_vm_map_priv). The driver can also
 * own fixed pages in the user range (agx_vm_map_fixed), which user binds may not touch either.
 */
#include <linux/mm.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include <drm/drm_device.h>
#include <drm/drm_file.h>
#include <drm/drm_gem.h>
#include <drm/drm_gem_shmem_helper.h>
#include <drm/drm_vma_manager.h>
#include <uapi/drm/asahi_drm.h>

#include "agx_g17x.h"

#define AGX_PG_SHIFT        14
#define AGX_PG_MASK         ((u64)AGX_PAGE_SIZE - 1ULL)
#define AGX_TBL_ADDR_MASK   0x0000FFFFFFFFC000ULL
#define AGX_L3_SPAN         (1ULL << 25)
#define AGX_BO_MAX_SIZE     (4ULL << 30)
#define AGX_BIND_MAX_OPS    1024U

#define AGX_BIND_FLAGS (DRM_ASAHI_BIND_UNBIND | DRM_ASAHI_BIND_READ | \
                        DRM_ASAHI_BIND_WRITE | DRM_ASAHI_BIND_SINGLE_PAGE)
#define AGX_GEM_FLAGS  (DRM_ASAHI_GEM_WRITEBACK | DRM_ASAHI_GEM_VM_PRIVATE)

static inline struct agx_g17x_dev *to_gdev(struct drm_device *ddev)
{
    return container_of(ddev, struct agx_g17x_dev, drm);
}

static inline struct agx_file_priv *to_fpriv(struct drm_file *file)
{
    return file->driver_priv;
}

/* ---------------------------------------------------------------- GEM objects */

struct drm_gem_object *agx_gem_create_object(struct drm_device *ddev, size_t size)
{
    struct agx_bo *bo = kzalloc(sizeof(*bo), GFP_KERNEL);

    if (!bo)
        return ERR_PTR(-ENOMEM);
    /* base.base is at offset 0, so the shmem helpers' kfree(shmem) frees the whole agx_bo. */
    BUILD_BUG_ON(offsetof(struct agx_bo, base) != 0);
    return &bo->base.base;
}

/* ---------------------------------------------------------------- page tables */

static u64 *vm_alloc_table(struct agx_vm *vm, u64 *pa_out)
{
    struct agx_vm_pt_page *pt = kzalloc(sizeof(*pt), GFP_KERNEL);
    void *ka;

    if (!pt)
        return NULL;
    pt->pg = alloc_page(GFP_KERNEL | __GFP_ZERO);
    if (!pt->pg) {
        kfree(pt);
        return NULL;
    }
    list_add(&pt->node, &vm->pt_pages);
    ka = page_address(pt->pg);
    /* The zeroed table must reach memory before a descriptor points at it. */
    agx_dc_civac_range(ka, AGX_PAGE_SIZE);
    *pa_out = page_to_phys(pt->pg);
    return ka;
}

static inline u64 *table_kaddr(u64 desc)
{
    return phys_to_virt(desc & AGX_TBL_ADDR_MASK);
}

/* The L3 table that holds va's leaf, allocating missing levels if alloc. Caller holds vm->lock. */
static u64 *vm_l3(struct agx_vm *vm, u64 va, bool alloc)
{
    u64 *l1 = page_address(vm->root0_pg);
    u32 i1 = (u32)((va >> 36) & 63ULL);
    u32 i2 = (u32)((va >> 25) & 2047ULL);
    u64 *l2, *l3, pa;

    if (!l1[i1]) {
        if (!alloc)
            return NULL;
        l2 = vm_alloc_table(vm, &pa);
        if (!l2)
            return NULL;
        l1[i1] = pa | 3ULL;
        agx_dc_civac_range(&l1[i1], sizeof(u64));
    } else {
        l2 = table_kaddr(l1[i1]);
    }
    if (!l2[i2]) {
        if (!alloc)
            return NULL;
        l3 = vm_alloc_table(vm, &pa);
        if (!l3)
            return NULL;
        l2[i2] = pa | 3ULL;
        agx_dc_civac_range(&l2[i2], sizeof(u64));
    } else {
        l3 = table_kaddr(l2[i2]);
    }
    return l3;
}

/* Clear the leaves of npages pages from va. Missing tables are skipped. Caller holds vm->lock. */
static void vm_unmap(struct agx_vm *vm, u64 va, u64 npages)
{
    while (npages) {
        u32 idx = (u32)((va >> AGX_PG_SHIFT) & 2047ULL);
        u64 n = min_t(u64, npages, 2048U - idx);
        u64 *l3 = vm_l3(vm, va, false);

        if (l3) {
            memset(&l3[idx], 0, n * sizeof(u64));
            agx_dc_civac_range(&l3[idx], n * sizeof(u64));
        }
        va += n << AGX_PG_SHIFT;
        npages -= n;
    }
}

/*
 * Map npages pages from va. pages[i] backs page i, or pages[0] backs every page if single.
 * On failure nothing stays mapped. Caller holds vm->lock.
 */
static int agx_pt_map(struct agx_vm *vm, u64 va, struct page **pages, u64 npages,
                        bool single, bool writable)
{
    u64 done = 0;

    while (done < npages) {
        u64 cur = va + (done << AGX_PG_SHIFT);
        u32 idx = (u32)((cur >> AGX_PG_SHIFT) & 2047ULL);
        u64 n = min_t(u64, npages - done, 2048U - idx);
        u64 *l3 = vm_l3(vm, cur, true);
        u64 i;

        if (!l3) {
            vm_unmap(vm, va, done);
            return -ENOMEM;
        }
        for (i = 0; i < n; i++) {
            struct page *pg = single ? pages[0] : pages[done + i];

            l3[idx + i] = agx_uat_ctx_pte(page_to_phys(pg), writable);
        }
        agx_dc_civac_range(&l3[idx], n * sizeof(u64));
        done += n;
    }
    return 0;
}

/* ---------------------------------------------------------------- bindings */

static void binding_free(struct agx_vm_binding *b)
{
    drm_gem_shmem_unpin(to_drm_gem_shmem_obj(b->obj));
    drm_gem_object_put(b->obj);
    kfree(b);
}

static inline u64 binding_offset_at(const struct agx_vm_binding *b, u64 addr)
{
    return (b->flags & DRM_ASAHI_BIND_SINGLE_PAGE) ? b->offset : b->offset + (addr - b->addr);
}

/* Remove every binding (or part of one) in [start, end) and clear its leaves. Caller holds vm->lock. */
static int vm_unbind_range(struct agx_vm *vm, u64 start, u64 end)
{
    struct agx_vm_binding *b, *tmp;

    list_for_each_entry_safe(b, tmp, &vm->bindings, node) {
        u64 bs = b->addr, be = b->addr + b->range;

        if (be <= start || bs >= end)
            continue;
        if (bs < start && be > end) {
            /* Punch a hole: the tail becomes a binding of its own (its own reference and pin). */
            struct agx_vm_binding *nb = kzalloc(sizeof(*nb), GFP_KERNEL);
            int rc;

            if (!nb)
                return -ENOMEM;
            rc = drm_gem_shmem_pin(to_drm_gem_shmem_obj(b->obj));
            if (rc) {
                kfree(nb);
                return rc;
            }
            drm_gem_object_get(b->obj);
            nb->obj = b->obj;
            nb->flags = b->flags;
            nb->addr = end;
            nb->range = be - end;
            nb->offset = binding_offset_at(b, end);
            list_add(&nb->node, &b->node);
            b->range = start - bs;
        } else if (bs < start) {
            b->range = start - bs;
        } else if (be > end) {
            b->offset = binding_offset_at(b, end);
            b->addr = end;
            b->range = be - end;
        } else {
            list_del(&b->node);
            binding_free(b);
        }
    }
    vm_unmap(vm, start, (end - start) >> AGX_PG_SHIFT);
    return 0;
}

static bool agx_ranges_overlap(u64 a, u64 alen, u64 b, u64 blen)
{
    return a < b + blen && b < a + alen;
}

static bool vm_fixed_overlap(const struct agx_vm *vm, u64 va, u64 len);

static int vm_bind_one(struct agx_vm *vm, struct drm_file *file, const struct drm_asahi_gem_bind_op *op)
{
    struct agx_g17x_dev *gdev = vm->gdev;
    struct drm_gem_shmem_object *shmem;
    struct drm_gem_object *obj;
    struct agx_vm_binding *b;
    bool single, writable;
    u64 end, npages;
    int rc;

    if (op->flags & ~AGX_BIND_FLAGS)
        return -EINVAL;
    if ((op->addr | op->range | op->offset) & AGX_PG_MASK || !op->range)
        return -EINVAL;
    if (check_add_overflow(op->addr, op->range, &end) ||
        op->addr < AGX_VM_START || end > AGX_VM_END)
        return -EINVAL;
    if (agx_ranges_overlap(op->addr, op->range, vm->kernel_start, vm->kernel_end - vm->kernel_start))
        return -EINVAL;
    npages = op->range >> AGX_PG_SHIFT;

    if (op->flags & DRM_ASAHI_BIND_UNBIND) {
        if (op->flags != DRM_ASAHI_BIND_UNBIND || op->handle || op->offset)
            return -EINVAL;
        mutex_lock(&vm->lock);
        rc = vm_fixed_overlap(vm, op->addr, op->range) ? -EINVAL : vm_unbind_range(vm, op->addr, end);
        agx_uat_tlb_inval_ctx(gdev, vm->context_id);
        mutex_unlock(&vm->lock);
        return rc;
    }

    if (!(op->flags & DRM_ASAHI_BIND_READ))
        return -EINVAL;
    single = op->flags & DRM_ASAHI_BIND_SINGLE_PAGE;
    writable = op->flags & DRM_ASAHI_BIND_WRITE;

    obj = drm_gem_object_lookup(file, op->handle);
    if (!obj)
        return -ENOENT;
    if (drm_gem_is_imported(obj)) {
        rc = -EINVAL;  /* imported buffers have no shmem pages to map */
        goto err_put;
    }
    if (to_agx_bo(obj)->vm_serial && to_agx_bo(obj)->vm_serial != vm->serial) {
        rc = -EINVAL;
        goto err_put;
    }
    if (op->offset >= obj->size ||
        (single ? obj->size - op->offset < AGX_PAGE_SIZE : obj->size - op->offset < op->range)) {
        rc = -EINVAL;
        goto err_put;
    }

    b = kzalloc(sizeof(*b), GFP_KERNEL);
    if (!b) {
        rc = -ENOMEM;
        goto err_put;
    }
    shmem = to_drm_gem_shmem_obj(obj);
    rc = drm_gem_shmem_pin(shmem);
    if (rc)
        goto err_free;

    b->obj = obj;
    b->addr = op->addr;
    b->range = op->range;
    b->offset = op->offset;
    b->flags = op->flags;

    mutex_lock(&vm->lock);
    rc = vm_fixed_overlap(vm, op->addr, op->range) ? -EINVAL :
         vm_unbind_range(vm, op->addr, end);  /* a bind replaces what was there */
    if (!rc)
        rc = agx_pt_map(vm, op->addr, &shmem->pages[op->offset >> AGX_PG_SHIFT], npages,
                          single, writable);
    if (!rc)
        list_add_tail(&b->node, &vm->bindings);
    agx_uat_tlb_inval_ctx(gdev, vm->context_id);
    mutex_unlock(&vm->lock);
    if (rc)
        goto err_unpin;
    return 0;

err_unpin:
    drm_gem_shmem_unpin(shmem);
err_free:
    kfree(b);
err_put:
    drm_gem_object_put(obj);
    return rc;
}

/* ---------------------------------------------------------------- VM lifetime */

static void agx_vm_release(struct kref *ref)
{
    struct agx_vm *vm = container_of(ref, struct agx_vm, refcount);
    struct agx_g17x_dev *gdev = vm->gdev;
    struct agx_vm_binding *b, *bt;
    struct agx_vm_pt_page *pt, *ptt;
    struct page *pg;
    unsigned long idx;

    /* Detach the tables from the UAT first, so the GPU never walks freed memory. */
    if (vm->context_id)
        agx_uat_set_ttbat(gdev, vm->context_id, 0, 0);

    list_for_each_entry_safe(b, bt, &vm->bindings, node) {
        list_del(&b->node);
        binding_free(b);
    }
    xa_for_each(&vm->priv, idx, pg)
        __free_page(pg);
    xa_destroy(&vm->priv);
    list_for_each_entry_safe(pt, ptt, &vm->pt_pages, node) {
        list_del(&pt->node);
        __free_page(pt->pg);
        kfree(pt);
    }
    if (vm->root0_pg)
        __free_page(vm->root0_pg);
    if (vm->root1_pg)
        __free_page(vm->root1_pg);

    if (vm->context_id) {
        mutex_lock(&gdev->vm_lock);
        clear_bit(vm->context_id, gdev->ctx_map);
        mutex_unlock(&gdev->vm_lock);
    }
    mutex_destroy(&vm->lock);
    kfree(vm);
}

void agx_vm_get(struct agx_vm *vm)
{
    kref_get(&vm->refcount);
}

void agx_vm_put(struct agx_vm *vm)
{
    if (vm)
        kref_put(&vm->refcount, agx_vm_release);
}

struct agx_vm *agx_vm_lookup(struct drm_file *file, u32 vm_id)
{
    struct agx_file_priv *fpriv = to_fpriv(file);
    struct agx_vm *vm;

    xa_lock(&fpriv->vms);
    vm = xa_load(&fpriv->vms, vm_id);
    if (vm)
        kref_get(&vm->refcount);
    xa_unlock(&fpriv->vms);
    return vm;
}

static struct agx_vm *agx_vm_create(struct agx_g17x_dev *gdev, u64 kernel_start, u64 kernel_end)
{
    struct agx_vm *vm = kzalloc(sizeof(*vm), GFP_KERNEL);
    u32 ctx;

    if (!vm)
        return ERR_PTR(-ENOMEM);
    kref_init(&vm->refcount);
    vm->gdev = gdev;
    vm->kernel_start = kernel_start;
    vm->kernel_end = kernel_end;
    INIT_LIST_HEAD(&vm->pt_pages);
    INIT_LIST_HEAD(&vm->bindings);
    xa_init(&vm->priv);
    mutex_init(&vm->lock);

    vm->root0_pg = alloc_page(GFP_KERNEL | __GFP_ZERO);
    vm->root1_pg = alloc_page(GFP_KERNEL | __GFP_ZERO);
    if (!vm->root0_pg || !vm->root1_pg) {
        agx_vm_put(vm);
        return ERR_PTR(-ENOMEM);
    }
    vm->root0_pa = page_to_phys(vm->root0_pg);
    vm->root1_pa = page_to_phys(vm->root1_pg);
    agx_dc_civac_range(page_address(vm->root0_pg), AGX_PAGE_SIZE);
    agx_dc_civac_range(page_address(vm->root1_pg), AGX_PAGE_SIZE);

    mutex_lock(&gdev->vm_lock);
    /* Context 0 belongs to the firmware; user VMs take the lowest free slot from 1. */
    ctx = find_next_zero_bit(gdev->ctx_map, AGX_MAX_CONTEXTS, 1);
    if (ctx >= AGX_MAX_CONTEXTS) {
        mutex_unlock(&gdev->vm_lock);
        agx_vm_put(vm);
        return ERR_PTR(-EBUSY);
    }
    set_bit(ctx, gdev->ctx_map);
    vm->serial = ++gdev->vm_serial;
    mutex_unlock(&gdev->vm_lock);

    vm->context_id = ctx;
    agx_uat_set_ttbat(gdev, ctx, vm->root0_pa, vm->root1_pa);
    return vm;
}

/* ---------------------------------------------------------------- driver-private pages */

static bool in_kernel_range(const struct agx_vm *vm, u64 va, u64 len)
{
    u64 end;

    return !check_add_overflow(va, len, &end) && va >= vm->kernel_start && end <= vm->kernel_end;
}

/* Back npages zeroed driver pages from va. Pages already present are an error. Caller holds vm->lock. */
static int vm_back_pages(struct agx_vm *vm, u64 va, u32 npages, bool writable)
{
    u32 i;
    int rc = 0;

    for (i = 0; i < npages && !rc; i++) {
        u64 pva = va + ((u64)i << AGX_PG_SHIFT);
        struct page *pg;

        if (xa_load(&vm->priv, pva >> AGX_PG_SHIFT))
            return -EEXIST;
        pg = alloc_page(GFP_KERNEL | __GFP_ZERO);
        if (!pg)
            return -ENOMEM;
        agx_dc_civac_range(page_address(pg), AGX_PAGE_SIZE);
        rc = xa_err(xa_store(&vm->priv, pva >> AGX_PG_SHIFT, pg, GFP_KERNEL));
        if (rc) {
            __free_page(pg);
            return rc;
        }
        rc = agx_pt_map(vm, pva, &pg, 1, false, writable);
    }
    /* On failure, pages already stored stay owned by the VM and are freed with it. */
    return rc;
}

/* Back npages zeroed pages at va (kernel range only). Pages already present are an error. */
int agx_vm_map_priv(struct agx_vm *vm, u64 va, u32 npages, bool writable)
{
    int rc;

    if (va & AGX_PG_MASK || !npages || !in_kernel_range(vm, va, (u64)npages << AGX_PG_SHIFT))
        return -EINVAL;

    mutex_lock(&vm->lock);
    rc = vm_back_pages(vm, va, npages, writable);
    agx_uat_tlb_inval_ctx(vm->gdev, vm->context_id);
    mutex_unlock(&vm->lock);
    return rc;
}

static bool vm_fixed_overlap(const struct agx_vm *vm, u64 va, u64 len)
{
    u32 i;

    for (i = 0; i < vm->nfixed; i++)
        if (agx_ranges_overlap(va, len, vm->fixed[i].va, vm->fixed[i].len))
            return true;
    return false;
}

/*
 * Back npages zeroed pages at a fixed address in the user range. The driver owns them from now on:
 * later binds and unbinds that touch them fail. Fails with -EBUSY if a user binding is already there.
 */
int agx_vm_map_fixed(struct agx_vm *vm, u64 va, u32 npages, bool writable)
{
    u64 len = (u64)npages << AGX_PG_SHIFT, end;
    struct agx_vm_binding *b;
    int rc = 0;

    if (va & AGX_PG_MASK || !npages || check_add_overflow(va, len, &end) ||
        va < AGX_VM_START || end > AGX_VM_END ||
        agx_ranges_overlap(va, len, vm->kernel_start, vm->kernel_end - vm->kernel_start))
        return -EINVAL;

    mutex_lock(&vm->lock);
    if (vm->nfixed >= AGX_VM_FIXED_MAX || vm_fixed_overlap(vm, va, len))
        rc = -ENOSPC;
    list_for_each_entry(b, &vm->bindings, node)
        if (!rc && agx_ranges_overlap(va, len, b->addr, b->range))
            rc = -EBUSY;
    if (!rc) {
        /* Reserve the range first, so a failed partial mapping stays out of user binds' reach. */
        vm->fixed[vm->nfixed].va = va;
        vm->fixed[vm->nfixed].len = len;
        vm->nfixed++;
        rc = vm_back_pages(vm, va, npages, writable);
    }
    agx_uat_tlb_inval_ctx(vm->gdev, vm->context_id);
    mutex_unlock(&vm->lock);
    return rc;
}

typedef void (*priv_op_fn)(u8 *page_ptr, void *buf, size_t len);

static void op_write(u8 *p, void *buf, size_t len)
{
    memcpy(p, buf, len);
    agx_dc_civac_range(p, len);
}

static void op_read(u8 *p, void *buf, size_t len)
{
    agx_dc_civac_range(p, len);
    memcpy(buf, p, len);
}

static void op_zero(u8 *p, void *buf, size_t len)
{
    memset(p, 0, len);
    agx_dc_civac_range(p, len);
}

static int vm_priv_access(struct agx_vm *vm, u64 va, void *buf, size_t len, priv_op_fn fn)
{
    u8 *b = buf;
    int rc = 0;

    if (!in_kernel_range(vm, va, len))
        return -EINVAL;
    mutex_lock(&vm->lock);
    while (len) {
        u64 off = va & AGX_PG_MASK;
        size_t chunk = min_t(size_t, AGX_PAGE_SIZE - off, len);
        struct page *pg = xa_load(&vm->priv, va >> AGX_PG_SHIFT);

        if (!pg) {
            rc = -EFAULT;
            break;
        }
        fn((u8 *)page_address(pg) + off, b, chunk);
        if (b)
            b += chunk;
        va += chunk;
        len -= chunk;
    }
    mutex_unlock(&vm->lock);
    return rc;
}

int agx_vm_write_priv(struct agx_vm *vm, u64 va, const void *src, size_t len)
{
    return vm_priv_access(vm, va, (void *)src, len, op_write);
}

int agx_vm_read_priv(struct agx_vm *vm, u64 va, void *dst, size_t len)
{
    return vm_priv_access(vm, va, dst, len, op_read);
}

int agx_vm_zero_priv(struct agx_vm *vm, u64 va, size_t len)
{
    return vm_priv_access(vm, va, NULL, len, op_zero);
}

void agx_vm_flush_pt(struct agx_vm *vm)
{
    struct agx_vm_pt_page *pt;

    mutex_lock(&vm->lock);
    agx_dc_civac_range(page_address(vm->root0_pg), AGX_PAGE_SIZE);
    list_for_each_entry(pt, &vm->pt_pages, node)
        agx_dc_civac_range(page_address(pt->pg), AGX_PAGE_SIZE);
    agx_uat_tlb_inval_ctx(vm->gdev, vm->context_id);
    mutex_unlock(&vm->lock);
}

/* Clean and invalidate every page bound in the user range (before a submit and after completion). */
void agx_vm_sync_user_bos(struct agx_vm *vm)
{
    struct agx_vm_binding *b;

    mutex_lock(&vm->lock);
    list_for_each_entry(b, &vm->bindings, node) {
        struct drm_gem_shmem_object *shmem = to_drm_gem_shmem_obj(b->obj);
        u64 first = b->offset >> AGX_PG_SHIFT;
        u64 n = (b->flags & DRM_ASAHI_BIND_SINGLE_PAGE) ? 1 : b->range >> AGX_PG_SHIFT;
        u64 i;

        for (i = 0; i < n; i++)
            agx_dc_civac_range(page_address(shmem->pages[first + i]), AGX_PAGE_SIZE);
    }
    mutex_unlock(&vm->lock);
}

/* Back every page of [va, va+len) in the kernel range that is not yet backed (zeroed, GPU read/write). */
int agx_vm_ensure_priv(struct agx_vm *vm, u64 va, u64 len)
{
    u64 pva, end;
    int rc = 0;

    if (!len || !in_kernel_range(vm, va, len))
        return -EINVAL;
    end = (va + len + AGX_PG_MASK) & ~AGX_PG_MASK;
    for (pva = va & ~AGX_PG_MASK; pva < end && !rc; pva += AGX_PAGE_SIZE) {
        bool present;

        mutex_lock(&vm->lock);
        present = xa_load(&vm->priv, pva >> AGX_PG_SHIFT) != NULL;
        mutex_unlock(&vm->lock);
        if (!present)
            rc = agx_vm_map_priv(vm, pva, 1, true);
    }
    return rc;
}

/* Copy len bytes at user-range GPU VA va (bound memory only) into dst. */
int agx_vm_read_user(struct agx_vm *vm, u64 va, void *dst, size_t len)
{
    u8 *d = dst;
    int rc = 0;

    mutex_lock(&vm->lock);
    while (len && !rc) {
        struct agx_vm_binding *b, *hit = NULL;
        u64 off = va & AGX_PG_MASK, pidx;
        size_t chunk = min_t(size_t, AGX_PAGE_SIZE - off, len);
        u8 *src;

        list_for_each_entry(b, &vm->bindings, node) {
            if (va >= b->addr && va < b->addr + b->range) {
                hit = b;
                break;
            }
        }
        if (!hit) {
            rc = -EFAULT;
            break;
        }
        pidx = binding_offset_at(hit, va & ~AGX_PG_MASK) >> AGX_PG_SHIFT;
        src = page_address(to_drm_gem_shmem_obj(hit->obj)->pages[pidx]);
        agx_dc_civac_range(src + off, chunk);
        memcpy(d, src + off, chunk);
        d += chunk;
        va += chunk;
        len -= chunk;
    }
    mutex_unlock(&vm->lock);
    return rc;
}

/* ---------------------------------------------------------------- file lifetime */

int agx_drm_open(struct drm_device *ddev, struct drm_file *file)
{
    struct agx_file_priv *fpriv = kzalloc(sizeof(*fpriv), GFP_KERNEL);

    if (!fpriv)
        return -ENOMEM;
    xa_init_flags(&fpriv->vms, XA_FLAGS_ALLOC1);
    xa_init_flags(&fpriv->queues, XA_FLAGS_ALLOC1);
    file->driver_priv = fpriv;
    return 0;
}

void agx_drm_postclose(struct drm_device *ddev, struct drm_file *file)
{
    struct agx_file_priv *fpriv = to_fpriv(file);
    struct agx_vm *vm;
    unsigned long id;

    agx_compute_file_close(ddev, file);
    xa_for_each(&fpriv->vms, id, vm) {
        xa_erase(&fpriv->vms, id);
        agx_vm_put(vm);
    }
    xa_destroy(&fpriv->vms);
    xa_destroy(&fpriv->queues);
    kfree(fpriv);
    file->driver_priv = NULL;
}

/* ---------------------------------------------------------------- ioctls */

int agx_ioctl_gem_create(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct drm_asahi_gem_create *args = data;
    struct drm_gem_shmem_object *shmem;
    struct agx_bo *bo;
    u64 serial = 0;
    int rc;

    if (args->pad || args->flags & ~AGX_GEM_FLAGS)
        return -EINVAL;
    if (!args->size || args->size > AGX_BO_MAX_SIZE)
        return -EINVAL;
    if (args->flags & DRM_ASAHI_GEM_VM_PRIVATE) {
        struct agx_vm *vm = agx_vm_lookup(file, args->vm_id);

        if (!vm)
            return -ENOENT;
        serial = vm->serial;
        agx_vm_put(vm);
    } else if (args->vm_id) {
        return -EINVAL;
    }

    shmem = drm_gem_shmem_create(ddev, round_up(args->size, AGX_PAGE_SIZE));
    if (IS_ERR(shmem))
        return PTR_ERR(shmem);
    shmem->map_wc = !(args->flags & DRM_ASAHI_GEM_WRITEBACK);
    bo = container_of(shmem, struct agx_bo, base);
    bo->flags = args->flags;
    bo->vm_serial = serial;

    rc = drm_gem_handle_create(file, &shmem->base, &args->handle);
    drm_gem_object_put(&shmem->base);  /* the handle holds the reference now */
    return rc;
}

int agx_ioctl_gem_mmap_offset(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct drm_asahi_gem_mmap_offset *args = data;
    struct drm_gem_object *obj;
    int rc;

    if (args->flags)
        return -EINVAL;
    obj = drm_gem_object_lookup(file, args->handle);
    if (!obj)
        return -ENOENT;
    rc = drm_gem_create_mmap_offset(obj);
    if (!rc)
        args->offset = drm_vma_node_offset_addr(&obj->vma_node);
    drm_gem_object_put(obj);
    return rc;
}

int agx_ioctl_vm_create(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct agx_g17x_dev *gdev = to_gdev(ddev);
    struct drm_asahi_vm_create *args = data;
    struct agx_vm *vm;
    u32 id;
    int rc;

    if (args->pad)
        return -EINVAL;
    if (!gdev->ready)
        return -ENODEV;
    if ((args->kernel_start | args->kernel_end) & AGX_PG_MASK ||
        args->kernel_start < AGX_VM_START || args->kernel_end > AGX_VM_END ||
        args->kernel_start >= args->kernel_end ||
        args->kernel_end - args->kernel_start < AGX_VM_KERNEL_MIN_SIZE)
        return -EINVAL;

    vm = agx_vm_create(gdev, args->kernel_start, args->kernel_end);
    if (IS_ERR(vm))
        return PTR_ERR(vm);
    rc = xa_alloc(&to_fpriv(file)->vms, &id, vm, XA_LIMIT(1, U32_MAX), GFP_KERNEL);
    if (rc) {
        agx_vm_put(vm);
        return rc;
    }
    args->vm_id = id;
    return 0;
}

int agx_ioctl_vm_destroy(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct drm_asahi_vm_destroy *args = data;
    struct agx_vm *vm;

    if (args->pad)
        return -EINVAL;
    vm = xa_erase(&to_fpriv(file)->vms, args->vm_id);
    if (!vm)
        return -ENOENT;
    agx_vm_put(vm);  /* queues still using the VM keep their own references */
    return 0;
}

int agx_ioctl_vm_bind(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct drm_asahi_vm_bind *args = data;
    struct drm_asahi_gem_bind_op op;
    struct agx_vm *vm;
    u32 i;
    int rc = 0;

    if (args->pad || !args->num_binds || args->num_binds > AGX_BIND_MAX_OPS ||
        args->stride != sizeof(op))
        return -EINVAL;
    vm = agx_vm_lookup(file, args->vm_id);
    if (!vm)
        return -ENOENT;
    for (i = 0; i < args->num_binds && !rc; i++) {
        if (copy_from_user(&op, u64_to_user_ptr(args->userptr + (u64)i * args->stride), sizeof(op))) {
            rc = -EFAULT;
            break;
        }
        rc = vm_bind_one(vm, file, &op);
    }
    agx_vm_put(vm);
    return rc;
}
