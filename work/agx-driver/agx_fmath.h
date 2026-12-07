/* SPDX-License-Identifier: GPL-2.0-only */
/* Integer-only IEEE-754 single/double software math for kernel (-mgeneral-regs-only). */
#ifndef AGX_FMATH_H
#define AGX_FMATH_H

#include "agx_compat.h"

#define SF32_ZERO       0x00000000U
#define SF32_ONE        0x3F800000U
#define SF32_100        0x42C80000U
#define SF32_1000       0x447A0000U
#define SF32_10         0x41200000U
#define SF32_1P02       0x3F828F5CU
#define SF32_1P28       0x3FA3D70AU
#define SF32_20P15      0x41A13333U
#define SF32_21P7       0x41AD999AU
#define SF32_48500      0x473D7400U

#define SF64_ZERO       0x0000000000000000ULL
#define SF64_ONE        0x3FF0000000000000ULL
#define SF64_0P05       0x3FA999999999999AULL
#define SF64_0P75       0x3FE8000000000000ULL
#define SF64_1P06       0x3FF0F5C28F5C28F6ULL
#define SF64_NEG_1P06   0xBFF0F5C28F5C28F6ULL
#define SF64_2P0        0x4000000000000000ULL
#define SF64_20P0       0x4034000000000000ULL
#define SF64_273P15     0x4071126666666666ULL
#define SF64_NEG_358P15 0xC076626666666666ULL
#define SF64_NEG_20P0   0xC034000000000000ULL
#define SF64_110P0      0x405B800000000000ULL
#define SF64_38600      0x40E2D90000000000ULL

u32 sf32_from_u32(u32 v);
u32 sf32_from_s32(s32 v);
u32 sf32_to_u32_trunc(u32 a);
u32 sf32_neg(u32 a);
u32 sf32_add(u32 a, u32 b);
u32 sf32_sub(u32 a, u32 b);
u32 sf32_mul(u32 a, u32 b);
u32 sf32_div(u32 a, u32 b);
int sf32_cmp(u32 a, u32 b); /* -1, 0, +1 (0 if unordered for eq? caller checks isnan) */
bool sf32_gt(u32 a, u32 b);

u64 sf32_to_f64(u32 a);
u32 sf64_to_f32(u64 a);

u64 sf64_from_u32(u32 v);
u64 sf64_from_s32(s32 v);
u32 sf64_to_u32_trunc(u64 a);
u64 sf64_neg(u64 a);
u64 sf64_add(u64 a, u64 b);
u64 sf64_sub(u64 a, u64 b);
u64 sf64_mul(u64 a, u64 b);
u64 sf64_div(u64 a, u64 b);
bool sf64_lt(u64 a, u64 b);
bool sf64_gt(u64 a, u64 b);
u64 sf64_min(u64 a, u64 b);
u64 sf64_max(u64 a, u64 b);

u64 sf64_ln(u64 x);
u64 sf64_exp(u64 x);
u64 sf64_pow(u64 base, u64 exp);
u32 sf32_pow(u32 base, u32 exp);

#endif /* AGX_FMATH_H */
