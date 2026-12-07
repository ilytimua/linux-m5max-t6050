/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef AGX_COMPAT_H
#define AGX_COMPAT_H

#ifdef __KERNEL__
#include <linux/types.h>
#include <linux/string.h>
#include <linux/errno.h>
#include <linux/kernel.h>
#include <linux/slab.h>
#include <asm/byteorder.h>

static inline void *agx_zalloc(size_t sz)
{
    return kzalloc(sz, GFP_KERNEL);
}

static inline void agx_free(void *p)
{
    kfree(p);
}
#else
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>

static inline void *agx_zalloc(size_t sz)
{
    return calloc(1, sz);
}

static inline void agx_free(void *p)
{
    free(p);
}

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int8_t s8;
typedef int16_t s16;
typedef int32_t s32;
typedef int64_t s64;

static inline u16 get_unaligned_le16(const void *p)
{
    u16 v;
    memcpy(&v, p, sizeof(v));
    return v;
}

static inline u32 get_unaligned_le32(const void *p)
{
    u32 v;
    memcpy(&v, p, sizeof(v));
    return v;
}

static inline u64 get_unaligned_le64(const void *p)
{
    u64 v;
    memcpy(&v, p, sizeof(v));
    return v;
}

static inline void put_unaligned_le16(u16 v, void *p)
{
    memcpy(p, &v, sizeof(v));
}

static inline void put_unaligned_le32(u32 v, void *p)
{
    memcpy(p, &v, sizeof(v));
}

static inline void put_unaligned_le64(u64 v, void *p)
{
    memcpy(p, &v, sizeof(v));
}
#endif

#ifdef __KERNEL__
#include <linux/unaligned.h>
#endif

#ifndef ARRAY_SIZE
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#endif

#endif /* AGX_COMPAT_H */
