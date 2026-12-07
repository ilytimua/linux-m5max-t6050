/* SPDX-License-Identifier: MIT */
/*
 * agx_g17x extension to the asahi DRM UAPI.
 *
 * A DRM_ASAHI_CMD_COMPUTE command may carry this structure right after struct drm_asahi_cmd_compute
 * (drm_asahi_cmd_header.size = sizeof both). The driver zeroes the work's three-page resource area
 * (register 0x1A510, G17X_COMPUTE_SPEC §13) and then copies resource_size bytes from the bound
 * user-range GPU VA resource_src into its start. Shaders that address their argument table relative to
 * the resource area need this; shaders with an absolute table address do not.
 */
#ifndef AGX_G17X_DRM_H
#define AGX_G17X_DRM_H

#include <linux/types.h>

#define AGX_G17X_RESOURCE_AREA_SIZE 0xC000U

struct drm_agx_g17x_compute_ext {
    __u64 resource_src;
    __u32 resource_size;    /* <= AGX_G17X_RESOURCE_AREA_SIZE */
    __u32 flags;            /* MBZ */
};

#endif /* AGX_G17X_DRM_H */
