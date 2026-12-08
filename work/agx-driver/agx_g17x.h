/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef AGX_G17X_H
#define AGX_G17X_H

#include "agx_adt.h"
#include "agx_initdata.h"
#include "agx_cwave.h"

#define AGX_PRIMARY_ROOT_VA     0xFFFFFC20001A8000ULL
#define AGX_SECONDARY_ROOT_VA   0xFFFFFC20001B0000ULL
#define AGX_REGION_08_VA        0xFFFFFC20001B8000ULL
#define AGX_REGION_20_VA        0xFFFFFC20001A0000ULL
#define AGX_PRIMARY_MAIN_VA     0xFFFFFC20C07A6E40ULL
#define AGX_SECONDARY_MAIN_VA   0xFFFFFC20C07AB300ULL
#define AGX_HWDATA_VA           0xFFFFFC20C0788000ULL
#define AGX_OBJ481_VA           0xFFFFFC20C0A00000ULL
#define AGX_OBJ481_PAGES        5U
#define AGX_AP_WORD_VA          0xFFFFFC20C0A18000ULL
#define AGX_HWDATA_FA0_VA       0xFFFFFC20C0A1C000ULL
#define AGX_OBJ481_11A4C_VA     0xFFFFFC20C0A20000ULL
#define AGX_OBJ481_11A4C_PAGES  8U
#define AGX_OBJ481_8284_VA      0xFFFFFC20001978C0ULL

#define AGX_PMGR3_PA            0x2300E80000ULL
#define AGX_PMGR3_SIZE          0x10000U
#define AGX_PMGR_PS_AFR         0x0100U
#define AGX_PMGR_PS_GFX         0x0110U

#define AGX_SGX_REG_VERSION     0xD04000U
#define AGX_SGX_REG_COUNTS      0xD04010U
#define AGX_SGX_FENDER_GATING   0xD06030U
#define AGX_SGX_UAT_TLB_INV     0xD08030U
#define AGX_SGX_REG_COREMASK0   0xE01500U

#define AGX_AFR_SLOT            20U
#define AGX_AFR_PA              0x2303000000ULL
#define AGX_AFR_STRIDE          0x200000ULL

#define AGX_PPL_MAGIC_G17X      0x4B1D000000000003ULL
#define AGX_L1_LINK             0x3ULL
#define AGX_MSG_INITDATA        0x81ULL
#define AGX_MSG_WORK_KICK       0x83ULL
#define AGX_MSG_SERVICE         0x84ULL
#define AGX_MSG_CTRL_START      0x89ULL

#define AGX_FLAG_SHARED_EXEC    0U
#define AGX_FLAG_SHARED_UXN     1U
#define AGX_FLAG_NORMAL_UXN     2U

#define AGX_SGX_CDM_STATUS      0xC020U
#define AGX_SGX_FAULT_BANK      0xD800U
#define AGX_SGX_FAULT_INFO      0xD8C0U
#define AGX_SGX_FAULT_ADDR      0xD8C8U

#define AGX_VM_START            0x4000ULL
#define AGX_VM_END              ((1ULL << 42) - 2ULL * 0x4000ULL)
#define AGX_VM_KERNEL_MIN_SIZE  0x20000000ULL
#define AGX_MAX_COMMANDS        64U
#define AGX_MAX_ATTACHMENTS     16U

#define AGX_CTX1_PRIV_START     0x7200000000ULL
#define AGX_CTX1_PRIV_END       0x7300000000ULL
#define AGX_CTX1_ADDR_LIST_VA   0x7200000000ULL
#define AGX_CTX1_DESC_LOW_VA    0x7200340000ULL
#define AGX_CTX1_BACKUP_LIST_VA 0x7200408000ULL
#define AGX_CTX1_LEGACY_SCR_VA  0x7200420000ULL
#define AGX_CTX1_OPERAND_BASE_VA 0x7200448000ULL
#define AGX_CTX1_PREEMPT_BASE_VA 0x7201B00000ULL
#define AGX_CTX1_SCRATCH_VA     0x7201C00000ULL
#define AGX_CTX1_ROBUSTNESS_VA  0x7201E00000ULL
#define AGX_CTX1_DESC_RELOC_VA  0x7202000000ULL
#define AGX_CTX1_PREEMPT_ARENA_VA 0x7204000000ULL
#define AGX_CTX1_ZERO_PAGE_VA   0x2FFFFFF8000ULL

#define AGX_MAX_RAM_PAGES       1024U
#define AGX_MAX_PT_PAGES        256U

struct agx_gpu_id {
    u32 version;
    u32 counts;
    u32 masks[3];
    u32 family;
    u32 variant_code;
    u32 revision;
    u32 dies;
    u32 clusters_per_die;
    u32 clusters;
    u32 cores_per_cluster;
    u32 active_cores[4];
    u64 core_masks[4];
    u32 total_active_cores;
};

typedef void *(*agx_va_lookup_fn)(void *ctx, u64 page_va);

int agx_build_root(bool secondary, u64 region_08, u64 main_config, u64 region_20,
                   u32 instance_index, u64 address_a8, u64 address_b0,
                   u64 sec_b8, u64 sec_c0, u8 *out, size_t out_len);

int agx_build_main_config(bool secondary, u64 hwdata_va, u64 repeated_va,
                          u64 sec_481_va, u8 *out, size_t out_len);

int agx_populate_firmware_seed(const struct agx_sgx_adt *sgx,
                               const struct agx_leakage *lk,
                               const struct agx_power_tables *pwr,
                               u64 boot_time,
                               agx_va_lookup_fn lookup, void *lookup_ctx);

#ifdef __KERNEL__
#include <linux/types.h>
#include <linux/kref.h>
#include <linux/list.h>
#include <linux/mutex.h>
#include <linux/platform_device.h>
#include <linux/xarray.h>
#include <linux/bitmap.h>
#include <drm/drm_device.h>
#include <drm/drm_file.h>
#include <drm/drm_gem_shmem_helper.h>

struct agx_g17x_dev;

struct agx_ram_page {
    u64 va;
    u64 pa;
    u32 flag_class;
    struct page *pg;
    void *kaddr;
};

struct agx_uat {
    struct agx_ram_page *ram;
    u32 n_ram;
    u32 n_sorted;
    struct page **pt_pages;
    void **pt_kaddrs;
    u32 n_pt;

    void *gpu_region_va;
    void *shared_l2_va;
    void *handoff_va;
    void *fw_root_va[2];
    u64 fw_root_pa[2];
    u64 shared_l2_pa;
    u64 handoff_pa;
    u64 gpu_region_pa;
    u64 ctx0_low_root_pa;
    u64 ctx0_high_root_pa;
    u64 *ctx0_low_kaddr;
    u32 high_index;
    u64 fw_magic_before;
};

struct agx_asc {
    const char *name;
    void __iomem *regs;
    u64 regs_pa;
    u32 iop_pwr;
    u32 ap_pwr;
    bool crash_started;
    u64 crash_dva;
    bool init_ack;
    u64 ack_msg;
    u32 events;
    u32 ep_count;
    u32 eps[32];
};

struct agx_vm_pt_page {
    struct list_head node;
    struct page *pg;
};

struct agx_vm_binding {
    struct list_head node;
    u64 addr;               /* GPU VA of the first page */
    u64 range;              /* bytes */
    u64 offset;             /* byte offset into the object */
    u32 flags;              /* DRM_ASAHI_BIND_* */
    struct drm_gem_object *obj;  /* holds one reference and one pin */
};

#define AGX_VM_FIXED_MAX        32U

struct agx_vm {
    struct kref refcount;
    struct agx_g17x_dev *gdev;
    u64 serial;             /* unique per device, for VM-private objects */
    u32 context_id;         /* UAT context slot (1..AGX_MAX_CONTEXTS-1) */
    u64 kernel_start;
    u64 kernel_end;
    struct page *root0_pg;  /* L1 table for the low (context) half */
    struct page *root1_pg;  /* empty L1 table for the high half */
    u64 root0_pa;
    u64 root1_pa;
    struct list_head pt_pages;   /* L2/L3 tables */
    struct xarray priv;          /* kernel-range pages, index = VA >> 14 */
    struct list_head bindings;   /* user-range bindings */
    struct mutex lock;
    /* Driver-owned pages in the user range (agx_vm_map_fixed): user binds may not touch them. */
    struct { u64 va, len; } fixed[AGX_VM_FIXED_MAX];
    u32 nfixed;
};

struct agx_bo {
    struct drm_gem_shmem_object base;
    u32 flags;              /* DRM_ASAHI_GEM_* */
    u64 vm_serial;          /* nonzero for VM-private objects */
};

#define to_agx_bo(o) container_of(to_drm_gem_shmem_obj(o), struct agx_bo, base)
#define AGX_MAX_CONTEXTS        64U

struct agx_queue {
    struct agx_g17x_dev *gdev;
    struct agx_vm *vm;
    u32 id;
    u32 priority;
    u64 usc_exec_base;
};

struct agx_file_priv {
    struct xarray vms;
    struct xarray queues;
};

/* Device-wide compute transport (one queue, context 1: the validated configuration). */
struct agx_compute_state {
    bool setup_done;        /* firmware compute transport prepared (once per firmware boot) */
    bool failed;            /* a fault or timeout left the transport unusable */
    bool queue_used;        /* the one queue was created; another needs a reload */
    struct agx_queue *queue;
    u64 completed;          /* works completed on the transport */
    struct agx_cw_addrs addrs;
    struct agx_cw_wave *wave;   /* scratch for the wave being built */
    void *zero;             /* one zeroed page for zero-fill writes */
};

struct agx_g17x_dev {
    struct drm_device drm;
    struct platform_device *pdev;
    struct device *dev;

    struct agx_sgx_adt adt;
    struct agx_gpu_id id;
    struct agx_leakage leakage;
    struct agx_power_tables power;
    struct agx_uat uat;
    struct agx_asc asc[2];

    void __iomem *sgx_mmio;
    void __iomem *pmgr3_mmio;
    void __iomem *efuse_mmio;
    void *adt_mem;
    size_t adt_size;

    struct mutex submit_lock;
    struct agx_compute_state compute;

    struct mutex vm_lock;   /* context slots and VM serials */
    DECLARE_BITMAP(ctx_map, AGX_MAX_CONTEXTS);
    u64 vm_serial;

    bool asces_started;
    bool ready;
};

/* UAT / firmware VA helpers (agx_uat.c) */
int agx_uat_init(struct agx_g17x_dev *gdev);
void agx_uat_fini(struct agx_g17x_dev *gdev);
void agx_dc_civac_range(const void *addr, size_t len);
void *agx_uat_fw_lookup(struct agx_g17x_dev *gdev, u64 page_va);
void *agx_uat_fw_alloc_map(struct agx_g17x_dev *gdev, u64 page_va, u32 flag_class);
int agx_uat_fw_unmap_page(struct agx_g17x_dev *gdev, u64 page_va);
int agx_uat_fw_write(struct agx_g17x_dev *gdev, u64 va, const void *src, size_t len);
int agx_uat_fw_read(struct agx_g17x_dev *gdev, u64 va, void *dst, size_t len);
int agx_uat_ctx0_alias(struct agx_g17x_dev *gdev, u64 low_va, u64 high_va, bool uxn);
void agx_uat_flush_all(struct agx_g17x_dev *gdev);
void agx_uat_set_ttbat(struct agx_g17x_dev *gdev, u32 ctx_id, u64 root0_pa, u64 root1_pa);
u64 agx_uat_ctx_pte(u64 pa, bool writable);
void agx_uat_tlb_inval_ctx(struct agx_g17x_dev *gdev, u32 ctx_id);

/* PMGR / ASC helpers (agx_asc.c) */
int agx_pmgr_power_on(struct agx_g17x_dev *gdev);
int agx_read_gpu_id(struct agx_g17x_dev *gdev);
int agx_read_efuse(struct agx_g17x_dev *gdev);
int agx_asc_boot_both(struct agx_g17x_dev *gdev);
void agx_asc_stop_both(struct agx_g17x_dev *gdev);
int agx_asc_send_ep(struct agx_g17x_dev *gdev, u32 idx, u64 msg0, u32 ep);
int agx_asc_poll(struct agx_g17x_dev *gdev);

/* VM / GEM / UAPI helpers (agx_vm.c) */
struct drm_gem_object *agx_gem_create_object(struct drm_device *ddev, size_t size);
int agx_drm_open(struct drm_device *ddev, struct drm_file *file);
void agx_drm_postclose(struct drm_device *ddev, struct drm_file *file);
void agx_vm_get(struct agx_vm *vm);
void agx_vm_put(struct agx_vm *vm);
struct agx_vm *agx_vm_lookup(struct drm_file *file, u32 vm_id);
int agx_vm_map_priv(struct agx_vm *vm, u64 va, u32 npages, bool writable);
int agx_vm_map_fixed(struct agx_vm *vm, u64 va, u32 npages, bool writable);
int agx_vm_write_priv(struct agx_vm *vm, u64 va, const void *src, size_t len);
int agx_vm_read_priv(struct agx_vm *vm, u64 va, void *dst, size_t len);
int agx_vm_ensure_priv(struct agx_vm *vm, u64 va, u64 len);
int agx_vm_read_user(struct agx_vm *vm, u64 va, void *dst, size_t len);
int agx_vm_zero_priv(struct agx_vm *vm, u64 va, size_t len);
void agx_vm_flush_pt(struct agx_vm *vm);
void agx_vm_sync_user_bos(struct agx_vm *vm);

int agx_ioctl_gem_create(struct drm_device *ddev, void *data, struct drm_file *file);
int agx_ioctl_gem_mmap_offset(struct drm_device *ddev, void *data, struct drm_file *file);
int agx_ioctl_vm_create(struct drm_device *ddev, void *data, struct drm_file *file);
int agx_ioctl_vm_destroy(struct drm_device *ddev, void *data, struct drm_file *file);
int agx_ioctl_vm_bind(struct drm_device *ddev, void *data, struct drm_file *file);

/* Compute queue & submission helpers (agx_compute.c) */
void agx_compute_file_close(struct drm_device *ddev, struct drm_file *file);
void agx_compute_fini(struct agx_g17x_dev *gdev);
int agx_ioctl_queue_create(struct drm_device *ddev, void *data, struct drm_file *file);
int agx_ioctl_queue_destroy(struct drm_device *ddev, void *data, struct drm_file *file);
int agx_ioctl_submit(struct drm_device *ddev, void *data, struct drm_file *file);
#endif /* __KERNEL__ */

#endif /* AGX_G17X_H */
