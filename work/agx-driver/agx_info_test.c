/* SPDX-License-Identifier: MIT */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include <drm/drm.h>
#include <drm/asahi_drm.h>

static int open_render(char *chosen, size_t n)
{
    int i, fd;
    char path[64];

    for (i = 128; i < 136; i++) {
        drm_version_t ver;
        char name[32] = {0};

        snprintf(path, sizeof(path), "/dev/dri/renderD%d", i);
        fd = open(path, O_RDWR | O_CLOEXEC);
        if (fd < 0)
            continue;
        memset(&ver, 0, sizeof(ver));
        ver.name_len = sizeof(name) - 1;
        ver.name = name;
        if (ioctl(fd, DRM_IOCTL_VERSION, &ver) == 0 && strcmp(name, "asahi") == 0) {
            snprintf(chosen, n, "%s", path);
            return fd;
        }
        close(fd);
    }
    return -1;
}

int main(void)
{
    char devpath[64];
    int fd;
    struct drm_asahi_params_global p;
    struct drm_asahi_get_params gp;
    struct drm_asahi_get_time gt;
    unsigned int i, total = 0;

    fd = open_render(devpath, sizeof(devpath));
    if (fd < 0) {
        fprintf(stderr, "No 'asahi' DRM render node found in /dev/dri/renderD128..135\n");
        return 1;
    }

    memset(&p, 0, sizeof(p));
    memset(&gp, 0, sizeof(gp));
    gp.pointer = (unsigned long long)(uintptr_t)&p;
    gp.size = sizeof(p);
    if (ioctl(fd, DRM_IOCTL_ASAHI_GET_PARAMS, &gp) < 0) {
        perror("DRM_IOCTL_ASAHI_GET_PARAMS");
        close(fd);
        return 1;
    }

    memset(&gt, 0, sizeof(gt));
    if (ioctl(fd, DRM_IOCTL_ASAHI_GET_TIME, &gt) < 0) {
        perror("DRM_IOCTL_ASAHI_GET_TIME");
        close(fd);
        return 1;
    }

    printf("Device: %s\n", devpath);
    printf("  chip_id:     0x%x\n", p.chip_id);
    printf("  gpu:         G%u%c rev 0x%02x\n", p.gpu_generation, (char)p.gpu_variant, p.gpu_revision);
    printf("  geometry:    %u die(s), %u clusters, %u cores/cluster\n",
           p.num_dies, p.num_clusters_total, p.num_cores_per_cluster);
    printf("  core_masks: ");
    for (i = 0; i < p.num_clusters_total && i < DRM_ASAHI_MAX_CLUSTERS; i++) {
        unsigned int cnt = (unsigned int)__builtin_popcountll(p.core_masks[i]);
        total += cnt;
        printf(" 0x%llx(%u)", (unsigned long long)p.core_masks[i], cnt);
    }
    printf(" -> total active %u\n", total);
    /* perf-state values stay unprinted (project rule): report presence only */
    printf("  max_freq:    %s\n", p.max_frequency_khz ? "set" : "MISSING");
    printf("  vm_window:   0x%llx .. 0x%llx (kernel_min 0x%llx)\n",
           (unsigned long long)p.vm_start,
           (unsigned long long)p.vm_end,
           (unsigned long long)p.vm_kernel_min_size);
    printf("  timestamp:   %llu ns (freq %llu Hz)\n",
           (unsigned long long)gt.gpu_timestamp,
           (unsigned long long)p.command_timestamp_frequency_hz);

    close(fd);
    return 0;
}
