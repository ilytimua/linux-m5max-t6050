// SPDX-License-Identifier: GPL-2.0-only
/* Apple G17X (T6050 / M5 Max) DRM platform driver (Milestone 1b: bring-up + UAPI info). */
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/io.h>
#include <linux/uaccess.h>
#include <clocksource/arm_arch_timer.h>

#include <drm/drm_drv.h>
#include <drm/drm_file.h>
#include <drm/drm_gem.h>
#include <drm/drm_gem_shmem_helper.h>
#include <drm/drm_ioctl.h>
#include <drm/drm_managed.h>
#include <uapi/drm/asahi_drm.h>

#include "agx_g17x.h"

DEFINE_DRM_GEM_FOPS(agx_drm_fops);

static int agx_ioctl_get_params(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct agx_g17x_dev *gdev = container_of(ddev, struct agx_g17x_dev, drm);
    struct drm_asahi_get_params *args = data;
    struct drm_asahi_params_global params;
    u32 i;
    size_t copy_sz;

    if (args->param_group != 0 || args->pad != 0)
        return -EINVAL;
    if (!gdev->ready)
        return -ENODEV;

    memset(&params, 0, sizeof(params));
    params.features = DRM_ASAHI_FEATURE_SOFT_FAULTS;
    params.gpu_generation = 17U;
    params.gpu_variant = (u32)'X';
    params.gpu_revision = gdev->id.revision;
    params.chip_id = gdev->adt.chip_id;
    params.num_dies = gdev->id.dies;
    params.num_clusters_total = gdev->id.clusters;
    params.num_cores_per_cluster = gdev->id.cores_per_cluster;
    for (i = 0; i < gdev->adt.nstates; i++) {
        u32 khz = gdev->adt.freqs[i] / 1000U;
        if (khz > params.max_frequency_khz)
            params.max_frequency_khz = khz;
    }
    for (i = 0; i < gdev->id.clusters && i < DRM_ASAHI_MAX_CLUSTERS; i++)
        params.core_masks[i] = gdev->id.core_masks[i];

    params.vm_start = AGX_VM_START;
    params.vm_end = AGX_VM_END;
    params.vm_kernel_min_size = AGX_VM_KERNEL_MIN_SIZE;
    params.max_commands_per_submission = AGX_MAX_COMMANDS;
    params.max_attachments = AGX_MAX_ATTACHMENTS;
    params.command_timestamp_frequency_hz = 1000000000ULL;

    copy_sz = min_t(size_t, args->size, sizeof(params));
    if (copy_to_user(u64_to_user_ptr(args->pointer), &params, copy_sz))
        return -EFAULT;
    return 0;
}

static int agx_ioctl_get_time(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct agx_g17x_dev *gdev = container_of(ddev, struct agx_g17x_dev, drm);
    struct drm_asahi_get_time *args = data;
    u64 cnt, frq, ns;

    if (args->flags != 0)
        return -EINVAL;
    if (!gdev->ready)
        return -ENODEV;

    cnt = arch_timer_read_counter();
    frq = arch_timer_get_cntfrq();
    if (!frq)
        return -EIO;
    ns = mul_u64_u64_div_u64(cnt, 1000000000ULL, frq);
    args->gpu_timestamp = ns;
    return 0;
}

static int agx_ioctl_unimpl(struct drm_device *ddev, void *data, struct drm_file *file)
{
    return -EOPNOTSUPP;
}

static const struct drm_ioctl_desc agx_drm_ioctls[] = {
    DRM_IOCTL_DEF_DRV(ASAHI_GET_PARAMS, agx_ioctl_get_params, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_GET_TIME, agx_ioctl_get_time, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_VM_CREATE, agx_ioctl_vm_create, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_VM_DESTROY, agx_ioctl_vm_destroy, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_VM_BIND, agx_ioctl_vm_bind, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_GEM_CREATE, agx_ioctl_gem_create, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_GEM_MMAP_OFFSET, agx_ioctl_gem_mmap_offset, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_GEM_BIND_OBJECT, agx_ioctl_unimpl, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_QUEUE_CREATE, agx_ioctl_queue_create, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_QUEUE_DESTROY, agx_ioctl_queue_destroy, DRM_RENDER_ALLOW),
    DRM_IOCTL_DEF_DRV(ASAHI_SUBMIT, agx_ioctl_submit, DRM_RENDER_ALLOW),
};

static const struct drm_driver agx_drm_driver = {
    .driver_features = DRIVER_GEM | DRIVER_RENDER | DRIVER_SYNCOBJ | DRIVER_SYNCOBJ_TIMELINE,
    .fops = &agx_drm_fops,
    .open = agx_drm_open,
    .postclose = agx_drm_postclose,
    .gem_create_object = agx_gem_create_object,
    DRM_GEM_SHMEM_DRIVER_OPS,
    .ioctls = agx_drm_ioctls,
    .num_ioctls = ARRAY_SIZE(agx_drm_ioctls),
    .name = "asahi",
    .desc = "Apple G17X (T6050) GPU",
    .major = 1,
    .minor = 0,
    .patchlevel = 0,
};

static int load_chosen_adt(struct agx_g17x_dev *gdev)
{
    struct device_node *np;
    u64 adt_pa = 0, adt_sz = 0;
    int rc;

    np = of_find_node_by_path("/chosen");
    if (!np)
        return -ENODEV;
    rc = of_property_read_u64_index(np, "j714c,adt", 0, &adt_pa);
    if (!rc)
        rc = of_property_read_u64_index(np, "j714c,adt", 1, &adt_sz);
    of_node_put(np);
    if (rc || !adt_pa || !adt_sz || adt_sz > SZ_8M) {
        dev_err(gdev->dev, "missing or invalid /chosen j714c,adt (%d)\n", rc);
        return -ENODEV;
    }

    gdev->adt_mem = memremap(adt_pa, (size_t)adt_sz, MEMREMAP_WB);
    if (!gdev->adt_mem)
        return -ENOMEM;
    gdev->adt_size = (size_t)adt_sz;

    rc = agx_adt_parse_sgx((const u8 *)gdev->adt_mem, gdev->adt_size, &gdev->adt);
    if (rc) {
        dev_err(gdev->dev, "failed to parse /arm-io/sgx from ADT: %d\n", rc);
        return rc;
    }
    if (gdev->adt.chip_id != 0x6050U) {
        dev_err(gdev->dev, "unexpected chip-id 0x%x\n", gdev->adt.chip_id);
        return -ENODEV;
    }
    return 0;
}

static void agx_cleanup_hw(struct agx_g17x_dev *gdev)
{
    agx_asc_stop_both(gdev);
    agx_compute_fini(gdev);
    agx_uat_fini(gdev);
    if (gdev->asc[0].regs) iounmap(gdev->asc[0].regs);
    if (gdev->asc[1].regs) iounmap(gdev->asc[1].regs);
    if (gdev->efuse_mmio) iounmap(gdev->efuse_mmio);
    if (gdev->pmgr3_mmio) iounmap(gdev->pmgr3_mmio);
    if (gdev->sgx_mmio) iounmap(gdev->sgx_mmio);
    if (gdev->adt_mem) memunmap(gdev->adt_mem);
}

static int agx_g17x_probe(struct platform_device *pdev)
{
    struct agx_g17x_dev *gdev;
    int rc;

    gdev = devm_drm_dev_alloc(&pdev->dev, &agx_drm_driver, struct agx_g17x_dev, drm);
    if (IS_ERR(gdev))
        return PTR_ERR(gdev);

    gdev->pdev = pdev;
    gdev->dev = &pdev->dev;
    rc = drmm_mutex_init(&gdev->drm, &gdev->vm_lock);
    if (rc)
        return rc;
    rc = drmm_mutex_init(&gdev->drm, &gdev->submit_lock);
    if (rc)
        return rc;
    platform_set_drvdata(pdev, gdev);

    rc = load_chosen_adt(gdev);
    if (rc)
        goto err;

    gdev->sgx_mmio = ioremap(gdev->adt.sgx_reg_pa, 0xE10000U);
    gdev->pmgr3_mmio = ioremap(AGX_PMGR3_PA, AGX_PMGR3_SIZE);
    gdev->efuse_mmio = ioremap(AGX_EFUSE_PA, 0x1000U);
    gdev->asc[0].regs = ioremap(gdev->adt.gfx_asc_pa, 0x10000U);
    gdev->asc[1].regs = ioremap(gdev->adt.gfx1_asc_pa, 0x10000U);
    if (!gdev->sgx_mmio || !gdev->pmgr3_mmio || !gdev->efuse_mmio ||
        !gdev->asc[0].regs || !gdev->asc[1].regs) {
        rc = -ENOMEM;
        goto err;
    }

    rc = agx_pmgr_power_on(gdev);
    if (rc) goto err;

    rc = agx_read_gpu_id(gdev);
    if (rc) goto err;

    rc = agx_read_efuse(gdev);
    if (rc) goto err;

    agx_compute_power_model(&gdev->adt, &gdev->leakage, gdev->id.active_cores,
                            gdev->id.clusters, &gdev->power);

    rc = agx_uat_init(gdev);
    if (rc) goto err;

    rc = agx_asc_boot_both(gdev);
    if (rc) goto err;

    rc = drm_dev_register(&gdev->drm, 0);
    if (rc)
        goto err;

    dev_info(gdev->dev, "agx_g17x registered DRM render node\n");
    return 0;

err:
    agx_cleanup_hw(gdev);
    return rc;
}

static void agx_g17x_remove(struct platform_device *pdev)
{
    struct agx_g17x_dev *gdev = platform_get_drvdata(pdev);

    drm_dev_unregister(&gdev->drm);
    agx_cleanup_hw(gdev);
}

static struct platform_driver agx_g17x_pdrv = {
    .probe = agx_g17x_probe,
    .remove = agx_g17x_remove,
    .driver = {
        .name = "agx-g17x",
    },
};

static struct platform_device *agx_g17x_pdev;

static int __init agx_g17x_mod_init(void)
{
    int rc;

    rc = platform_driver_register(&agx_g17x_pdrv);
    if (rc)
        return rc;

    agx_g17x_pdev = platform_device_register_simple("agx-g17x", -1, NULL, 0);
    if (IS_ERR(agx_g17x_pdev)) {
        rc = PTR_ERR(agx_g17x_pdev);
        agx_g17x_pdev = NULL;
        platform_driver_unregister(&agx_g17x_pdrv);
        return rc;
    }
    return 0;
}

static void __exit agx_g17x_mod_exit(void)
{
    if (agx_g17x_pdev)
        platform_device_unregister(agx_g17x_pdev);
    platform_driver_unregister(&agx_g17x_pdrv);
}

module_init(agx_g17x_mod_init);
module_exit(agx_g17x_mod_exit);

MODULE_LICENSE("GPL");
MODULE_AUTHOR("j714c-linux");
MODULE_DESCRIPTION("Apple G17X (T6050) GPU DRM driver");
