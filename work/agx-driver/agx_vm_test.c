/* SPDX-License-Identifier: MIT */
/*
 * UAPI test for the agx_g17x VM/GEM ioctls: VM create/destroy, GEM create/mmap, VM bind/unbind.
 * Checks return codes and CPU-visible buffer contents; GPU-side translation is exercised by compute.
 * Prints PASS/FAIL per check; exit status = number of failures.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <drm/drm.h>
#include <drm/asahi_drm.h>

#define PG 0x4000ULL
#define KSTART 0x7000000000ULL
#define KEND   0x7400000000ULL

static int fails;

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

static int vm_create(int fd, uint64_t ks, uint64_t ke, uint32_t *id)
{
    struct drm_asahi_vm_create a = { .kernel_start = ks, .kernel_end = ke };
    int r = xioctl(fd, DRM_IOCTL_ASAHI_VM_CREATE, &a);

    if (!r && id)
        *id = a.vm_id;
    return r;
}

static int vm_destroy(int fd, uint32_t id)
{
    struct drm_asahi_vm_destroy a = { .vm_id = id };

    return xioctl(fd, DRM_IOCTL_ASAHI_VM_DESTROY, &a);
}

static int gem_create(int fd, uint64_t size, uint32_t flags, uint32_t vm, uint32_t *h)
{
    struct drm_asahi_gem_create a = { .size = size, .flags = flags, .vm_id = vm };
    int r = xioctl(fd, DRM_IOCTL_ASAHI_GEM_CREATE, &a);

    if (!r && h)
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

static int bind(int fd, uint32_t vm, uint32_t flags, uint32_t h, uint64_t off, uint64_t range, uint64_t addr)
{
    struct drm_asahi_gem_bind_op op = {
        .flags = flags, .handle = h, .offset = off, .range = range, .addr = addr,
    };
    struct drm_asahi_vm_bind a = {
        .vm_id = vm, .num_binds = 1, .stride = sizeof(op), .userptr = (uint64_t)(uintptr_t)&op,
    };

    return xioctl(fd, DRM_IOCTL_ASAHI_VM_BIND, &a);
}

static long mem_available_kib(void)
{
    char line[128];
    long v = -1;
    FILE *f = fopen("/proc/meminfo", "r");

    if (!f)
        return -1;
    while (fgets(line, sizeof(line), f))
        if (sscanf(line, "MemAvailable: %ld kB", &v) == 1)
            break;
    fclose(f);
    return v;
}

#define RW (DRM_ASAHI_BIND_READ | DRM_ASAHI_BIND_WRITE)
#define RO (DRM_ASAHI_BIND_READ)

int main(void)
{
    uint32_t vma = 0, vmb = 0, bo = 0, priv = 0, big = 0;
    uint32_t *p;
    long before, after;
    int fd, i, ok;

    fd = open_render();
    if (fd < 0) {
        fprintf(stderr, "no asahi render node\n");
        return 1;
    }

    /* VM creation */
    check("vm_create A", vm_create(fd, KSTART, KEND, &vma), 0);
    check("vm_create B", vm_create(fd, KSTART, KEND, &vmb), 0);
    check("vm ids distinct and nonzero", vma && vmb && vma != vmb, 1);
    check("vm_create kernel range too small", vm_create(fd, KSTART, KSTART + PG, NULL), -EINVAL);
    check("vm_create kernel range misaligned", vm_create(fd, KSTART + 0x1000, KEND, NULL), -EINVAL);
    check("vm_create kernel range past vm_end", vm_create(fd, KSTART, 1ULL << 42, NULL), -EINVAL);

    /* GEM objects and CPU mapping */
    check("gem_create 4 pages", gem_create(fd, 4 * PG, 0, 0, &bo), 0);
    check("gem_create writeback 64 pages", gem_create(fd, 64 * PG, DRM_ASAHI_GEM_WRITEBACK, 0, &big), 0);
    check("gem_create size 0", gem_create(fd, 0, 0, 0, NULL), -EINVAL);
    check("gem_create vm_id without VM_PRIVATE", gem_create(fd, PG, 0, vma, NULL), -EINVAL);
    check("gem_create VM_PRIVATE unknown vm", gem_create(fd, PG, DRM_ASAHI_GEM_VM_PRIVATE, 999, NULL), -ENOENT);
    check("gem_create VM_PRIVATE for A", gem_create(fd, PG, DRM_ASAHI_GEM_VM_PRIVATE, vma, &priv), 0);

    p = gem_map(fd, bo, 4 * PG);
    check("mmap bo", p != NULL, 1);
    if (p) {
        for (i = 0; i < (int)(4 * PG / 4); i++)
            p[i] = 0xA5000000u | (uint32_t)i;
        munmap(p, 4 * PG);
        p = gem_map(fd, bo, 4 * PG);
        ok = p != NULL;
        for (i = 0; ok && i < (int)(4 * PG / 4); i++)
            ok = p[i] == (0xA5000000u | (uint32_t)i);
        check("bo contents survive remap", ok, 1);
        if (p)
            munmap(p, 4 * PG);
    }

    /* Binding */
    check("bind RW 4 pages", bind(fd, vma, RW, bo, 0, 4 * PG, 0x1000000000ULL), 0);
    check("bind RO 4 pages (same bo, 2nd VA)", bind(fd, vma, RO, bo, 0, 4 * PG, 0x1000100000ULL), 0);
    check("bind RO at 1<<40 (support-region VA)", bind(fd, vma, RO, bo, 0, 4 * PG, 1ULL << 40), 0);
    check("bind single page x16", bind(fd, vma, RO | DRM_ASAHI_BIND_SINGLE_PAGE, bo, PG, 16 * PG,
                                       0x1000200000ULL), 0);
    check("bind 64 pages across L3 boundary", bind(fd, vma, RW, big, 0, 64 * PG, 0x1001FF0000ULL), 0);
    check("bind into kernel range", bind(fd, vma, RW, bo, 0, PG, KSTART + 0x100000), -EINVAL);
    check("bind straddling kernel range", bind(fd, vma, RW, big, 0, 8 * PG, KSTART - 4 * PG), -EINVAL);
    check("bind misaligned addr", bind(fd, vma, RW, bo, 0, PG, 0x1000300000ULL + 0x1000), -EINVAL);
    check("bind misaligned offset", bind(fd, vma, RW, bo, 0x1000, PG, 0x1000300000ULL), -EINVAL);
    check("bind range past object end", bind(fd, vma, RW, bo, PG, 4 * PG, 0x1000300000ULL), -EINVAL);
    check("bind offset past object end", bind(fd, vma, RW, bo, 4 * PG, PG, 0x1000300000ULL), -EINVAL);
    check("bind without READ", bind(fd, vma, DRM_ASAHI_BIND_WRITE, bo, 0, PG, 0x1000300000ULL), -EINVAL);
    check("bind below vm_start", bind(fd, vma, RW, bo, 0, PG, 0), -EINVAL);
    check("bind past vm_end", bind(fd, vma, RW, bo, 0, PG, (1ULL << 42) - PG), -EINVAL);
    check("bind unknown handle", bind(fd, vma, RW, 0xdead, 0, PG, 0x1000300000ULL), -ENOENT);
    check("bind unknown vm", bind(fd, 999, RW, bo, 0, PG, 0x1000300000ULL), -ENOENT);
    check("bind VM_PRIVATE bo into other vm", bind(fd, vmb, RW, priv, 0, PG, 0x1000300000ULL), -EINVAL);
    check("bind VM_PRIVATE bo into own vm", bind(fd, vma, RW, priv, 0, PG, 0x1000300000ULL), 0);
    check("rebind over existing (replace)", bind(fd, vma, RO, big, 4 * PG, 4 * PG, 0x1000000000ULL), 0);

    /* Unbinding */
    check("unbind hole in middle of binding", bind(fd, vma, DRM_ASAHI_BIND_UNBIND, 0, 0, 2 * PG,
                                                   0x1000104000ULL), 0);
    check("unbind with handle", bind(fd, vma, DRM_ASAHI_BIND_UNBIND, bo, 0, PG, 0x1000100000ULL), -EINVAL);
    check("unbind with extra flags", bind(fd, vma, DRM_ASAHI_BIND_UNBIND | RO, 0, 0, PG,
                                          0x1000100000ULL), -EINVAL);
    check("unbind unmapped range", bind(fd, vma, DRM_ASAHI_BIND_UNBIND, 0, 0, 8 * PG, 0x2000000000ULL), 0);
    check("unbind large span", bind(fd, vma, DRM_ASAHI_BIND_UNBIND, 0, 0, 0x10000000ULL, 0x1000000000ULL), 0);

    /* Destruction */
    check("vm_destroy B", vm_destroy(fd, vmb), 0);
    check("vm_destroy B again", vm_destroy(fd, vmb), -ENOENT);
    check("bind into destroyed vm", bind(fd, vmb, RW, bo, 0, PG, 0x1000000000ULL), -ENOENT);
    check("vm_destroy A with live bindings", (bind(fd, vma, RW, bo, 0, 4 * PG, 0x1000000000ULL),
                                              vm_destroy(fd, vma)), 0);
    close(fd);

    /* Leak check: many VMs with bindings, torn down by destroy and by close. */
    before = mem_available_kib();
    for (i = 0; i < 200; i++) {
        uint32_t v, h;
        int f = open_render();

        if (f < 0 || vm_create(f, KSTART, KEND, &v) || gem_create(f, 32 * PG, 0, 0, &h) ||
            bind(f, v, RW, h, 0, 32 * PG, 0x1000000000ULL + (uint64_t)(i % 7) * 0x2000000ULL)) {
            check("stress iteration", -1, 0);
            if (f >= 0)
                close(f);
            break;
        }
        if (i & 1)
            vm_destroy(f, v);
        close(f);
    }
    after = mem_available_kib();
    printf("INFO stress: 200 cycles, MemAvailable delta %ld KiB\n", after - before);
    check("stress leaks under 4 MiB", (before - after) < 4096, 1);

    printf("RESULT %s (%d failures)\n", fails ? "FAIL" : "OK", fails);
    return fails;
}
