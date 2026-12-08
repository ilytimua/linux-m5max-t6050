// SPDX-License-Identifier: GPL-2.0-only
/*
 * G17X compute continuation ("wave") builder, one command per wave.
 *
 * Derived from Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only):
 * compute_wave() (g17g_compute_queue.py), the compute object builders (g17g_compute.py), the queue/epoch
 * address rules (g17g_backend.py) and the record builders (g17g.py). The G17X changes are those of the
 * validated strict-chain runs (G17X_COMPUTE_SPEC): 4-cluster scratch offsets in a 32-page window,
 * resource registers +0x2980, hwbuf ID in register 0x14028, the G17X work-item tail, the G17X
 * shared-support layout for recreated queues, and no host writes to shared support +0x00/+0x40.
 * Output order and bytes match the Python reference exactly (test_host_compute.c checks 4200 waves).
 */
#include "agx_cwave.h"

#define PAGE                    0x4000ULL

/* Firmware VAs of the queue-zero objects and global records (Gravity's compute_addresses()). */
#define CW_STATE                0xFFFFFC2000020000ULL
#define CW_SHARED_SUPPORT       0xFFFFFC20C08B0000ULL
#define CW_SHARED_STATE         0xFFFFFC2001608000ULL
#define CW_DISPATCH_A           0xFFFFFC20001C8000ULL
#define CW_DISPATCH_B           0xFFFFFC20C07D8000ULL
#define CW_STATUS_A             0xFFFFFC2000024E48ULL
#define CW_STATUS_B             0xFFFFFC2000024E50ULL
#define CW_ZERO_PAGE            0xFFFFFC2001610000ULL
#define CW_CHANNEL_RING         0xFFFFFC20C07A0000ULL
#define CW_DESCRIPTOR           0xFFFFFC20C0358000ULL
#define CW_EVENT                0xFFFFFC20C05E8000ULL
#define CW_QUEUE_CONTEXT        0xFFFFFC20001D8000ULL

#define CW_Q0_QUEUE             0xFFFFFC20C0000000ULL
#define CW_Q0_ITEM_RING         0xFFFFFC20C0008000ULL
#define CW_Q0_OPTIONAL          0xFFFFFC20C0600000ULL
#define CW_Q0_QUEUE_AUX         0xFFFFFC20C07C0000ULL
#define CW_Q0_SCHEDULER         0xFFFFFC20C08A8100ULL
#define CW_Q0_POINTERS          0xFFFFFC2000010000ULL
#define CW_Q0_JOB_LIST          0xFFFFFC2000000000ULL
#define CW_Q0_SCHEDULER_SLOT    0xFFFFFC2001600000ULL

#define CW_RQ_NORMAL_BASE       0xFFFFFC20C1000000ULL
#define CW_RQ_SHARED_BASE       0xFFFFFC2001800000ULL
#define CW_RQ_EPOCH_STRIDE      0x20000ULL
#define CW_RQ_POOL_SIZE         5U

/* Context-1 (driver-private) addresses. */
#define CW_CLIENT_STATE         0x7200408000ULL
#define CW_QUEUE_CONTEXT_LOW    0x7200438000ULL
#define CW_DESC_LOW             0x7200340000ULL
#define CW_DESC_LOW_RELOC_BASE  0x7202000000ULL
#define CW_PREEMPT_ARENA        0x7204000000ULL
#define CW_SCRATCH              0x7201C00000ULL   /* G17X 32-page window */
#define CW_ROBUSTNESS           0x7201E00000ULL
#define CW_USC_PAGE_LIST        0x7200000000ULL

#define CW_QUEUE_CAPACITY       127U
#define CW_DESC_HIGH_COUNT      0xF1U
#define CW_DESC_LOW_RELOC_ORD   0xBEU
#define CW_DESC_STRIDE          0x1040ULL
#define CW_STORAGE_SLOTS        0x2D3U
#define CW_SCHED_COUNT          0x40U
#define CW_CHANNEL_SLOTS        0x100U
#define CW_CHANNEL_STATE_OFF    0x240U
#define CW_CHANNEL_SLOT_OFF     0x2640U
#define CW_RING_SLOT_SIZE       0x18U
#define CW_QCTX_ITEM_SIZE       0x200U
#define CW_QCTX_ITEM_COUNT      256U
#define CW_DISPATCH_ID          0xC8010000D1ULL
#define CW_DISPATCH_ID_STRIDE   0x20000001FULL
#define CW_DISPATCH_ID_NEWQ     0x200000015ULL
#define CW_QUEUE_GENERATION     0x119U
#define CW_QUEUE_GEN_STRIDE     0x25U
#define CW_HWBUF                0U

#define CW_FLAG_SHARED_UXN      1U
#define CW_FLAG_NORMAL_UXN      2U

/* ---------------------------------------------------------------- little-endian packing */

static inline void put16(u8 *p, u32 o, u16 v) { p[o] = (u8)v; p[o + 1] = (u8)(v >> 8); }
static inline void put32(u8 *p, u32 o, u32 v) { u32 i; for (i = 0; i < 4; i++) p[o + i] = (u8)(v >> (8 * i)); }
static inline void put64(u8 *p, u32 o, u64 v) { u32 i; for (i = 0; i < 8; i++) p[o + i] = (u8)(v >> (8 * i)); }

/* ---------------------------------------------------------------- queue / epoch rules */

static u32 queue_epoch(u64 ordinal)
{
    if (ordinal <= CW_QUEUE_CAPACITY)
        return 0;
    return 1U + (u32)((ordinal - CW_QUEUE_CAPACITY - 1U) / CW_QUEUE_CAPACITY);
}

static u64 queue_start_ordinal(u32 epoch)
{
    return epoch ? 1ULL + CW_QUEUE_CAPACITY + (u64)(epoch - 1U) * CW_QUEUE_CAPACITY : 1ULL;
}

static u32 positive_serial(u64 ordinal, u32 bits)
{
    return (u32)((ordinal - 1ULL) % ((1ULL << bits) - 1ULL) + 1ULL);
}

static u32 storage_index(u64 ordinal)
{
    u64 index = ordinal - 1U, first = CW_DESC_LOW_RELOC_ORD - 1U;

    return (u32)(index < first ? index : first + (index - first) % CW_STORAGE_SLOTS);
}

static u32 queue_generation(u32 epoch)
{
    return positive_serial(CW_QUEUE_GENERATION + (u64)epoch * CW_QUEUE_GEN_STRIDE, 16);
}

static u64 dispatch_identity(u64 ordinal, u32 epoch)
{
    return CW_DISPATCH_ID + (ordinal - 1U) * CW_DISPATCH_ID_STRIDE -
           (u64)epoch * (CW_DISPATCH_ID_STRIDE - CW_DISPATCH_ID_NEWQ);
}

void agx_cw_initial_addrs(struct agx_cw_addrs *a)
{
    a->queue = CW_Q0_QUEUE;
    a->item_ring = CW_Q0_ITEM_RING;
    a->optional = CW_Q0_OPTIONAL;
    a->queue_aux = CW_Q0_QUEUE_AUX;
    a->scheduler = CW_Q0_SCHEDULER;
    a->queue_support = 0;   /* queue zero has none: it uses the global shared support */
    a->pointers = CW_Q0_POINTERS;
    a->job_list = CW_Q0_JOB_LIST;
    a->scheduler_slot = CW_Q0_SCHEDULER_SLOT;
}

static void recreated_addrs(u32 epoch, struct agx_cw_addrs *a)
{
    u64 delta = (u64)((epoch - 1U) % CW_RQ_POOL_SIZE) * CW_RQ_EPOCH_STRIDE;
    u64 normal = CW_RQ_NORMAL_BASE + delta, shared = CW_RQ_SHARED_BASE + delta;

    a->queue = normal;
    a->item_ring = normal + PAGE;
    a->optional = normal + 2 * PAGE;
    a->queue_aux = normal + 3 * PAGE;
    a->scheduler = normal + 4 * PAGE;
    a->queue_support = normal + 6 * PAGE;
    a->pointers = shared;
    a->job_list = shared + PAGE;
    a->scheduler_slot = shared + 2 * PAGE;
}

struct agx_cw_retire agx_cw_transport_state(u64 completed)
{
    struct agx_cw_retire r = { 0, 0, 0 };
    u64 local;

    if (!completed)
        return r;
    local = completed - queue_start_ordinal(queue_epoch(completed)) + 1U;
    r.channel = (u32)(completed & 0xFFU);
    r.pointers = (u32)(2U * local + 1U);
    r.queue_limit = r.pointers;
    return r;
}

/* ---------------------------------------------------------------- op list */

struct builder {
    struct agx_cw_wave *w;
    int err;
};

static u8 *arena(struct builder *b, u32 len, u32 *off)
{
    struct agx_cw_wave *w = b->w;
    u8 *p;

    if (w->arena_len + len > AGX_CW_ARENA) {
        b->err = -EINVAL;
        return NULL;
    }
    *off = w->arena_len;
    p = &w->arena[w->arena_len];
    memset(p, 0, len);
    w->arena_len += (len + 7U) & ~7U;
    return p;
}

static void op(struct builder *b, u8 kind, u64 va, u32 len, u32 data_off)
{
    struct agx_cw_wave *w = b->w;

    if (w->nops >= AGX_CW_MAX_OPS) {
        b->err = -EINVAL;
        return;
    }
    w->ops[w->nops].kind = kind;
    w->ops[w->nops].va = va;
    w->ops[w->nops].len = len;
    w->ops[w->nops].data_off = data_off;
    w->nops++;
}

static void op_zero(struct builder *b, u8 kind, u64 va, u32 len)
{
    op(b, kind, va, len, AGX_CW_ZERO);
}

static void op_u32(struct builder *b, u8 kind, u64 va, u32 v)
{
    u32 off;
    u8 *p = arena(b, 4, &off);

    if (!p)
        return;
    put32(p, 0, v);
    op(b, kind, va, 4, off);
}

static void op_u64(struct builder *b, u8 kind, u64 va, u64 v)
{
    u32 off;
    u8 *p = arena(b, 8, &off);

    if (!p)
        return;
    put64(p, 0, v);
    op(b, kind, va, 8, off);
}

static void flag(struct builder *b, u64 va, u32 cls)
{
    struct agx_cw_wave *w = b->w;
    u32 i, j;

    if (w->nflags >= AGX_CW_MAX_FLAGS) {
        b->err = -EINVAL;
        return;
    }
    /* keep sorted by VA (the reference lists page flags in address order) */
    for (i = 0; i < w->nflags && w->flags[i].va < va; i++)
        ;
    for (j = w->nflags; j > i; j--)
        w->flags[j] = w->flags[j - 1];
    w->flags[i].va = va;
    w->flags[i].flag_class = cls;
    w->nflags++;
}

/* ---------------------------------------------------------------- object builders */

/* G17X shared support (spec §10.2) for a recreated queue. */
static void build_shared_support(u8 *d, u64 firmware_state)
{
    put32(d, 0x00, 0x18);
    put32(d, 0x08, CW_HWBUF);
    put32(d, 0x0C, 2);
    put32(d, 0x10, 2);
    put64(d, 0x14, CW_USC_PAGE_LIST);
    put32(d, 0x1C, 0x80000);
    put32(d, 0x24, 0x1600);
    put32(d, 0x2C, 0x1600);
    put64(d, 0x30, CW_CLIENT_STATE);
    put32(d, 0x38, 0xB);
    put32(d, 0x3C, 0xB);
    put32(d, 0x40, 0x200);
    put64(d, 0x50, CW_CLIENT_STATE);
    put32(d, 0x68, 0xB);
    put64(d, 0x6C, firmware_state);
    put32(d, 0x7C, 1);
    put32(d, 0x80, 2);
}

/* Selector-15 record of a recreated (not first) queue. */
static void build_optional(u8 *d, u64 context_high, u64 shared_control, u64 channel_control,
                           u32 submission_ordinal, u32 token)
{
    static const struct { u32 off; u16 val; } h[] = {
        { 0x1A, 0 }, { 0x1E, 2 }, { 0x22, 2 }, { 0x32, 1 }, { 0x52, 0 }, { 0x5E, 2 }, { 0x62, 0 }, { 0x66, 1 },
    };
    u32 i;

    put32(d, 0x00, 15);
    put64(d, 0x08, CW_QUEUE_CONTEXT_LOW);
    put64(d, 0x10, context_high);
    put16(d, 0x18, 0);
    for (i = 0; i < ARRAY_SIZE(h); i++)
        put16(d, h[i].off, h[i].val);
    put16(d, 0x3E, (u16)submission_ordinal);
    put16(d, 0x5A, (u16)token);
    put64(d, 0x36, shared_control);
    put64(d, 0x4A, channel_control);
    d[0x46] = (u8)CW_HWBUF;
    memset(d + 0x76, 0xFF, 0x10);
}

/* Queue record with the priority-2 family applied. */
static void build_queue_record(u8 *d, const struct agx_cw_addrs *a, u32 generation)
{
    put64(d, 0x00, a->pointers);
    put64(d, 0x08, a->item_ring);
    put64(d, 0x10, a->job_list);
    put64(d, 0x20, 0xFFFFFFFF00000000ULL);
    put64(d, 0x28, 0x0000000200000002ULL);
    put64(d, 0x30, 0xFFFF000000000000ULL);
    put64(d, 0x38, 0x0000000200000000ULL);
    put64(d, 0x40, ((u64)generation << 32) | 0xFFFFFFFFULL);
    put64(d, 0x70, a->queue_aux);
    /* priority 2: priority, mirror, mask, mode, selector */
    put32(d, 0x28, 2);
    put32(d, 0x2C, 2);
    put64(d, 0x30, 0xFFFF000000000000ULL);
    put32(d, 0x38, 0);
    put32(d, 0x3C, 2);
}

struct regs {
    u32 n[40];
    u64 v[40];
};

/*
 * Flush ID in 0x10201/0x10428 (low 6 bits; context ID from bit 8). -1: Gravity's form, the work's local index
 * in its queue epoch (it exceeds 6 bits from local index 64 on). 0..63: that constant ID for every work.
 */
int agx_cw_flush_id = -1;

static void build_registers(struct regs *r, u64 resource, u64 cdm, u64 robustness, u64 ident, u32 local)
{
    const u64 context_work = (1ULL << 8) | (agx_cw_flush_id >= 0 ? ((u32)agx_cw_flush_id & 0x3FU) : local);
    const struct { u32 reg; u64 val; } t[40] = {
        { 0x1A510, resource },
        { 0x1A420, cdm },
        { 0x1A4D0, resource + 0x2980 },
        { 0x1A4D8, resource + 0x2988 },
        { 0x1A4E0, resource + 0x2990 },
        { 0x1A4E8, resource + 0x2998 },
        { 0x1A440, 0x0000000154024201ULL },
        { 0x0D4A1, 0x54B },
        { 0x0D411, 0x0000000200000001ULL },
        { 0x0A599, 0x000000F500400020ULL },
        { 0x1A458, 0x0000000010C08860ULL },
        { 0x101D9, 0x1C },
        { 0x1A089, 0 }, { 0x1A091, 0 }, { 0x1A059, 0 }, { 0x1A061, 0 },
        { 0x1A0B9, 0 }, { 0x1A0C1, 0 }, { 0x101D1, 0 }, { 0x0D479, 0 },
        { 0x1A0E9, 8 },
        { 0x1A141, 0 },
        { 0x107A1, 0xFF0000 },
        { 0x1A540, ident },
        { 0x014A9, ident },
        { 0x0A351, ident },
        { 0x0A731, 0 },
        { 0x10201, context_work },
        { 0x10428, context_work },
        { 0x14028, CW_HWBUF },
        { 0x14070, robustness | 1U },
        { 0x10229, CW_SCRATCH + 0x78800 },
        { 0x140A8, CW_SCRATCH + 0x7A800 },
        { 0x10099, CW_SCRATCH + 0x3C405 },
        { 0x10091, CW_SCRATCH + 0x78400 },
        { 0x0A5C1, CW_SCRATCH + 0x00005 },
        { 0x0A5C9, CW_SCRATCH + 0x3C000 },
        { 0x0A731, 0 },
        { 0x1A440, 0x0000000154024209ULL },
        { 0x0A599, 0x0000006000400020ULL },
    };
    u32 i;

    for (i = 0; i < 40; i++) {
        r->n[i] = t[i].reg;
        r->v[i] = t[i].val;
    }
}

static void put_reg(u8 *d, u32 o, u32 reg, u64 val)
{
    put32(d, o, reg);
    put64(d, o + 4, val);
}

static void build_descriptor(u8 *d, const struct regs *r, u64 scheduler, u64 low, u64 cdm_end, u64 ident,
                             u64 status_a, u64 status_b, u64 shared_control, u64 zero_page,
                             u32 local, u32 lifecycle)
{
    u32 i;

    put32(d, 0x00, 3);                  /* selector */
    put64(d, 0x04, local);              /* submit sequence */
    put32(d, 0x0C, 1);                  /* context ID */
    put64(d, 0x10, scheduler);
    put16(d, 0x18, 0x25);
    put16(d, 0x1A, 0x27);
    put16(d, 0x1C, 0x27);
    put16(d, 0x1E, 0x28);
    for (i = 0; i < 40; i++)
        put_reg(d, 0x40 + 12U * i, r->n[i], r->v[i]);
    put64(d, 0x740, low + 0x40);
    put32(d, 0x748, 40);
    /* secondary copy: 0x10099<-0x0A5C1, 0x10091<-0x0A5C9, 0x0A5C1<-0x10099, 0x0A5C9<-0x10091 */
    put_reg(d, 0x760, 0x10099, r->v[35]);
    put_reg(d, 0x76C, 0x10091, r->v[36]);
    put_reg(d, 0x778, 0x0A5C1, r->v[33]);
    put_reg(d, 0x784, 0x0A5C9, r->v[34]);
    put64(d, 0xE60, low + 0x760);
    put32(d, 0xE68, 4);
    put64(d, 0xED8, r->v[0]);
    put64(d, 0xEE0, cdm_end - 4U);
    put64(d, 0xF08, r->v[6]);
    put32(d, 0xF20, (u32)(ident >> 32));
    put32(d, 0xF28, 0xFFFFFFFFU);
    /* 0xF2C..0xF3C sampler input: none */
    put64(d, 0xF40, CW_DISPATCH_A);
    put64(d, 0xF48, CW_DISPATCH_B);
    put32(d, 0xF50, (local + 1U) << 8);  /* queue submission */
    put32(d, 0xF54, 0);                  /* descriptor index */
    put32(d, 0xF58, 0);                  /* queue ordinal */
    put32(d, 0xF60, lifecycle);
    put64(d, 0xF68, ident & 0xFFFFFFFFULL);
    put64(d, 0xF70, local);
    put64(d, 0xF7C, status_a);
    put64(d, 0xF84, status_b);
    /* 0xF8C/0xF94 user timestamps: none */
    /* G17X tail (spec §9.4) */
    put64(d, 0xFAC, shared_control);
    put32(d, 0xFB4, 0x03000001);
    d[0xFB8] = 0x03;
    d[0xFBF] = 0xD9;
    d[0xFC0] = 0x01;
    put64(d, 0xFC5, zero_page);
    d[0xFCD] = 0x02;
    put16(d, 0xFD4, 0x20);
}

static void build_queue_context_item(u8 *d, u64 descriptor, u64 queue, u32 item)
{
    u64 loc = (descriptor - CW_DESCRIPTOR) / 0x20U;

    put64(d, 0x00, 0x1000000000000004ULL + (u64)item * 4U);
    put64(d, 0x10, descriptor);
    put64(d, 0x18, queue);
    put64(d, 0x20, 0xFFFF080000000001ULL);
    put64(d, 0x28, item);
    put64(d, 0x138, 2);
    put64(d, 0x150, 0x000128039001A002ULL + loc);
    put64(d, 0x158, 0x000020039001A03BULL + loc);
    put64(d, 0x178, 0x003FFFFFFFFFFFFFULL);
    put64(d, 0x180, 1);
}

/* ---------------------------------------------------------------- the wave */

int agx_cw_build(const struct agx_cw_addrs *prev, u64 completed, u64 cdm_base, u64 cdm_end,
                 struct agx_cw_wave *w)
{
    struct builder b = { w, 0 };
    struct agx_cw_addrs *a = &w->addrs;
    u64 start = completed + 1U, ordinal = start, index = completed;
    u64 transport_start, sched, desc_high, desc_low, status_a, status_b, zero_page, event, robustness;
    u64 ident, preempt, shared_control;
    u32 epoch, local, serial, ready, storage, published, off, i;
    struct regs r;
    u8 *p;

    if ((cdm_base | cdm_end) & 3U || !cdm_base || cdm_base >= cdm_end || cdm_end >= (1ULL << 42))
        return -EINVAL;
    memset(w, 0, offsetof(struct agx_cw_wave, arena));
    w->arena_len = 0;
    w->nops = w->nflags = 0;
    *a = *prev;

    epoch = queue_epoch(start);
    transport_start = queue_start_ordinal(epoch);
    w->recreate = epoch && start == transport_start;
    w->epoch = epoch;
    w->final = start;
    published = (u32)start;

    if (w->recreate) {
        static const u32 count[9] = { 1, 1, 1, 1, 2, 1, 1, 1, 1 };
        u64 va[9];
        u32 j;

        recreated_addrs(epoch, a);
        va[0] = a->queue; va[1] = a->item_ring; va[2] = a->optional; va[3] = a->queue_aux;
        va[4] = a->scheduler; va[5] = a->queue_support; va[6] = a->pointers; va[7] = a->job_list;
        va[8] = a->scheduler_slot;
        for (i = 0; i < 9; i++) {
            op_zero(&b, AGX_CW_HIGH, va[i], count[i] * (u32)PAGE);
            for (j = 0; j < count[i]; j++)
                flag(&b, va[i] + j * PAGE, i >= 6 ? CW_FLAG_SHARED_UXN : CW_FLAG_NORMAL_UXN);
        }
        op_u64(&b, AGX_CW_HIGH, a->queue_aux + 0x00, 0x1000000FFFFULL);
        op_u64(&b, AGX_CW_HIGH, a->queue_aux + 0x20, 0x2000000000000ULL);
        op_u64(&b, AGX_CW_HIGH, a->queue_aux + 0x30, 0xFF000000ULL);

        p = arena(&b, (u32)PAGE, &off);
        if (p) {
            build_shared_support(p, prev->pointers);
            op(&b, AGX_CW_HIGH, a->queue_support, (u32)PAGE, off);
        }
        p = arena(&b, 0xC0, &off);
        if (p) {
            build_optional(p, CW_QUEUE_CONTEXT, a->queue_support, a->queue_aux,
                           positive_serial(start, 16), queue_generation(epoch));
            op(&b, AGX_CW_HIGH, a->optional, 0xC0, off);
        }
        p = arena(&b, 0x80, &off);
        if (p) {
            build_queue_record(p, a, queue_generation(epoch));
            op(&b, AGX_CW_HIGH, a->queue, 0x80, off);
        }
        op_u64(&b, AGX_CW_HIGH, a->item_ring, a->optional);
    }
    if (epoch) {
        if (!w->recreate) {
            op_zero(&b, AGX_CW_HIGH, a->scheduler, 2 * (u32)PAGE);
            op_zero(&b, AGX_CW_HIGH, a->job_list, (u32)PAGE);
            op_zero(&b, AGX_CW_HIGH, a->scheduler_slot, (u32)PAGE);
            op_u64(&b, AGX_CW_HIGH, a->queue_support, published);
        }
        op_u64(&b, AGX_CW_HIGH, a->job_list + 8, a->job_list);
    }

    /* the command */
    serial = positive_serial(ordinal, 24);
    local = (u32)(ordinal - transport_start);
    storage = storage_index(ordinal);
    desc_high = CW_DESCRIPTOR + (index % CW_DESC_HIGH_COUNT) * CW_DESC_STRIDE;
    desc_low = ordinal < CW_DESC_LOW_RELOC_ORD ? CW_DESC_LOW + index * CW_DESC_STRIDE :
               CW_DESC_LOW_RELOC_BASE + ((u64)storage + 1U - CW_DESC_LOW_RELOC_ORD) * CW_DESC_STRIDE;
    robustness = CW_ROBUSTNESS + (u64)storage * 0x40U;
    ready = epoch ? 1U : (u32)(index % CW_SCHED_COUNT) + 1U;
    sched = a->scheduler + (u64)(epoch ? ready : index) * 0x100U;
    ident = dispatch_identity(ordinal, epoch);
    status_a = CW_STATUS_A + (u64)storage * 0x10U;
    status_b = CW_STATUS_B + (u64)storage * 0x10U;
    zero_page = CW_ZERO_PAGE + (u64)storage * 0x40U;
    event = CW_EVENT + (u64)storage * 0x40U;
    preempt = CW_PREEMPT_ARENA + (index % 64U) * 3U * PAGE;
    shared_control = w->recreate ? a->queue_support : CW_SHARED_SUPPORT;

    op_zero(&b, AGX_CW_LOW, preempt, 3 * (u32)PAGE);
    op_zero(&b, AGX_CW_LOW, robustness, 0x40);

    build_registers(&r, preempt, cdm_base, robustness, ident, local);
    p = arena(&b, 0x1000, &off);
    if (p) {
        build_descriptor(p, &r, sched, desc_low, cdm_end, ident, status_a, status_b, shared_control,
                         zero_page, local, serial);
        op(&b, AGX_CW_HIGH, desc_high, 0x1000, off);
        op(&b, AGX_CW_LOW, desc_low, 0x1000, off);
    }
    p = arena(&b, 0x100, &off);
    if (p) {
        put64(p, 0x00, a->scheduler_slot + 4U * ready);
        put32(p, 0x08, (u32)index);
        put32(p, 0x10, 0x50);
        op(&b, AGX_CW_HIGH, sched, 0x100, off);
    }
    op_u32(&b, AGX_CW_HIGH, a->scheduler_slot + ready * 4U, 1);
    op_zero(&b, AGX_CW_HIGH, status_a, 8);
    op_zero(&b, AGX_CW_HIGH, status_b, 8);
    op_zero(&b, AGX_CW_HIGH, zero_page, 0x40);
    p = arena(&b, 0x40, &off);
    if (p) {
        put32(p, 0x00, 14);
        put32(p, 0x04, 0x00010000);
        put32(p, 0x08, (serial << 8) | 2U);
        put32(p, 0x10, 0x200);
        op(&b, AGX_CW_HIGH, event, 0x40, off);
    }
    p = arena(&b, 0x10, &off);
    if (p) {
        put64(p, 0, desc_high);
        put64(p, 8, event);
        op(&b, AGX_CW_HIGH, a->item_ring + (1U + 2U * (u64)local) * 8U, 0x10, off);
    }
    p = arena(&b, CW_RING_SLOT_SIZE, &off);
    if (p) {
        bool initial = ordinal == 1 || (w->recreate && local == 0);

        put64(p, 0x00, 0);
        put64(p, 0x08, a->queue);
        put32(p, 0x10, 2);
        put32(p, 0x14, initial ? 0x01000003U : 2U * (local + 1U) + 1U);
        op(&b, AGX_CW_HIGH, CW_CHANNEL_RING + CW_CHANNEL_SLOT_OFF +
           ((ordinal - 1U) % CW_CHANNEL_SLOTS) * CW_RING_SLOT_SIZE, CW_RING_SLOT_SIZE, off);
    }
    p = arena(&b, CW_QCTX_ITEM_SIZE, &off);
    if (p) {
        build_queue_context_item(p, desc_high, a->queue, local);
        op(&b, AGX_CW_HIGH, CW_QUEUE_CONTEXT + ((index + 1U) % CW_QCTX_ITEM_COUNT) * CW_QCTX_ITEM_SIZE,
           CW_QCTX_ITEM_SIZE, off);
    }

    /* priority family, shared state (shared support +0x00/+0x40 are not written on G17X) */
    p = arena(&b, 0x18, &off);
    if (p) {
        put32(p, 0x00, 2);
        put32(p, 0x04, 2);
        put64(p, 0x08, 0xFFFF000000000000ULL);
        put32(p, 0x10, 0);
        put32(p, 0x14, 2);
        op(&b, AGX_CW_HIGH, a->queue + 0x28, 0x18, off);
    }
    op_u32(&b, AGX_CW_HIGH, CW_SHARED_STATE, published);

    /* release */
    w->before = agx_cw_transport_state(completed);
    w->after = agx_cw_transport_state(start);
    if (w->recreate) {
        p = arena(&b, 0x68, &off);
        if (p) {
            put32(p, 0x40, w->after.queue_limit);
            put32(p, 0x50, 0xFFFFFFFFU);
            put32(p, 0x60, 0x500);
            op(&b, AGX_CW_RELEASE, a->pointers, 0x68, off);
        }
    } else {
        op_u32(&b, AGX_CW_RELEASE, a->pointers + 0x40, w->after.queue_limit);
    }
    op_u32(&b, AGX_CW_RELEASE, CW_STATE + CW_CHANNEL_STATE_OFF + 0x20, (u32)(start & 0xFFU));

    w->preempt = preempt;
    w->event = event;
    w->descriptor = desc_high;
    w->status_a = status_a;
    w->status_b = status_b;
    w->shared = shared_control;
    return b.err;
}
