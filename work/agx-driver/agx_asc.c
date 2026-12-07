// SPDX-License-Identifier: GPL-2.0-only
/*
 * T6050 PMGR, GPU ID/eFuse discovery, and dual-ASC RTKit cold-boot handshake.
 *
 * RTKit protocol as documented by the Asahi Linux project; G17G boot sequence:
 * Derived from Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only).
 */
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/iopoll.h>

#include "agx_g17x.h"

#define ASC_CPU_CONTROL     0x0044U
#define ASC_CPU_RUN         BIT(4)
#define ASC_CPU_STATUS      0x0048U
#define ASC_INBOX_CTRL      0x8110U
#define ASC_OUTBOX_CTRL     0x8114U
#define ASC_MBOX_FULL       BIT(16)
#define ASC_MBOX_EMPTY      BIT(17)
#define ASC_INBOX0          0x8800U
#define ASC_INBOX1          0x8808U
#define ASC_OUTBOX0         0x8830U
#define ASC_OUTBOX1         0x8838U

#define MGMT_TYPE(m)        (((m) >> 52) & 0xFFU)
#define MGMT_MSG(t, p)      (((u64)(t) << 52) | (u64)(p))

static int pmgr_set_state(struct agx_g17x_dev *gdev, u32 off, u32 target)
{
    void __iomem *reg = gdev->pmgr3_mmio + off;
    u32 val = readl(reg);

    val = (val & ~(BIT(31) | 0xFU)) | (target & 0xFU);
    writel(val, reg);
    return readl_poll_timeout(reg, val, ((val >> 4) & 0xFU) == target, 100, 100000);
}

int agx_pmgr_power_on(struct agx_g17x_dev *gdev)
{
    u32 val;
    int rc;

    if ((readl(gdev->pmgr3_mmio + AGX_PMGR_PS_GFX) >> 4 & 0xFU) == 0xFU)
        return 0;

    rc = pmgr_set_state(gdev, AGX_PMGR_PS_AFR, 0xFU);
    if (rc) {
        dev_err(gdev->dev, "PMGR PS_AFR power-on timeout\n");
        return rc;
    }
    rc = pmgr_set_state(gdev, AGX_PMGR_PS_GFX, 0xFU);
    if (rc) {
        dev_err(gdev->dev, "PMGR PS_GFX power-on timeout\n");
        return rc;
    }

    val = readl(gdev->sgx_mmio + AGX_SGX_FENDER_GATING);
    writel(val & ~0x6U, gdev->sgx_mmio + AGX_SGX_FENDER_GATING);
    writel(0U, gdev->sgx_mmio + AGX_SGX_UAT_TLB_INV);
    wmb();
    return 0;
}

int agx_read_gpu_id(struct agx_g17x_dev *gdev)
{
    struct agx_gpu_id *id = &gdev->id;
    u64 packed = 0;
    u32 i;

    id->version = readl(gdev->sgx_mmio + AGX_SGX_REG_VERSION);
    id->counts = readl(gdev->sgx_mmio + AGX_SGX_REG_COUNTS);
    for (i = 0; i < 3; i++) {
        id->masks[i] = readl(gdev->sgx_mmio + AGX_SGX_REG_COREMASK0 + i * 4U);
        packed |= (u64)id->masks[i] << (32U * i);
    }

    id->family = (id->version >> 24) & 0xFFU;
    id->variant_code = (id->version >> 16) & 0xFFU;
    id->revision = (id->version >> 8) & 0xFFU;
    id->cores_per_cluster = id->counts & 0xFFU;
    id->clusters_per_die = (id->counts >> 8) & 0xFFU;
    id->dies = (id->counts >> 16) & 0xFU;
    id->clusters = id->dies * id->clusters_per_die;

    if (id->family != 0xBU || !id->cores_per_cluster || id->clusters == 0 || id->clusters > 4) {
        dev_err(gdev->dev, "unexpected GPU ID version=0x%x counts=0x%x\n",
                id->version, id->counts);
        return -ENODEV;
    }

    id->total_active_cores = 0;
    for (i = 0; i < id->clusters; i++) {
        u64 mask = (packed >> (i * id->cores_per_cluster)) &
                   ((1ULL << id->cores_per_cluster) - 1ULL);
        id->core_masks[i] = mask;
        id->active_cores[i] = hweight64(mask);
        id->total_active_cores += id->active_cores[i];
    }

    dev_info(gdev->dev,
             "G17X ID: ver=0x%08x rev=0x%02x clusters=%u cores=[%u,%u,%u,%u] total=%u\n",
             id->version, id->revision, id->clusters,
             id->active_cores[0], id->active_cores[1],
             id->active_cores[2], id->active_cores[3],
             id->total_active_cores);
    return 0;
}

int agx_read_efuse(struct agx_g17x_dev *gdev)
{
    u32 w198 = readl(gdev->efuse_mmio + AGX_EFUSE_OFF_198);
    u32 w19c = readl(gdev->efuse_mmio + AGX_EFUSE_OFF_19C);
    u32 w1a0 = readl(gdev->efuse_mmio + AGX_EFUSE_OFF_1A0);

    agx_decode_efuse_leakage(w198, w19c, w1a0, &gdev->leakage);
    return 0;
}

static int asc_send(struct agx_g17x_dev *gdev, struct agx_asc *asc, u64 msg0, u32 ep)
{
    u32 ctrl;

    writeq(msg0, asc->regs + ASC_INBOX0);
    writeq((u64)(ep & 0xFFU), asc->regs + ASC_INBOX1);
    return readl_poll_timeout(asc->regs + ASC_INBOX_CTRL, ctrl,
                              !(ctrl & ASC_MBOX_FULL), 10, 100000);
}

static void asc_start_ep(struct agx_g17x_dev *gdev, struct agx_asc *asc, u32 ep)
{
    asc_send(gdev, asc, MGMT_MSG(5, ((u64)ep << 32) | 2ULL), 0U);
}

static int asc_step(struct agx_g17x_dev *gdev, struct agx_asc *asc, bool *worked)
{
    u32 ctrl = readl(asc->regs + ASC_OUTBOX_CTRL);
    u64 msg0, msg1;
    u32 ep;

    *worked = false;
    if (ctrl & ASC_MBOX_EMPTY)
        return 0;

    msg0 = readq(asc->regs + ASC_OUTBOX0);
    msg1 = readq(asc->regs + ASC_OUTBOX1);
    ep = (u32)(msg1 & 0xFFU);
    *worked = true;

    if (ep == 0U) {
        u32 type = MGMT_TYPE(msg0);
        if (type == 1U) {
            u32 max_v = (u32)((msg0 >> 16) & 0xFFFFU);
            u32 min_v = (u32)(msg0 & 0xFFFFU);
            dev_info(gdev->dev, "%s RTKit mgmt versions %u..%u\n", asc->name, min_v, max_v);
            return asc_send(gdev, asc, MGMT_MSG(2, ((u64)max_v << 16) | max_v), 0U);
        } else if (type == 8U) {
            u32 last = (u32)((msg0 >> 51) & 1U);
            u32 base = (u32)((msg0 >> 32) & 7U);
            u32 bmap = (u32)(msg0 & 0xFFFFFFFFU);
            u32 i;
            for (i = 0; i < 32U; i++) {
                if ((bmap & BIT(i)) && asc->ep_count < ARRAY_SIZE(asc->eps))
                    asc->eps[asc->ep_count++] = base * 32U + i;
            }
            asc_send(gdev, asc,
                     MGMT_MSG(8, ((u64)last << 51) | ((u64)base << 32) | (last ? 0ULL : 1ULL)), 0U);
            if (last) {
                for (i = 0; i < asc->ep_count; i++) {
                    if (asc->eps[i] > 0U && asc->eps[i] < 0x10U)
                        asc_start_ep(gdev, asc, asc->eps[i]);
                }
                asc_send(gdev, asc, MGMT_MSG(0xB, 0x20ULL), 0U);
            }
            return 0;
        } else if (type == 7U) {
            asc->iop_pwr = (u32)(msg0 & 0xFFFFU);
            return 0;
        } else if (type == 0xBU) {
            asc->ap_pwr = (u32)(msg0 & 0xFFFFU);
            return 0;
        } else if (type == 4U) {
            return 0;
        }
        dev_warn(gdev->dev, "%s unhandled mgmt msg 0x%llx\n", asc->name, msg0);
        return 0;
    }

    if (ep == 0x20U) {
        u32 tag = (u32)((msg0 >> 48) & 0xFFFFU);
        if (tag == 0x09U) {
            asc->init_ack = true;
            asc->ack_msg = msg0;
            return 0;
        } else if (tag == 0x42U) {
            asc->events++;
            return 0;
        }
    }

    if (ep == 0x01U) {
        u32 type = (u32)((msg0 >> 52) & 0xFFFU);
        u64 dva = msg0 & ((1ULL << 44) - 1ULL);

        if (!asc->crash_started && type == 1U && dva != 0ULL) {
            asc->crash_started = true;
            asc->crash_dva = dva;
            dev_info(gdev->dev, "%s crash buf prealloc dva=0x%llx\n", asc->name, dva);
            return 0;
        }
        dev_err(gdev->dev, "%s FIRMWARE CRASH msg0=0x%016llx\n", asc->name, msg0);
        return -EIO;
    }

    dev_dbg(gdev->dev, "%s ep=0x%02x msg0=0x%016llx\n", asc->name, ep, msg0);
    return 0;
}

static int start_asc_mgmt(struct agx_g17x_dev *gdev, struct agx_asc *asc)
{
    unsigned long deadline = jiffies + msecs_to_jiffies(5000);
    u32 ctrl;
    int rc;

    ctrl = readl(asc->regs + ASC_CPU_CONTROL);
    writel(ctrl | ASC_CPU_RUN, asc->regs + ASC_CPU_CONTROL);
    rc = asc_send(gdev, asc, MGMT_MSG(6, 0x220ULL), 0U);
    if (rc)
        return rc;

    while (asc->iop_pwr != 0x20U || asc->ap_pwr != 0x20U) {
        bool worked = false;
        rc = asc_step(gdev, asc, &worked);
        if (rc)
            return rc;
        if (time_after(jiffies, deadline)) {
            dev_err(gdev->dev, "%s management handshake timeout (iop=0x%x ap=0x%x)\n",
                    asc->name, asc->iop_pwr, asc->ap_pwr);
            return -ETIMEDOUT;
        }
        if (!worked)
            usleep_range(50, 150);
    }
    asc_start_ep(gdev, asc, 0x20U);
    asc_start_ep(gdev, asc, 0x21U);
    return 0;
}

int agx_asc_boot_both(struct agx_g17x_dev *gdev)
{
    static const u64 desc_vas[2] = { AGX_PRIMARY_ROOT_VA, AGX_SECONDARY_ROOT_VA };
    unsigned long deadline;
    u32 i;
    int rc;

    gdev->asc[0].name = "primary";
    gdev->asc[1].name = "secondary";
    gdev->asces_started = true;

    for (i = 0; i < 2; i++) {
        rc = start_asc_mgmt(gdev, &gdev->asc[i]);
        if (rc)
            return rc;
    }

    agx_dc_civac_range(gdev->uat.shared_l2_va, AGX_PAGE_SIZE);
    for (i = 0; i < 2; i++) {
        u64 msg = ((u64)AGX_MSG_INITDATA << 48) | (desc_vas[i] & ((1ULL << 44) - 1ULL));
        rc = asc_send(gdev, &gdev->asc[i], msg, 0x20U);
        if (rc)
            return rc;
    }

    deadline = jiffies + msecs_to_jiffies(5000);
    while (!gdev->asc[0].init_ack || !gdev->asc[1].init_ack) {
        bool any = false;
        for (i = 0; i < 2; i++) {
            bool worked = false;
            rc = asc_step(gdev, &gdev->asc[i], &worked);
            if (rc)
                return rc;
            any |= worked;
        }
        if (time_after(jiffies, deadline)) {
            dev_err(gdev->dev, "INITDATA ACK timeout (pri=%d sec=%d)\n",
                    gdev->asc[0].init_ack, gdev->asc[1].init_ack);
            return -ETIMEDOUT;
        }
        if (!any)
            usleep_range(50, 150);
    }

    gdev->ready = true;
    dev_info(gdev->dev, "dual INITDATA ACK: primary=0x%016llx secondary=0x%016llx\n",
             gdev->asc[0].ack_msg, gdev->asc[1].ack_msg);
    return 0;
}

void agx_asc_stop_both(struct agx_g17x_dev *gdev)
{
    u32 i;

    if (!gdev->asces_started)
        return;
    for (i = 0; i < 2; i++) {
        if (gdev->asc[i].regs) {
            u32 ctrl = readl(gdev->asc[i].regs + ASC_CPU_CONTROL);
            writel(ctrl & ~ASC_CPU_RUN, gdev->asc[i].regs + ASC_CPU_CONTROL);
        }
    }
    wmb();
    msleep(5);
    gdev->asces_started = false;
    gdev->ready = false;
}

int agx_asc_send_ep(struct agx_g17x_dev *gdev, u32 idx, u64 msg0, u32 ep)
{
    if (idx >= 2U)
        return -EINVAL;
    return asc_send(gdev, &gdev->asc[idx], msg0, ep);
}

int agx_asc_poll(struct agx_g17x_dev *gdev)
{
    bool any;
    u32 guard = 0;

    do {
        bool w0 = false, w1 = false;
        int rc;

        rc = asc_step(gdev, &gdev->asc[0], &w0);
        if (rc)
            return rc;
        rc = asc_step(gdev, &gdev->asc[1], &w1);
        if (rc)
            return rc;
        any = w0 || w1;
        guard++;
    } while (any && guard < 1024U);
    return 0;
}
