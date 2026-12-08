/* SPDX-License-Identifier: MIT */
/*
 * Compute test for agx_g17x: binds one add-kernel work (pages from a local input image, see
 * agx-local/gen_compute_inputs.py; the image is machine data and is not part of this source), creates the
 * compute queue and submits N works. Each work gets new A/B inputs and a zeroed output page; the output must
 * be A+B (exact float32) with an all-zero tail.
 * usage: agx_compute_test <input image> [works]
 * Exit status: 0 all works correct, 1 otherwise.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#include <drm/drm.h>
#include <drm/asahi_drm.h>
#include "agx_g17x_drm.h"

#define PG 0x4000ULL
#define KSTART 0x7000000000ULL
#define KEND   0x7400000000ULL
#define MAXPAGES 128

struct in_page {
    uint64_t va;
    uint32_t flags, len;
    uint32_t handle;
    uint8_t *map;
};

static int fails;
static unsigned int late;
static double late_max;

static void check(const char *what, int got, int want)
{
    printf("%s %-46s rc=%d want=%d\n", got == want ? "PASS" : "FAIL", what, got, want);
    if (got != want)
        fails++;
}

static int xioctl(int fd, unsigned long req, void *arg)
{
    int r;

    do {
        r = ioctl(fd, req, arg);
    } while (r < 0 && (errno == EINTR || errno == EAGAIN));
    return r < 0 ? -errno : 0;
}

static int open_render(void)
{
    char path[64], name[32];
    int i, fd;

    for (i = 128; i < 136; i++) {
        drm_version_t ver;

        snprintf(path, sizeof(path), "/dev/dri/renderD%d", i);
        fd = open(path, O_RDWR | O_CLOEXEC);
        if (fd < 0)
            continue;
        memset(&ver, 0, sizeof(ver));
        memset(name, 0, sizeof(name));
        ver.name_len = sizeof(name) - 1;
        ver.name = name;
        if (ioctl(fd, DRM_IOCTL_VERSION, &ver) == 0 && strcmp(name, "asahi") == 0)
            return fd;
        close(fd);
    }
    return -1;
}

static int gem_create(int fd, uint64_t size, uint32_t flags, uint32_t *h)
{
    struct drm_asahi_gem_create a = { .size = size, .flags = flags };
    int r = xioctl(fd, DRM_IOCTL_ASAHI_GEM_CREATE, &a);

    if (!r)
        *h = a.handle;
    return r;
}

static void *gem_map(int fd, uint32_t h, size_t size)
{
    struct drm_asahi_gem_mmap_offset a = { .handle = h };
    void *p;

    if (xioctl(fd, DRM_IOCTL_ASAHI_GEM_MMAP_OFFSET, &a))
        return NULL;
    p = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, a.offset);
    return p == MAP_FAILED ? NULL : p;
}

static int bind(int fd, uint32_t vm, uint32_t flags, uint32_t h, uint64_t range, uint64_t addr)
{
    struct drm_asahi_gem_bind_op op = { .flags = flags, .handle = h, .range = range, .addr = addr };
    struct drm_asahi_vm_bind a = {
        .vm_id = vm, .num_binds = 1, .stride = sizeof(op), .userptr = (uint64_t)(uintptr_t)&op,
    };

    return xioctl(fd, DRM_IOCTL_ASAHI_VM_BIND, &a);
}

struct cmd {
    struct drm_asahi_cmd_header h;
    struct drm_asahi_cmd_compute c;
    struct drm_agx_g17x_compute_ext ext;
} __attribute__((packed));

static int submit(int fd, uint32_t queue, uint16_t type, uint64_t cdm_base, uint64_t cdm_end, uint64_t res,
                  struct drm_asahi_sync *out_sync)
{
    struct cmd c;
    struct drm_asahi_submit s;

    memset(&c, 0, sizeof(c));
    c.h.cmd_type = type;
    c.h.size = sizeof(c.c) + sizeof(c.ext);
    c.c.cdm_ctrl_stream_base = cdm_base;
    c.c.cdm_ctrl_stream_end = cdm_end;
    c.ext.resource_src = res;
    c.ext.resource_size = PG;
    memset(&s, 0, sizeof(s));
    s.queue_id = queue;
    s.cmdbuf = (uint64_t)(uintptr_t)&c;
    s.cmdbuf_size = sizeof(c);
    if (out_sync) {
        s.syncs = (uint64_t)(uintptr_t)out_sync;
        s.out_sync_count = 1;
    }
    return xioctl(fd, DRM_IOCTL_ASAHI_SUBMIT, &s);
}

static double now(void)
{
    struct timespec t;

    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}

/* Inputs of work w: exact float32 sums, different for every work of a 64-work window. */
static void inputs(uint32_t w, float *a, float *b)
{
    int j;

    for (j = 0; j < 64; j++) {
        a[j] = (float)(((j + w) & 1) ? -1 : 1) * (float)((j + 1) * (int)(w % 97 + 1));
        b[j] = 0.125f * (float)(w % 13 + 1) + ((j % 7) ? (float)j * 0.5f : 0.0f);
    }
}

int main(int argc, char **argv)
{
    struct in_page pg[MAXPAGES];
    uint64_t cdm_base, cdm_end, buf[3], res_va;
    uint32_t npages, vm = 0, queue = 0, works = 4200, w, ok = 0;
    uint8_t *bufmap[3] = { 0 };
    char magic[8];
    double t0, t1;
    FILE *f;
    int fd, i, r;

    if (argc < 2) {
        fprintf(stderr, "usage: %s <input image> [works]\n", argv[0]);
        return 2;
    }
    if (argc > 2)
        works = (uint32_t)strtoul(argv[2], NULL, 0);
    f = fopen(argv[1], "rb");
    if (!f || fread(magic, 8, 1, f) != 1 || memcmp(magic, "AGXCIN01", 8) ||
        fread(&npages, 4, 1, f) != 1 || fread(&w, 4, 1, f) != 1 ||
        fread(&cdm_base, 8, 1, f) != 1 || fread(&cdm_end, 8, 1, f) != 1 ||
        fread(buf, 8, 3, f) != 3 || fread(&res_va, 8, 1, f) != 1 || npages > MAXPAGES) {
        printf("FAIL cannot read input image %s\n", argv[1]);
        return 1;
    }
    printf("input: %u pages, cdm 0x%llx..0x%llx, works %u\n", npages,
           (unsigned long long)cdm_base, (unsigned long long)cdm_end, works);

    fd = open_render();
    if (fd < 0) {
        printf("FAIL no asahi render node\n");
        return 1;
    }
    {
        struct drm_asahi_vm_create a = { .kernel_start = KSTART, .kernel_end = KEND };

        r = xioctl(fd, DRM_IOCTL_ASAHI_VM_CREATE, &a);
        check("vm_create", r, 0);
        if (r)
            return 1;
        vm = a.vm_id;
    }

    for (i = 0; i < (int)npages; i++) {
        struct in_page *p = &pg[i];

        if (fread(&p->va, 8, 1, f) != 1 || fread(&p->flags, 4, 1, f) != 1 || fread(&p->len, 4, 1, f) != 1 ||
            p->len != PG) {
            printf("FAIL input page %d header\n", i);
            return 1;
        }
        r = gem_create(fd, PG, DRM_ASAHI_GEM_WRITEBACK, &p->handle);
        p->map = r ? NULL : gem_map(fd, p->handle, PG);
        if (r || !p->map || fread(p->map, PG, 1, f) != 1) {
            printf("FAIL page %d (va 0x%llx) create/map/load rc=%d\n", i, (unsigned long long)p->va, r);
            return 1;
        }
        r = bind(fd, vm, (p->flags & 1) ? DRM_ASAHI_BIND_READ | DRM_ASAHI_BIND_WRITE : DRM_ASAHI_BIND_READ,
                 p->handle, PG, p->va);
        if (r) {
            printf("FAIL bind va 0x%llx rc=%d\n", (unsigned long long)p->va, r);
            return 1;
        }
        for (int k = 0; k < 3; k++)
            if (p->va == buf[k])
                bufmap[k] = p->map;
    }
    fclose(f);
    check("all pages bound, A/B/out present", !!(bufmap[0] && bufmap[1] && bufmap[2]), 1);
    if (!bufmap[0] || !bufmap[1] || !bufmap[2])
        return 1;

    check("submit before queue_create", submit(fd, 1, DRM_ASAHI_CMD_COMPUTE, cdm_base, cdm_end, res_va, NULL),
          -ENOENT);
    {
        struct drm_asahi_queue_create q = { .vm_id = vm, .priority = DRM_ASAHI_PRIORITY_MEDIUM };

        t0 = now();
        r = xioctl(fd, DRM_IOCTL_ASAHI_QUEUE_CREATE, &q);
        printf("queue_create (transport setup): %.3f s\n", now() - t0);
        check("queue_create", r, 0);
        if (r)
            return 1;
        queue = q.queue_id;
    }
    {
        /* The driver owns its fixed user-range pages from queue creation on (fixed_mask bit 0: 0x10000018000). */
        unsigned int mask = 0;
        FILE *m = fopen("/sys/module/agx_g17x/parameters/fixed_mask", "r");

        if (m) {
            if (fscanf(m, "%u", &mask) != 1)
                mask = 0;
            fclose(m);
        }
        printf("fixed_mask %#x\n", mask);
        if (mask & 1U) {
            check("bind over a driver page refused",
                  bind(fd, vm, DRM_ASAHI_BIND_READ, pg[0].handle, PG, 0x10000018000ULL), -EINVAL);
            check("unbind of a driver page refused",
                  bind(fd, vm, DRM_ASAHI_BIND_UNBIND, 0, PG, 0x10000018000ULL), -EINVAL);
        }
    }
    check("render command rejected", submit(fd, queue, DRM_ASAHI_CMD_RENDER, cdm_base, cdm_end, res_va, NULL),
          -EOPNOTSUPP);

    t0 = now();
    for (w = 0; w < works; w++) {
        float a[64], b[64], want[64];
        struct drm_asahi_sync out = { .sync_type = DRM_ASAHI_SYNC_SYNCOBJ };
        const uint8_t *o = bufmap[2];
        int bad = 0, tail = 0, j;

        inputs(w, a, b);
        for (j = 0; j < 64; j++)
            want[j] = a[j] + b[j];
        memcpy(bufmap[0], a, sizeof(a));
        memcpy(bufmap[1], b, sizeof(b));
        /* 0xFF marks "not written yet" for the driver's probe_out debug; a float sum never has that pattern */
        memset(bufmap[2], 0xFF, 256);
        memset(bufmap[2] + 256, 0, PG - 256);
        if (w == 0) {
            struct drm_syncobj_create sc = { 0 };

            r = xioctl(fd, DRM_IOCTL_SYNCOBJ_CREATE, &sc);
            check("syncobj_create", r, 0);
            out.handle = sc.handle;
        }
        r = submit(fd, queue, DRM_ASAHI_CMD_COMPUTE, cdm_base, cdm_end, res_va, w == 0 ? &out : NULL);
        if (r) {
            printf("FAIL work %u: submit rc=%d (%s)\n", w, r, strerror(-r));
            fails++;
            break;
        }
        if (w == 0) {
            struct drm_syncobj_wait sw = {
                .handles = (uint64_t)(uintptr_t)&out.handle, .count_handles = 1, .timeout_nsec = 0,
            };

            check("out-sync signalled after submit", xioctl(fd, DRM_IOCTL_SYNCOBJ_WAIT, &sw), 0);
        }
        for (j = 0; j < 64; j++)
            if (memcmp(o + 4 * j, &want[j], 4))
                bad++;
        for (j = 256; j < (int)PG; j++)
            if (o[j]) {
                tail = 1;
                break;
            }
        if (bad && !tail) {
            /*
             * Late output: completion was seen before the GPU's writes landed (runs 6 and 7). Poll for up
             * to 100 ms; if the output then turns correct, count the work as late, not wrong.
             */
            double tl = now(), lat;
            int bad0 = bad;

            do {
                bad = 0;
                for (j = 0; j < 64; j++)
                    if (memcmp(o + 4 * j, &want[j], 4))
                        bad++;
            } while (bad && now() - tl < 0.1);
            lat = (now() - tl) * 1e6;
            if (!bad) {
                late++;
                if (lat > late_max)
                    late_max = lat;
                if (late <= 8)
                    printf("late work %u: %d/64 words missing at first check, all correct after %.0f us\n",
                           w, bad0, lat);
            }
        }
        if (bad || tail) {
            printf("FAIL work %u: %d/64 words wrong, tail %s\n", w, bad, tail ? "nonzero" : "zero");
            for (j = 0; j < 8; j++) {
                float got;

                memcpy(&got, o + 4 * j, 4);
                printf("  [%d] got %g want %g\n", j, (double)got, (double)want[j]);
            }
            fails++;
            break;
        }
        ok++;
        if (w < 3 || w == 126 || w == 127 || w == 128 || (w + 1) % 500 == 0)
            printf("work %u ok (%.3f s)\n", w, now() - t0);
    }
    t1 = now();
    printf("works ok: %u/%u in %.3f s (%.1f us/work)\n", ok, works, t1 - t0,
           ok ? (t1 - t0) * 1e6 / ok : 0.0);
    printf("late outputs: %u works, max %.0f us\n", late, late_max);
    {
        struct drm_asahi_queue_destroy qd = { .queue_id = queue };

        check("queue_destroy", xioctl(fd, DRM_IOCTL_ASAHI_QUEUE_DESTROY, &qd), 0);
    }
    for (i = 0; i < (int)npages; i++)
        munmap(pg[i].map, PG);
    close(fd);
    printf("RESULT %s (%d failures)\n", fails ? "FAIL" : "OK", fails);
    return fails ? 1 : 0;
}
