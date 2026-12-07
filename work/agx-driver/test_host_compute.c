// SPDX-License-Identifier: GPL-2.0-only
/*
 * Host test: agx_cwave.c against Gravity's compute_wave() + the G17X changes (golden data from
 * gen_compute_h.py). Every wave of a 4200-command chain (32 queue recreations) must serialize to the same
 * bytes; ten waves are compared in full to locate a difference.
 * build: cc -O2 -Wall -Wextra -I. -o test_host_compute test_host_compute.c agx_cwave.c   (needs agx_compute_golden.h)
 */
#include <stdio.h>
#include <stdlib.h>
#include "agx_cwave.h"
#include "agx_compute_golden.h"

static unsigned char buf[1 << 20];
static size_t blen;

static void put(const void *p, size_t n) { memcpy(buf + blen, p, n); blen += n; }
static void le(unsigned long long v, int n) { int i; for (i = 0; i < n; i++) buf[blen++] = (unsigned char)(v >> (8 * i)); }

static void serialize(const struct agx_cw_wave *w)
{
    static const unsigned char zeros[0x10000];
    int kind;
    u32 i;

    blen = 0;
    for (kind = 1; kind <= 3; kind++)
        for (i = 0; i < w->nops; i++) {
            const struct agx_cw_op *o = &w->ops[i];
            if (o->kind != kind)
                continue;
            le(kind, 1); le(o->va, 8); le(o->len, 4);
            put(o->data_off == AGX_CW_ZERO ? zeros : &w->arena[o->data_off], o->len);
        }
    for (i = 0; i < w->nflags; i++) {
        le(4, 1); le(w->flags[i].va, 8); le(w->flags[i].flag_class, 4);
    }
    le(5, 1); le(w->final, 8); le(((u32)w->epoch << 1) | (w->recreate ? 1U : 0U), 4);
    le(6, 1); le(w->before.channel, 4); le(w->before.channel, 4); le(w->before.channel, 4);
    le(w->before.pointers, 4); le(w->before.queue_limit, 4); le(w->after.pointers, 4); le(w->after.queue_limit, 4);
}

static unsigned long long fnv64(const unsigned char *p, size_t n)
{
    unsigned long long h = 0xcbf29ce484222325ULL;
    size_t i;

    for (i = 0; i < n; i++)
        h = (h ^ p[i]) * 0x100000001b3ULL;
    return h;
}

int main(void)
{
    static struct agx_cw_wave w;
    struct agx_cw_addrs a;
    unsigned n, bad = 0, fulls = 0;
    size_t k;

    agx_cw_initial_addrs(&a);
    for (n = 0; n < AGX_GOLD_N; n++) {
        u64 base = 0x10001010000ULL + (u64)(n % 7) * 0x100000ULL;
        int rc = agx_cw_build(&a, n, base, base + 0x30, &w);

        if (rc) {
            printf("wave %u: build rc %d\n", n, rc);
            return 1;
        }
        serialize(&w);
        for (k = 0; k < sizeof(agx_gold_full) / sizeof(agx_gold_full[0]); k++) {
            size_t j, lim;

            if (agx_gold_full[k].n != n)
                continue;
            fulls++;
            lim = blen < agx_gold_full[k].len ? blen : agx_gold_full[k].len;
            for (j = 0; j < lim && buf[j] == agx_gold_full[k].data[j]; j++)
                ;
            if (j != lim || blen != agx_gold_full[k].len)
                printf("wave %u: full mismatch at byte %zu (len %zu vs %u)\n", n, j, blen, agx_gold_full[k].len);
        }
        if (fnv64(buf, blen) != agx_gold_hash[n]) {
            if (bad < 8)
                printf("wave %u (epoch %u%s): hash mismatch\n", n, w.epoch, w.recreate ? ", recreate" : "");
            bad++;
        }
        a = w.addrs;
    }
    printf("%u/%u waves byte-exact, %u full comparisons\n", AGX_GOLD_N - bad, AGX_GOLD_N, fulls);
    return bad ? 1 : 0;
}
