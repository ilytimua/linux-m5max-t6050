/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * G17X compute continuation ("wave") builder: the firmware objects of one compute work.
 * Derived from Gravity Linux's G17G drm-shim (https://github.com/ADevWithAnIdea/m1n1, GPL-2.0-only),
 * compute_wave() and its object builders, with the validated G17X changes (spec G17X_COMPUTE_SPEC §9-§12).
 * Pure code: no device access; also built into the host test.
 */
#ifndef AGX_CWAVE_H
#define AGX_CWAVE_H

#include "agx_compat.h"

/* Firmware queue objects that move when a queue is recreated (Gravity's addresses dict). */
struct agx_cw_addrs {
    u64 queue, item_ring, optional, queue_aux, scheduler, queue_support;
    u64 pointers, job_list, scheduler_slot;
};

enum { AGX_CW_HIGH = 1, AGX_CW_LOW = 2, AGX_CW_RELEASE = 3 };
#define AGX_CW_ZERO 0xFFFFFFFFU   /* data_off of an all-zero body */

struct agx_cw_op {
    u8 kind;        /* AGX_CW_HIGH (firmware VA), AGX_CW_LOW (context-1 VA), AGX_CW_RELEASE (firmware VA) */
    u64 va;
    u32 len;
    u32 data_off;   /* into agx_cw_wave.arena, or AGX_CW_ZERO */
};

struct agx_cw_flag {
    u64 va;
    u32 flag_class; /* 0 shared_exec, 1 shared_uxn, 2 normal_uxn */
};

struct agx_cw_retire {
    u32 channel;    /* channel-8 cursor (all three words) */
    u32 pointers;   /* pointer-block +0x00/+0x30/+0x40 */
    u32 queue_limit;/* queue record +0x1C */
};

#define AGX_CW_MAX_OPS   48U
#define AGX_CW_MAX_FLAGS 16U
#define AGX_CW_ARENA     0x8000U

struct agx_cw_wave {
    struct agx_cw_op ops[AGX_CW_MAX_OPS];
    u32 nops;
    struct agx_cw_flag flags[AGX_CW_MAX_FLAGS];
    u32 nflags;
    u8 arena[AGX_CW_ARENA];
    u32 arena_len;
    u64 final;
    u32 epoch;
    bool recreate;
    struct agx_cw_retire before, after;
    struct agx_cw_addrs addrs;   /* addresses after this wave */
    /* per-command facts the driver needs */
    u64 preempt;                 /* context-1 resource area (register 0x1A510) */
    u64 event;                   /* selector-14 record */
    u64 descriptor;              /* selector-3 record (firmware VA) */
    u64 status_a, status_b;      /* completion stamps */
    u64 shared;                  /* shared support object of the work (completion counter at +0x74) */
};

void agx_cw_initial_addrs(struct agx_cw_addrs *a);
struct agx_cw_retire agx_cw_transport_state(u64 completed);
/* One command, completing ordinal completed+1. Returns 0 or -EINVAL. */
extern int agx_cw_flush_id;

int agx_cw_build(const struct agx_cw_addrs *prev, u64 completed, u64 cdm_base, u64 cdm_end,
                 struct agx_cw_wave *w);

#endif /* AGX_CWAVE_H */
