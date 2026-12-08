// SPDX-License-Identifier: GPL-2.0-only
/*
 * G17X compute: firmware transport setup, one-command waves, and the queue/submit part of the asahi UAPI.
 *
 * Derived from Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only):
 * the setup follows G17GFirstComputeRuntime.execute() with an empty first transport (prepare_control,
 * prepare_firmware, prepare_context, prepare_service, retire_initial_globals), each work follows
 * execute_wave() for a one-command wave, and completion uses continued_compute_completion(). The G17X
 * changes are those validated by the strict-chain runs (G17X_COMPUTE_SPEC; event-ring pages stay mapped).
 *
 * Scope (milestone 2): one compute queue per driver load, in GPU context 1, one work per kick, submits are
 * synchronous. These are the validated conditions; everything else returns -EBUSY or -EOPNOTSUPP.
 */
#include <linux/delay.h>
#include <linux/dma-fence.h>
#include <linux/dma-fence-chain.h>
#include <linux/io.h>
#include <linux/jiffies.h>
#include <linux/ktime.h>
#include <linux/moduleparam.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include <drm/drm_file.h>
#include <drm/drm_syncobj.h>
#include <uapi/drm/asahi_drm.h>

#include "agx_g17x.h"
#include "agx_g17x_drm.h"
#include "agx_compute_tab.h"

#define AGX_CTX_COMPUTE         1U
#define AGX_EP_WORK             0x21U
#define AGX_MSG_SERVICE_NOTIFY  0x0084000000000011ULL
#define AGX_TIMEOUT_MS          2000U
#define AGX_FENCE_TIMEOUT_MS    10000U
#define AGX_CMDBUF_MAX          0x10000U
#define AGX_SYNCS_MAX           64U

/*
 * Fixed user-range pages of context 1, zero-filled, that the driver maps at queue creation.
 *
 * These are the user-range runs of Gravity's native first-compute topology (COMPUTE_CONTEXT1_RUNS),
 * without the pipeline-support region at 0x10000000000 (still bound by userspace), with Gravity's
 * read-only class where Gravity has it. Without any of them, the first work faults on a read at
 * 0x10000018000 (driver run 4). Groups, selected by the fixed_mask module parameter:
 *   bit 0  0x10000018000, 1 page   the page that run 4 faulted on
 *   bit 1  0x1000001C000, 3 pages  the rest of that read-only run
 *   bit 2  0x1000000000,  4 pages  read-only run
 *   bit 3  0x2FFFFFF8000, 1 page   zero page
 *   bit 4  0x1000018000,  1 page   Gravity's robustness buffer (the driver's works use their own)
 *   bit 5  0x10000030000.. 49 pages: the buffers of Gravity's own first work
 */
struct agx_fixed_run {
    u64 va;
    u8 pages;
    u8 ro;
    u8 group;
};

static const struct agx_fixed_run agx_fixed_runs[] = {
    { 0x10000018000ULL, 1, 1, 0 },
    { 0x1000001C000ULL, 3, 1, 1 },
    { 0x1000000000ULL,  4, 1, 2 },
    { 0x2FFFFFF8000ULL, 1, 0, 3 },
    { 0x1000018000ULL,  1, 0, 4 },
    { 0x10000030000ULL, 1, 0, 5 },
    { 0x10000038000ULL, 1, 0, 5 },
    { 0x10000040000ULL, 1, 0, 5 },
    { 0x10000048000ULL, 8, 0, 5 },
    { 0x10000070000ULL, 8, 0, 5 },
    { 0x10000098000ULL, 2, 1, 5 },
    { 0x100000A8000ULL, 2, 0, 5 },
    { 0x100000B8000ULL, 2, 1, 5 },
    { 0x100000C8000ULL, 2, 1, 5 },
    { 0x100000D8000ULL, 2, 1, 5 },
    { 0x100000E8000ULL, 2, 1, 5 },
    { 0x100000F8000ULL, 3, 0, 5 },
    { 0x10000108000ULL, 2, 1, 5 },
    { 0x10000118000ULL, 2, 0, 5 },
    { 0x10000128000ULL, 2, 1, 5 },
    { 0x10000138000ULL, 2, 1, 5 },
    { 0x10000148000ULL, 2, 1, 5 },
    { 0x10000158000ULL, 2, 1, 5 },
    { 0x10000168000ULL, 3, 0, 5 },
};

/* Run 9: bit 0 alone gave 4200/4200 correct works. Unmapped shader loads read zero anyway (soft faults). */
static unsigned int fixed_mask = 0x1;
module_param(fixed_mask, uint, 0444);
MODULE_PARM_DESC(fixed_mask, "groups of fixed user-range zero pages to map in the compute VM (bits 0-5)");

static int flush_id = -1;
module_param(flush_id, int, 0444);
MODULE_PARM_DESC(flush_id, "flush ID for 0x10201/0x10428: -1 = work index in its queue epoch (Gravity), 0..63 = constant");

static unsigned long probe_out;
module_param(probe_out, ulong, 0444);
MODULE_PARM_DESC(probe_out, "debug: user VA of a 256-byte output the test pre-fills with 0xFF; time completion signals against it");

static bool fault_check;
module_param(fault_check, bool, 0444);
MODULE_PARM_DESC(fault_check, "debug: read the UAT fault banks after every completed work and log new faults");

static inline struct agx_g17x_dev *to_gdev(struct drm_device *ddev)
{
    return container_of(ddev, struct agx_g17x_dev, drm);
}

/* ---------------------------------------------------------------- small firmware accessors */

static int fw_rd32(struct agx_g17x_dev *gdev, u64 va, u32 *v)
{
    return agx_uat_fw_read(gdev, va, v, sizeof(*v));
}

static int fw_wr32(struct agx_g17x_dev *gdev, u64 va, u32 v)
{
    return agx_uat_fw_write(gdev, va, &v, sizeof(v));
}

typedef int (*write_fn)(void *ctx, u64 va, const void *src, size_t len);

static int fw_write_cb(void *ctx, u64 va, const void *src, size_t len)
{
    return agx_uat_fw_write(ctx, va, src, len);
}

static int vm_write_cb(void *ctx, u64 va, const void *src, size_t len)
{
    return agx_vm_write_priv(ctx, va, src, len);
}

/* Write len bytes at va: zeros, except [nz_off, nz_off+nz_len) taken from data. */
static int write_sparse(struct agx_g17x_dev *gdev, write_fn fn, void *ctx, u64 va, u32 len,
                        u32 nz_off, u32 nz_len, const u8 *data)
{
    u32 pos = 0;
    int rc = 0;

    while (pos < len && !rc) {
        u32 n;

        if (nz_len && pos >= nz_off && pos < nz_off + nz_len) {
            n = nz_off + nz_len - pos;
            rc = fn(ctx, va + pos, data + (pos - nz_off), n);
        } else {
            u32 stop = (nz_len && pos < nz_off) ? nz_off : len;

            n = min_t(u32, stop - pos, AGX_PAGE_SIZE);
            rc = fn(ctx, va + pos, gdev->compute.zero, n);
        }
        pos += n;
    }
    return rc;
}

static int write_tab(struct agx_g17x_dev *gdev, write_fn fn, void *ctx, const struct agx_cw_write *w)
{
    return write_sparse(gdev, fn, ctx, w->va, w->len, w->nz_off, w->nz_len, agx_cw_blob + w->blob_off);
}

/* Poll the mailboxes until cond() holds. A firmware crash or the timeout ends the wait. */
static int wait_for(struct agx_g17x_dev *gdev, bool (*cond)(struct agx_g17x_dev *, void *), void *arg,
                    const char *what)
{
    unsigned long end = jiffies + msecs_to_jiffies(AGX_TIMEOUT_MS);
    int rc;

    for (;;) {
        rc = agx_asc_poll(gdev);
        if (rc) {
            dev_err(gdev->dev, "compute: firmware error while waiting for %s\n", what);
            return rc;
        }
        if (cond(gdev, arg))
            return 0;
        if (time_after(jiffies, end)) {
            dev_err(gdev->dev, "compute: timeout waiting for %s\n", what);
            return -ETIMEDOUT;
        }
        usleep_range(20, 60);
    }
}

/* ---------------------------------------------------------------- transport state */

struct chan_state {
    u32 w[3];
};

/* Channel-12 (service) cursors. Retries a torn read while the firmware updates its two cursors. */
static struct chan_state ch12_state(struct agx_g17x_dev *gdev)
{
    unsigned long end = jiffies + msecs_to_jiffies(200);
    struct chan_state s;

    for (;;) {
        fw_rd32(gdev, AGX_CW_CH12_STATE0, &s.w[0]);
        fw_rd32(gdev, AGX_CW_CH12_STATE1, &s.w[1]);
        fw_rd32(gdev, AGX_CW_CH12_STATE2, &s.w[2]);
        if (s.w[0] == s.w[1] || time_after(jiffies, end))
            return s;
        usleep_range(20, 60);
    }
}

static bool ch12_is(struct agx_g17x_dev *gdev, u32 a, u32 b, u32 c)
{
    struct chan_state s = ch12_state(gdev);

    return s.w[0] == a && s.w[1] == b && s.w[2] == c;
}

static bool ch12_all(struct agx_g17x_dev *gdev, void *arg)
{
    u32 t = *(u32 *)arg;

    return ch12_is(gdev, t, t, t);
}

struct retire_arg {
    const struct agx_cw_addrs *a;
    struct agx_cw_retire want;
};

static bool retired_is(struct agx_g17x_dev *gdev, const struct agx_cw_addrs *a, struct agx_cw_retire want)
{
    u32 c[3], p[3], limit;

    if (fw_rd32(gdev, AGX_CW_CH8_STATE0, &c[0]) || fw_rd32(gdev, AGX_CW_CH8_STATE1, &c[1]) ||
        fw_rd32(gdev, AGX_CW_CH8_STATE2, &c[2]) || fw_rd32(gdev, a->pointers + 0x00, &p[0]) ||
        fw_rd32(gdev, a->pointers + 0x30, &p[1]) || fw_rd32(gdev, a->pointers + 0x40, &p[2]) ||
        fw_rd32(gdev, a->queue + 0x1C, &limit))
        return false;
    return c[0] == want.channel && c[1] == want.channel && c[2] == want.channel &&
           p[0] == want.pointers && p[1] == want.pointers && p[2] == want.pointers &&
           limit == want.queue_limit;
}

static bool retired_cond(struct agx_g17x_dev *gdev, void *arg)
{
    struct retire_arg *r = arg;

    return retired_is(gdev, r->a, r->want);
}

/* ---------------------------------------------------------------- diagnostics */

static void dump_faults(struct agx_g17x_dev *gdev)
{
    u32 bank;

    for (bank = 0; bank < 16U; bank++) {
        u64 info, addr;

        writel(bank, gdev->sgx_mmio + AGX_SGX_FAULT_BANK);
        info = readq(gdev->sgx_mmio + AGX_SGX_FAULT_INFO);
        addr = readq(gdev->sgx_mmio + AGX_SGX_FAULT_ADDR);
        if (info & 1ULL)
            dev_err(gdev->dev, "compute: UAT fault bank %u info 0x%llx addr 0x%llx\n", bank, info, addr << 6);
    }
    writel(0, gdev->sgx_mmio + AGX_SGX_FAULT_BANK);
    dev_err(gdev->dev, "compute: CDM status 0x%x\n", readl(gdev->sgx_mmio + AGX_SGX_CDM_STATUS));
}

/* ---------------------------------------------------------------- setup (once per firmware boot) */

static int fw_map_new(struct agx_g17x_dev *gdev, u64 va, u32 flag_class)
{
    if (agx_uat_fw_lookup(gdev, va)) {
        dev_err(gdev->dev, "compute: firmware page 0x%llx already owned\n", va);
        return -EEXIST;
    }
    return agx_uat_fw_alloc_map(gdev, va, flag_class) ? 0 : -ENOMEM;
}

static int setup_control(struct agx_g17x_dev *gdev)
{
    u32 one = 1, i;
    int rc;

    if (!ch12_is(gdev, 0, 0, 1)) {
        dev_err(gdev->dev, "compute: service channel not at its initial cursor\n");
        return -EIO;
    }
    for (i = 0; i < 2; i++) {
        rc = agx_asc_send_ep(gdev, i, (u64)AGX_MSG_CTRL_START << 48, AGX_EP_WORK);
        if (rc)
            return rc;
    }
    rc = wait_for(gdev, ch12_all, &one, "compute control start");
    if (rc)
        return rc;

    for (i = 0; i < ARRAY_SIZE(agx_cw_pc_qwords); i++) {
        rc = agx_uat_fw_write(gdev, agx_cw_pc_qwords[i].va, &agx_cw_pc_qwords[i].val, sizeof(u64));
        if (rc)
            return rc;
    }
    for (i = 0; i < ARRAY_SIZE(agx_cw_pc_pages); i++) {
        rc = fw_map_new(gdev, agx_cw_pc_pages[i].va, agx_cw_pc_pages[i].flag_class);
        if (!rc)
            rc = write_tab(gdev, fw_write_cb, gdev, &agx_cw_pc_pages[i].body);
        if (rc)
            return rc;
    }
    agx_uat_flush_all(gdev);
    for (i = 0; i < ARRAY_SIZE(agx_cw_ctx0_aliases); i++) {
        rc = agx_uat_ctx0_alias(gdev, agx_cw_ctx0_aliases[i].low, agx_cw_ctx0_aliases[i].high, true);
        if (rc)
            return rc;
    }
    agx_uat_flush_all(gdev);
    /* G17X USC private-memory pool descriptor (spec §11) */
    return write_tab(gdev, fw_write_cb, gdev, &agx_cw_uma[0]);
}

static int setup_firmware(struct agx_g17x_dev *gdev)
{
    u32 i;
    int rc;

    for (i = 0; i < ARRAY_SIZE(agx_cw_fresh); i++) {
        rc = fw_map_new(gdev, agx_cw_fresh[i].va, agx_cw_fresh[i].flag_class);
        if (rc)
            return rc;
    }
    for (i = 0; i < ARRAY_SIZE(agx_cw_fw_writes); i++) {
        rc = write_tab(gdev, fw_write_cb, gdev, &agx_cw_fw_writes[i]);
        if (rc)
            return rc;
    }
    agx_uat_flush_all(gdev);
    return 0;
}

static int setup_context(struct agx_g17x_dev *gdev, struct agx_vm *vm)
{
    u32 i, n = 0;
    int rc;

    for (i = 0; i < ARRAY_SIZE(agx_cw_ctx_runs); i++) {
        rc = agx_vm_map_priv(vm, agx_cw_ctx_runs[i].va, agx_cw_ctx_runs[i].pages, true);
        if (rc)
            return rc;
    }
    for (i = 0; i < ARRAY_SIZE(agx_cw_ctx_writes); i++) {
        rc = write_tab(gdev, vm_write_cb, vm, &agx_cw_ctx_writes[i]);
        if (rc)
            return rc;
    }
    for (i = 0; i < ARRAY_SIZE(agx_fixed_runs); i++) {
        const struct agx_fixed_run *f = &agx_fixed_runs[i];

        if (!(fixed_mask & BIT(f->group)))
            continue;
        rc = agx_vm_map_fixed(vm, f->va, f->pages, !f->ro);
        if (rc) {
            dev_err(gdev->dev, "compute: fixed page %#llx: %d (user binding there?)\n", f->va, rc);
            return rc;
        }
        n += f->pages;
    }
    dev_info(gdev->dev, "compute: %u fixed user-range pages (mask %#x)\n", n, fixed_mask);
    agx_vm_flush_pt(vm);
    return 0;
}

static int setup_service(struct agx_g17x_dev *gdev)
{
    u32 cursor = 1, i;
    int rc;

    for (i = 0; i < ARRAY_SIZE(agx_cw_service); i++) {
        u64 slot = AGX_CW_CH12_RING + (u64)cursor * AGX_CW_SERVICE_RECORD_SIZE;
        u32 target = cursor + 1, probe[4];
        struct chan_state s;

        if (!ch12_is(gdev, cursor, cursor, cursor)) {
            dev_err(gdev->dev, "compute: service cursor not owned at %u\n", cursor);
            return -EIO;
        }
        rc = agx_uat_fw_read(gdev, slot, probe, sizeof(probe));
        if (rc)
            return rc;
        if (probe[0] | probe[1] | probe[2] | probe[3]) {
            dev_err(gdev->dev, "compute: service slot %u not empty\n", cursor);
            return -EIO;
        }
        /* the table holds the record body only; it goes to this cursor's slot */
        rc = write_sparse(gdev, fw_write_cb, gdev, slot, agx_cw_service[i].len, agx_cw_service[i].nz_off,
                          agx_cw_service[i].nz_len, agx_cw_blob + agx_cw_service[i].blob_off);
        if (!rc)
            rc = fw_wr32(gdev, AGX_CW_CH12_STATE2, target);
        if (rc)
            return rc;
        s = ch12_state(gdev);
        if (!(s.w[0] == target && s.w[1] == target && s.w[2] == target)) {
            if (!(s.w[0] == cursor && s.w[1] == cursor && s.w[2] == target)) {
                dev_err(gdev->dev, "compute: unexpected service publication state\n");
                return -EIO;
            }
            rc = agx_asc_send_ep(gdev, 0, AGX_MSG_SERVICE_NOTIFY, AGX_EP_WORK);
            if (!rc)
                rc = wait_for(gdev, ch12_all, &target, "compute service");
            if (rc)
                return rc;
        }
        cursor = target;
    }
    return 0;
}

static int setup_retire(struct agx_g17x_dev *gdev)
{
    u32 i;
    int rc;

    for (i = 0; i < ARRAY_SIZE(agx_cw_retired); i++) {
        rc = agx_uat_fw_unmap_page(gdev, agx_cw_retired[i]);
        if (rc)
            return rc;
    }
    agx_uat_flush_all(gdev);
    return 0;
}

static int compute_setup(struct agx_g17x_dev *gdev, struct agx_vm *vm)
{
    struct agx_compute_state *cs = &gdev->compute;
    struct agx_cw_retire zero = { 0, 0, 0 };
    int rc;

    if (flush_id < -1 || flush_id > 63)
        return -EINVAL;
    agx_cw_flush_id = flush_id;
    cs->zero = (void *)get_zeroed_page(GFP_KERNEL);
    cs->wave = kvzalloc(sizeof(*cs->wave), GFP_KERNEL);
    if (!cs->zero || !cs->wave)
        return -ENOMEM;
    agx_cw_initial_addrs(&cs->addrs);

    rc = setup_control(gdev);
    if (!rc)
        rc = setup_firmware(gdev);
    if (!rc)
        rc = setup_context(gdev, vm);
    if (!rc)
        rc = setup_service(gdev);
    if (!rc)
        rc = setup_retire(gdev);
    if (!rc && !retired_is(gdev, &cs->addrs, zero)) {
        dev_err(gdev->dev, "compute: new transport is not empty\n");
        rc = -EIO;
    }
    if (rc) {
        dev_err(gdev->dev, "compute: transport setup failed (%d)\n", rc);
        return rc;
    }
    cs->setup_done = true;
    dev_info(gdev->dev, "compute: transport ready (context %u)\n", AGX_CTX_COMPUTE);
    return 0;
}

/*
 * Debug (fault_check): log UAT faults latched by a work that still completed. Logs a bank only when its
 * (info, addr) changes, and at most 16 times per driver load.
 */
static void check_latched_faults(struct agx_g17x_dev *gdev, u64 work)
{
    static u64 last_info[16], last_addr[16];
    static u32 logged;
    u32 bank;

    for (bank = 0; bank < 16U && logged < 16U; bank++) {
        u64 info, addr;

        writel(bank, gdev->sgx_mmio + AGX_SGX_FAULT_BANK);
        info = readq(gdev->sgx_mmio + AGX_SGX_FAULT_INFO);
        addr = readq(gdev->sgx_mmio + AGX_SGX_FAULT_ADDR);
        if (!(info & 1ULL) || (info == last_info[bank] && addr == last_addr[bank]))
            continue;
        last_info[bank] = info;
        last_addr[bank] = addr;
        logged++;
        dev_warn(gdev->dev, "compute: work %llu completed with latched UAT fault bank %u info 0x%llx addr 0x%llx\n",
                 work, bank, info, addr << 6);
    }
    writel(0, gdev->sgx_mmio + AGX_SGX_FAULT_BANK);
}

/* ---------------------------------------------------------------- one work */

/*
 * Completion fence. The status stamps, retirement, the CDM status register and the shared-support counter
 * all change before the work's output is visible (driver runs 6-11: by 5-100 us, once by 3.7 ms). Ring 0's
 * write position comes 100-250 us after the output, and the firmware's event message (EP 0x20, tag 0x42)
 * comes about when the output becomes visible; in run 11 no work had both before its output.
 * fence=1 (default) waits for both, on top of the status stamps; fence=0 is the old status-only check.
 */
static int fence = 1;
module_param(fence, int, 0444);
MODULE_PARM_DESC(fence, "completion fence: 1 = status + ring-0 position + firmware event message (default), 0 = status only");

#define AGX_RING0_POS (AGX_HWDATA_VA + 0x2740U + 0x1CU)
#define AGX_RING0_ENTRIES 0x800U

static u32 fw_event_msgs(struct agx_g17x_dev *gdev)
{
    return gdev->asc[0].events + gdev->asc[1].events;
}

struct done_arg {
    const struct agx_cw_wave *w;
    u32 consumer;
    u32 msgs;       /* firmware event messages counted before the work was published */
    int outcome;    /* 0 pending, 1 complete, -EIO fault */
};

static bool work_done(struct agx_g17x_dev *gdev, void *arg)
{
    struct done_arg *d = arg;
    u32 producer, n, i;
    u64 sa[2], sb, tail[2];

    if (fw_rd32(gdev, AGX_CW_CH13_STATE0 + 0x20, &producer))
        return false;
    n = (producer - d->consumer) & 0xFFU;
    for (i = 0; i < n; i++) {
        u32 words[4];

        if (agx_uat_fw_read(gdev, AGX_CW_CH13_REPORTS + (u64)((d->consumer + i) & 0xFFU) * AGX_CW_REPORT_SIZE,
                            words, sizeof(words)))
            return false;
        if (words[0] == 4 && words[1] == 0 && words[2] == 0 && words[3] == 0xFFFFFFFFU) {
            d->outcome = -EIO;
            return true;
        }
    }
    if (agx_uat_fw_read(gdev, d->w->status_a, sa, sizeof(sa)) ||
        agx_uat_fw_read(gdev, d->w->status_b, &sb, sizeof(sb)) ||
        agx_uat_fw_read(gdev, d->w->descriptor + 0xF2C, tail, sizeof(tail)))
        return false;
    if (!(sa[0] && sa[0] <= sa[1] && sb == sa[1] && tail[0] == sa[0] && tail[1] == sa[1]))
        return false;
    if (fence) {
        u32 pos;

        if (fw_rd32(gdev, AGX_RING0_POS, &pos) || pos != (u32)(d->w->final % AGX_RING0_ENTRIES))
            return false;
        if (fw_event_msgs(gdev) == d->msgs)
            return false;
    }
    d->outcome = 1;
    return true;
}

static int ensure_fw_page(struct agx_g17x_dev *gdev, const struct agx_cw_wave *w, u64 page)
{
    u32 cls = 2, i;

    if (agx_uat_fw_lookup(gdev, page))
        return 0;
    for (i = 0; i < w->nflags; i++)
        if (w->flags[i].va == page)
            cls = w->flags[i].flag_class;
    return agx_uat_fw_alloc_map(gdev, page, cls) ? 0 : -ENOMEM;
}

static int apply_ops(struct agx_g17x_dev *gdev, struct agx_vm *vm, const struct agx_cw_wave *w, u8 kind)
{
    u32 i;
    int rc = 0;

    for (i = 0; i < w->nops && !rc; i++) {
        const struct agx_cw_op *o = &w->ops[i];
        const u8 *data = o->data_off == AGX_CW_ZERO ? NULL : &w->arena[o->data_off];

        if (o->kind != kind)
            continue;
        if (kind == AGX_CW_LOW) {
            rc = agx_vm_ensure_priv(vm, o->va, o->len);
            if (!rc)
                rc = data ? agx_vm_write_priv(vm, o->va, data, o->len) :
                     write_sparse(gdev, vm_write_cb, vm, o->va, o->len, 0, 0, NULL);
        } else {
            u64 pg;

            for (pg = o->va & ~(u64)(AGX_PAGE_SIZE - 1); pg < o->va + o->len && !rc; pg += AGX_PAGE_SIZE)
                rc = ensure_fw_page(gdev, w, pg);
            if (!rc)
                rc = data ? agx_uat_fw_write(gdev, o->va, data, o->len) :
                     write_sparse(gdev, fw_write_cb, gdev, o->va, o->len, 0, 0, NULL);
        }
    }
    return rc;
}


/*
 * Debug (probe_out): find which firmware signal marks the point where a work's output is visible.
 * After the kick, busy-poll every candidate and the output itself (the test pre-fills its first 256 bytes
 * with 0xFF; a float result never has that pattern) and record when each first reaches its final state.
 * lag = t(signal) - t(output visible); a negative lag means the signal came first (unsafe as a fence).
 */
enum { PS_DONE, PS_RETIRE, PS_RING, PS_COUNTER, PS_EVENT, PS_CDM, PS_MSG, PS_OUT, PS_N };
static const char *const ps_name[PS_N] = {
    "done(fence)", "retired", "ring0 pos", "shared+0x74", "event rec", "cdm status", "fw event msg", "output",
};

struct probe_stat {
    u32 seen, early;
    s64 min_lag, max_lag;   /* ns */
};

static struct probe_stat ps_stat[PS_N];
static u32 ps_works, ps_detail, ps_timeouts;
static u64 ps_iters, ps_iter_ns;

static bool out_visible(struct agx_vm *vm)
{
    u32 o[64], j;

    if (agx_vm_read_user(vm, probe_out, o, sizeof(o)))
        return false;
    for (j = 0; j < 64; j++)
        if (o[j] == 0xFFFFFFFFU)
            return false;
    return true;
}

struct probe_pre {
    u32 ring, counter, cdm, msgs;
    u8 event[0x40];
};

static void probe_snapshot(struct agx_g17x_dev *gdev, const struct agx_cw_wave *w, struct probe_pre *p)
{
    fw_rd32(gdev, AGX_RING0_POS, &p->ring);
    fw_rd32(gdev, w->shared + 0x74, &p->counter);
    agx_uat_fw_read(gdev, w->event, p->event, sizeof(p->event));
    p->cdm = readl(gdev->sgx_mmio + AGX_SGX_CDM_STATUS);
    agx_asc_poll(gdev);
    p->msgs = gdev->asc[0].events + gdev->asc[1].events;
}

static void probe_run(struct agx_g17x_dev *gdev, struct agx_vm *vm, const struct agx_cw_wave *w,
                      const struct probe_pre *pre, struct done_arg *da, struct retire_arg *ra)
{
    s64 t[PS_N];
    u32 cdm_vals[4] = { pre->cdm }, ncdm = 1, i, ring_end = 0, iters = 0;
    u64 t0 = ktime_get_ns(), now;
    bool fault = false;

    for (i = 0; i < PS_N; i++)
        t[i] = -1;
    for (;;) {
        u32 v;
        u8 ev[0x40];

        now = ktime_get_ns() - t0;
        iters++;
        /* Drain the firmware mailboxes as wait_for() does: the firmware may stall on a full outbox. */
        if (agx_asc_poll(gdev))
            break;
        if (t[PS_MSG] < 0 && gdev->asc[0].events + gdev->asc[1].events != pre->msgs)
            t[PS_MSG] = now;
        if (t[PS_DONE] < 0) {
            struct done_arg d = *da;

            if (work_done(gdev, &d)) {
                if (d.outcome < 0)
                    fault = true;
                t[PS_DONE] = now;
            }
        }
        if (t[PS_RETIRE] < 0 && retired_cond(gdev, ra))
            t[PS_RETIRE] = now;
        if (t[PS_RING] < 0 && !fw_rd32(gdev, AGX_RING0_POS, &v) && v != pre->ring) {
            t[PS_RING] = now;
            ring_end = v;
        }
        if (t[PS_COUNTER] < 0 && !fw_rd32(gdev, w->shared + 0x74, &v) && v != pre->counter)
            t[PS_COUNTER] = now;
        if (!agx_uat_fw_read(gdev, w->event, ev, sizeof(ev)) && memcmp(ev, pre->event, sizeof(ev)))
            t[PS_EVENT] = now;     /* last change */
        v = readl(gdev->sgx_mmio + AGX_SGX_CDM_STATUS);
        if (v != cdm_vals[ncdm - 1]) {
            t[PS_CDM] = now;       /* last change */
            if (ncdm < ARRAY_SIZE(cdm_vals))
                cdm_vals[ncdm++] = v;
        }
        if (t[PS_OUT] < 0 && out_visible(vm))
            t[PS_OUT] = ktime_get_ns() - t0;
        if (fault)
            break;
        if (t[PS_DONE] >= 0 && t[PS_RETIRE] >= 0 && t[PS_RING] >= 0 && t[PS_COUNTER] >= 0 && t[PS_OUT] >= 0 &&
            t[PS_MSG] >= 0 &&
            now > max(max(max(t[PS_DONE], t[PS_OUT]), max(t[PS_RING], t[PS_COUNTER])), t[PS_MSG]) + 50000)
            break;
        if (now > 5000000) {
            ps_timeouts++;
            break;
        }
    }
    ps_works++;
    ps_iters += iters;
    ps_iter_ns += ktime_get_ns() - t0;
    if (t[PS_OUT] >= 0) {
        for (i = 0; i < PS_OUT; i++) {
            struct probe_stat *st = &ps_stat[i];
            s64 lag;

            if (t[i] < 0)
                continue;
            lag = t[i] - t[PS_OUT];
            if (!st->seen || lag < st->min_lag)
                st->min_lag = lag;
            if (!st->seen || lag > st->max_lag)
                st->max_lag = lag;
            st->seen++;
            if (lag < 0)
                st->early++;
        }
    }
    if (ps_detail < 8 || (ps_detail < 24 && (t[PS_OUT] < 0 || (t[PS_RING] >= 0 && t[PS_RING] < t[PS_OUT]) ||
                                              (t[PS_MSG] >= 0 && t[PS_MSG] < t[PS_OUT])))) {
        ps_detail++;
        dev_info(gdev->dev,
                 "probe work %llu (us from kick): done %lld retired %lld ring %lld (%#x>%#x, want %#llx) counter %lld cdm %lld msg %lld output %lld; %u polls\n",
                 w->final, t[PS_DONE] / 1000, t[PS_RETIRE] / 1000, t[PS_RING] / 1000, pre->ring, ring_end,
                 w->final & 0x7FFULL, t[PS_COUNTER] / 1000, t[PS_CDM] / 1000, t[PS_MSG] / 1000,
                 t[PS_OUT] / 1000, iters);
    }
    if (w->final % 1400U == 0) {
        dev_info(gdev->dev, "probe after %u works (%u timeouts, %llu ns per poll): lag = t(signal) - t(output visible)\n",
                 ps_works, ps_timeouts, ps_iters ? ps_iter_ns / ps_iters : 0ULL);
        for (i = 0; i < PS_OUT; i++)
            dev_info(gdev->dev, "probe   %-13s seen %5u early %5u lag min %6lld max %6lld ns\n", ps_name[i],
                     ps_stat[i].seen, ps_stat[i].early, ps_stat[i].min_lag, ps_stat[i].max_lag);
    }
}

static int compute_run(struct agx_g17x_dev *gdev, struct agx_vm *vm, u64 cdm_base, u64 cdm_end,
                       u64 res_src, u32 res_size)
{
    struct agx_compute_state *cs = &gdev->compute;
    struct agx_cw_wave *w = cs->wave;
    struct retire_arg ra;
    struct done_arg da;
    struct probe_pre pre;
    u32 i, producer;
    int rc;

    rc = agx_cw_build(&cs->addrs, cs->completed, cdm_base, cdm_end, w);
    if (rc)
        return rc;
    rc = agx_asc_poll(gdev);
    if (rc)
        return rc;
    da.msgs = fw_event_msgs(gdev);
    if (!retired_is(gdev, &cs->addrs, w->before)) {
        dev_err(gdev->dev, "compute: predecessor has not retired\n");
        return -EIO;
    }
    /* Return report credits: host word := firmware peer word (channels 13/14 of both mains). */
    for (i = 0; i < ARRAY_SIZE(agx_cw_report_ack); i++) {
        u32 host, peer;

        if (!fw_rd32(gdev, agx_cw_report_ack[i], &host) && !fw_rd32(gdev, agx_cw_report_ack[i] + 0x20, &peer) &&
            host != peer)
            fw_wr32(gdev, agx_cw_report_ack[i], peer);
    }

    rc = apply_ops(gdev, vm, w, AGX_CW_HIGH);
    if (!rc)
        rc = apply_ops(gdev, vm, w, AGX_CW_LOW);
    if (!rc && res_size) {
        void *buf = kvmalloc(res_size, GFP_KERNEL);

        rc = buf ? agx_vm_read_user(vm, res_src, buf, res_size) : -ENOMEM;
        if (!rc)
            rc = agx_vm_write_priv(vm, w->preempt, buf, res_size);
        kvfree(buf);
    }
    if (rc)
        return rc;
    agx_vm_sync_user_bos(vm);
    agx_vm_flush_pt(vm);
    agx_uat_flush_all(gdev);

    rc = fw_rd32(gdev, AGX_CW_CH13_STATE0, &da.consumer);
    if (!rc)
        rc = fw_rd32(gdev, AGX_CW_CH13_STATE0 + 0x20, &producer);
    if (rc)
        return rc;
    if (producer != da.consumer) {
        dev_err(gdev->dev, "compute: report ring not drained\n");
        return -EIO;
    }

    ra.a = &w->addrs;
    ra.want = w->after;
    da.w = w;
    da.outcome = 0;
    if (probe_out)
        probe_snapshot(gdev, w, &pre);
    rc = apply_ops(gdev, vm, w, AGX_CW_RELEASE);
    if (!rc)
        rc = agx_asc_send_ep(gdev, 0, ((u64)AGX_MSG_WORK_KICK << 48) | 0xAULL, AGX_EP_WORK);
    if (rc)
        return rc;
    if (probe_out)
        probe_run(gdev, vm, w, &pre, &da, &ra);

    rc = wait_for(gdev, retired_cond, &ra, "compute retirement");
    if (!rc)
        rc = wait_for(gdev, work_done, &da, "compute completion");
    if (!rc && da.outcome < 0) {
        dev_err(gdev->dev, "compute: work %llu reported a fault\n", w->final);
        rc = -EIO;
    }
    if (rc) {
        dump_faults(gdev);
        return rc;
    }
    cs->completed = w->final;
    cs->addrs = w->addrs;
    if (fault_check)
        check_latched_faults(gdev, w->final);
    agx_vm_sync_user_bos(vm);
    return 0;
}

/* ---------------------------------------------------------------- queues */

static void queue_free(struct agx_g17x_dev *gdev, struct agx_queue *q)
{
    mutex_lock(&gdev->submit_lock);
    if (gdev->compute.queue == q)
        gdev->compute.queue = NULL;
    mutex_unlock(&gdev->submit_lock);
    agx_vm_put(q->vm);
    kfree(q);
}

int agx_ioctl_queue_create(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct agx_g17x_dev *gdev = to_gdev(ddev);
    struct drm_asahi_queue_create *args = data;
    struct agx_file_priv *fpriv = file->driver_priv;
    struct agx_queue *q;
    struct agx_vm *vm;
    u32 id;
    int rc;

    if (args->flags || args->priority > DRM_ASAHI_PRIORITY_REALTIME)
        return -EINVAL;
    if (!gdev->ready)
        return -ENODEV;
    vm = agx_vm_lookup(file, args->vm_id);
    if (!vm)
        return -ENOENT;
    if (vm->kernel_start > AGX_CW_PRIV_START || vm->kernel_end < AGX_CW_PRIV_END) {
        rc = -EINVAL;   /* the driver's compute objects live in [0x7200000000, 0x7300000000) */
        goto err_vm;
    }
    if (vm->context_id != AGX_CTX_COMPUTE) {
        rc = -EBUSY;    /* validated in context 1 only */
        goto err_vm;
    }
    q = kzalloc(sizeof(*q), GFP_KERNEL);
    if (!q) {
        rc = -ENOMEM;
        goto err_vm;
    }
    q->gdev = gdev;
    q->vm = vm;
    q->priority = args->priority;
    q->usc_exec_base = args->usc_exec_base;

    mutex_lock(&gdev->submit_lock);
    if (gdev->compute.queue_used || gdev->compute.failed) {
        rc = -EBUSY;    /* one queue per firmware boot */
    } else {
        rc = compute_setup(gdev, vm);
        if (rc)
            gdev->compute.failed = true;
        else {
            gdev->compute.queue_used = true;
            gdev->compute.queue = q;
        }
    }
    mutex_unlock(&gdev->submit_lock);
    if (rc)
        goto err_q;

    rc = xa_alloc(&fpriv->queues, &id, q, XA_LIMIT(1, U32_MAX), GFP_KERNEL);
    if (rc) {
        queue_free(gdev, q);
        return rc;
    }
    q->id = id;
    args->queue_id = id;
    return 0;

err_q:
    kfree(q);
err_vm:
    agx_vm_put(vm);
    return rc;
}

int agx_ioctl_queue_destroy(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct drm_asahi_queue_destroy *args = data;
    struct agx_file_priv *fpriv = file->driver_priv;
    struct agx_queue *q;

    if (args->pad)
        return -EINVAL;
    q = xa_erase(&fpriv->queues, args->queue_id);
    if (!q)
        return -ENOENT;
    queue_free(to_gdev(ddev), q);
    return 0;
}

void agx_compute_file_close(struct drm_device *ddev, struct drm_file *file)
{
    struct agx_file_priv *fpriv = file->driver_priv;
    struct agx_queue *q;
    unsigned long id;

    xa_for_each(&fpriv->queues, id, q) {
        xa_erase(&fpriv->queues, id);
        queue_free(to_gdev(ddev), q);
    }
}

void agx_compute_fini(struct agx_g17x_dev *gdev)
{
    kvfree(gdev->compute.wave);
    gdev->compute.wave = NULL;
    if (gdev->compute.zero)
        free_page((unsigned long)gdev->compute.zero);
    gdev->compute.zero = NULL;
}

/* ---------------------------------------------------------------- submit */

static int wait_in_syncs(struct drm_file *file, const struct drm_asahi_sync *s, u32 n)
{
    u32 i;
    int rc;

    for (i = 0; i < n; i++) {
        struct dma_fence *f = NULL;
        long t;

        if (s[i].sync_type > DRM_ASAHI_SYNC_TIMELINE_SYNCOBJ)
            return -EINVAL;
        rc = drm_syncobj_find_fence(file, s[i].handle,
                                    s[i].sync_type == DRM_ASAHI_SYNC_TIMELINE_SYNCOBJ ? s[i].timeline_value : 0,
                                    0, &f);
        if (rc)
            return rc;
        t = dma_fence_wait_timeout(f, true, msecs_to_jiffies(AGX_FENCE_TIMEOUT_MS));
        dma_fence_put(f);
        if (t < 0)
            return (int)t;
        if (!t)
            return -ETIMEDOUT;
    }
    return 0;
}

/* Work is complete when submit returns: signal each out-sync with an already-signalled fence. */
static int signal_out_syncs(struct drm_file *file, const struct drm_asahi_sync *s, u32 n)
{
    u32 i;

    for (i = 0; i < n; i++) {
        struct drm_syncobj *obj = drm_syncobj_find(file, s[i].handle);
        struct dma_fence *f;

        if (!obj)
            return -ENOENT;
        f = dma_fence_get_stub();
        if (s[i].sync_type == DRM_ASAHI_SYNC_TIMELINE_SYNCOBJ) {
            struct dma_fence_chain *chain = dma_fence_chain_alloc();

            if (!chain) {
                dma_fence_put(f);
                drm_syncobj_put(obj);
                return -ENOMEM;
            }
            drm_syncobj_add_point(obj, chain, f, s[i].timeline_value);
        } else {
            drm_syncobj_replace_fence(obj, f);
        }
        dma_fence_put(f);
        drm_syncobj_put(obj);
    }
    return 0;
}

int agx_ioctl_submit(struct drm_device *ddev, void *data, struct drm_file *file)
{
    struct agx_g17x_dev *gdev = to_gdev(ddev);
    struct drm_asahi_submit *args = data;
    struct agx_file_priv *fpriv = file->driver_priv;
    struct drm_asahi_sync *syncs = NULL;
    struct agx_queue *q;
    struct agx_vm *vm = NULL;
    u8 *cmdbuf = NULL;
    u32 nsync, pos = 0, i;
    int rc;

    if (args->flags || args->pad || !args->cmdbuf_size || args->cmdbuf_size > AGX_CMDBUF_MAX)
        return -EINVAL;
    nsync = args->in_sync_count + args->out_sync_count;
    if (args->in_sync_count > AGX_SYNCS_MAX || args->out_sync_count > AGX_SYNCS_MAX)
        return -EINVAL;

    if (nsync) {
        syncs = memdup_array_user(u64_to_user_ptr(args->syncs), nsync, sizeof(*syncs));
        if (IS_ERR(syncs))
            return PTR_ERR(syncs);
        for (i = 0; i < nsync; i++)
            if (syncs[i].sync_type > DRM_ASAHI_SYNC_TIMELINE_SYNCOBJ) {
                rc = -EINVAL;
                goto out;
            }
    }
    cmdbuf = memdup_user(u64_to_user_ptr(args->cmdbuf), args->cmdbuf_size);
    if (IS_ERR(cmdbuf)) {
        rc = PTR_ERR(cmdbuf);
        cmdbuf = NULL;
        goto out;
    }

    rc = wait_in_syncs(file, syncs, args->in_sync_count);
    if (rc)
        goto out;

    xa_lock(&fpriv->queues);
    q = xa_load(&fpriv->queues, args->queue_id);
    if (q) {
        vm = q->vm;
        agx_vm_get(vm);
    }
    xa_unlock(&fpriv->queues);
    if (!q) {
        rc = -ENOENT;
        goto out;
    }

    mutex_lock(&gdev->submit_lock);
    while (!rc && pos < args->cmdbuf_size) {
        struct drm_asahi_cmd_header h;
        struct drm_asahi_cmd_compute c;
        struct drm_agx_g17x_compute_ext ext = { 0 };

        if (args->cmdbuf_size - pos < sizeof(h)) {
            rc = -EINVAL;
            break;
        }
        memcpy(&h, cmdbuf + pos, sizeof(h));
        pos += sizeof(h);
        if (h.size > args->cmdbuf_size - pos) {
            rc = -EINVAL;
            break;
        }
        if (h.cmd_type != DRM_ASAHI_CMD_COMPUTE) {
            rc = -EOPNOTSUPP;   /* render and attachments are not implemented on G17X yet */
            break;
        }
        if (h.size != sizeof(c) && h.size != sizeof(c) + sizeof(ext)) {
            rc = -EINVAL;
            break;
        }
        memcpy(&c, cmdbuf + pos, sizeof(c));
        if (h.size > sizeof(c))
            memcpy(&ext, cmdbuf + pos + sizeof(c), sizeof(ext));
        pos += h.size;

        if (c.flags || c.sampler_count || c.sampler_heap ||
            memchr_inv(&c.helper, 0, sizeof(c.helper)) || memchr_inv(&c.ts, 0, sizeof(c.ts)) ||
            ext.flags || ext.resource_size > AGX_G17X_RESOURCE_AREA_SIZE) {
            rc = -EOPNOTSUPP;
            break;
        }
        if (gdev->compute.failed || gdev->compute.queue != q) {
            rc = -EIO;
            break;
        }
        /* q is alive while it is the device's queue: queue_free() clears that under submit_lock */
        rc = compute_run(gdev, vm, c.cdm_ctrl_stream_base, c.cdm_ctrl_stream_end,
                         ext.resource_src, ext.resource_size);
        if (rc && rc != -EINVAL && rc != -EFAULT && rc != -ENOMEM)
            gdev->compute.failed = true;    /* the firmware transport state is unknown now */
    }
    mutex_unlock(&gdev->submit_lock);
    agx_vm_put(vm);

    if (!rc)
        rc = signal_out_syncs(file, syncs + args->in_sync_count, args->out_sync_count);
out:
    kfree(cmdbuf);
    kvfree(syncs);
    return rc;
}
