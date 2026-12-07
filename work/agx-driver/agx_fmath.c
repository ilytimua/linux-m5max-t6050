// SPDX-License-Identifier: GPL-2.0-only
/* Integer-only IEEE-754 single/double software arithmetic for -mgeneral-regs-only kernel code. */
#include "agx_fmath.h"

typedef unsigned __int128 agx_u128;

#define F32_SIGN(x)   ((u32)(x) >> 31)
#define F32_EXP(x)    (((u32)(x) >> 23) & 0xFFU)
#define F32_FRAC(x)   ((u32)(x) & 0x7FFFFFU)
#define F32_NAN       0x7FC00000U
#define F32_INF(s)    (((u32)(s) << 31) | 0x7F800000U)

#define F64_SIGN(x)   ((u32)((u64)(x) >> 63))
#define F64_EXP(x)    ((s32)(((u64)(x) >> 52) & 0x7FFU))
#define F64_FRAC(x)   ((u64)(x) & 0x000FFFFFFFFFFFFFULL)
#define F64_NAN       0x7FF8000000000000ULL
#define F64_INF(s)    (((u64)(s) << 63) | 0x7FF0000000000000ULL)

static inline bool f32_isnan(u32 x)
{
    return (x & 0x7FFFFFFFU) > 0x7F800000U;
}

static inline bool f64_isnan(u64 x)
{
    return (x & 0x7FFFFFFFFFFFFFFFULL) > 0x7FF0000000000000ULL;
}

static u32 f32_pack_rne(u32 sign, s32 exp, u64 sig27)
{
    /* sig27 has implied 1 at bit 26, and 3 rounding bits [2:0] (G, R, S). */
    u64 rnd;
    u32 frac;

    if (sig27 == 0)
        return sign << 31;

    while (sig27 >= (1ULL << 27)) {
        sig27 = (sig27 >> 1) | (sig27 & 1ULL);
        exp++;
    }
    while (sig27 < (1ULL << 26) && exp > 0) {
        sig27 <<= 1;
        exp--;
    }
    if (exp <= 0) {
        s32 shift = 1 - exp;
        if (shift >= 28)
            return sign << 31;
        u64 sticky = (sig27 & ((1ULL << shift) - 1ULL)) != 0;
        sig27 = (sig27 >> shift) | sticky;
        exp = 0;
    }

    rnd = sig27 & 7ULL;
    frac = (u32)(sig27 >> 3);
    if (rnd > 4ULL || (rnd == 4ULL && (frac & 1U))) {
        frac++;
        if (frac >= (1U << 24)) {
            frac >>= 1;
            exp++;
        } else if (exp == 0 && frac == (1U << 23)) {
            exp = 1;
        }
    }
    if (exp >= 0xFF)
        return F32_INF(sign);
    return (sign << 31) | ((u32)exp << 23) | (frac & 0x7FFFFFU);
}

static u64 f64_pack_rne(u32 sign, s32 exp, u64 sig56)
{
    /* sig56 has implied 1 at bit 55, and 3 rounding bits [2:0] (G, R, S). */
    u64 rnd, frac;

    if (sig56 == 0)
        return (u64)sign << 63;

    while (sig56 >= (1ULL << 56)) {
        sig56 = (sig56 >> 1) | (sig56 & 1ULL);
        exp++;
    }
    while (sig56 < (1ULL << 55) && exp > 0) {
        sig56 <<= 1;
        exp--;
    }
    if (exp <= 0) {
        s32 shift = 1 - exp;
        if (shift >= 57)
            return (u64)sign << 63;
        u64 sticky = (sig56 & ((1ULL << shift) - 1ULL)) != 0;
        sig56 = (sig56 >> shift) | sticky;
        exp = 0;
    }

    rnd = sig56 & 7ULL;
    frac = sig56 >> 3;
    if (rnd > 4ULL || (rnd == 4ULL && (frac & 1ULL))) {
        frac++;
        if (frac >= (1ULL << 53)) {
            frac >>= 1;
            exp++;
        } else if (exp == 0 && frac == (1ULL << 52)) {
            exp = 1;
        }
    }
    if (exp >= 0x7FF)
        return F64_INF(sign);
    return ((u64)sign << 63) | ((u64)exp << 52) | (frac & 0x000FFFFFFFFFFFFFULL);
}

u32 sf32_neg(u32 a)
{
    return a ^ 0x80000000U;
}

u64 sf64_neg(u64 a)
{
    return a ^ 0x8000000000000000ULL;
}

u32 sf32_from_u32(u32 v)
{
    int lz;
    s32 exp;
    u64 sig;

    if (v == 0)
        return SF32_ZERO;
    lz = __builtin_clz(v);
    exp = 127 + (31 - lz);
    sig = (u64)v << lz; /* bit 31 = MSB */
    /* Place bit 31 at bit 26 (right shift 5 with sticky) */
    return f32_pack_rne(0, exp, (sig >> 5) | ((sig & 0x1FULL) != 0));
}

u32 sf32_from_s32(s32 v)
{
    u32 sign = (v < 0) ? 1U : 0U;
    u32 mag = sign ? (u32)(-(s64)v) : (u32)v;
    u32 r = sf32_from_u32(mag);
    return sign ? (r | 0x80000000U) : r;
}

u32 sf32_to_u32_trunc(u32 a)
{
    s32 exp;
    u32 mant;
    s32 shift;

    if (f32_isnan(a) || F32_SIGN(a) || (a & 0x7FFFFFFFU) == 0)
        return 0;
    exp = (s32)F32_EXP(a) - 127;
    if (exp < 0)
        return 0;
    if (exp >= 32)
        return 0xFFFFFFFFU;
    mant = F32_FRAC(a) | (1U << 23);
    shift = exp - 23;
    return (shift >= 0) ? (mant << shift) : (mant >> (-shift));
}

u32 sf32_add(u32 a, u32 b)
{
    u32 sa = F32_SIGN(a), sb = F32_SIGN(b);
    s32 ea = (s32)F32_EXP(a), eb = (s32)F32_EXP(b);
    u64 ma = F32_FRAC(a), mb = F32_FRAC(b);
    s32 diff;
    u32 sign;
    u64 sig;
    s32 exp;

    if (f32_isnan(a) || f32_isnan(b))
        return F32_NAN;
    if (ea == 0xFF) {
        if (eb == 0xFF && sa != sb)
            return F32_NAN;
        return a;
    }
    if (eb == 0xFF)
        return b;
    if ((a & 0x7FFFFFFFU) == 0)
        return ((b & 0x7FFFFFFFU) == 0 && sa != sb) ? 0U : b;
    if ((b & 0x7FFFFFFFU) == 0)
        return a;

    if (ea == 0)
        ea = 1;
    else
        ma |= (1ULL << 23);
    if (eb == 0)
        eb = 1;
    else
        mb |= (1ULL << 23);

    ma <<= 3;
    mb <<= 3;

    if (ea < eb || (ea == eb && ma < mb)) {
        s32 te = ea; ea = eb; eb = te;
        u64 tm = ma; ma = mb; mb = tm;
        u32 ts = sa; sa = sb; sb = ts;
    }

    sign = sa;
    exp = ea;
    diff = ea - eb;
    if (diff > 0) {
        if (diff >= 28) {
            mb = (mb != 0) ? 1ULL : 0ULL;
        } else {
            u64 sticky = (mb & ((1ULL << diff) - 1ULL)) != 0;
            mb = (mb >> diff) | sticky;
        }
    }

    if (sa == sb) {
        sig = ma + mb;
    } else {
        sig = ma - mb;
        if (sig == 0)
            return 0U;
    }
    if (sig >= (1ULL << 27))
        return f32_pack_rne(sign, exp, sig);
    while (sig < (1ULL << 26) && exp > 0) {
        sig <<= 1;
        exp--;
    }
    return f32_pack_rne(sign, exp, sig);
}

u32 sf32_sub(u32 a, u32 b)
{
    return sf32_add(a, sf32_neg(b));
}

u32 sf32_mul(u32 a, u32 b)
{
    u32 sign = F32_SIGN(a) ^ F32_SIGN(b);
    s32 ea = (s32)F32_EXP(a), eb = (s32)F32_EXP(b);
    u64 ma = F32_FRAC(a), mb = F32_FRAC(b);
    u64 prod, sig;
    s32 exp;

    if (f32_isnan(a) || f32_isnan(b))
        return F32_NAN;
    if (ea == 0xFF || eb == 0xFF) {
        if ((a & 0x7FFFFFFFU) == 0 || (b & 0x7FFFFFFFU) == 0)
            return F32_NAN;
        return F32_INF(sign);
    }
    if ((a & 0x7FFFFFFFU) == 0 || (b & 0x7FFFFFFFU) == 0)
        return sign << 31;

    if (ea == 0) {
        ea = 1;
        while ((ma & (1ULL << 23)) == 0) {
            ma <<= 1;
            ea--;
        }
    } else {
        ma |= (1ULL << 23);
    }
    if (eb == 0) {
        eb = 1;
        while ((mb & (1ULL << 23)) == 0) {
            mb <<= 1;
            eb--;
        }
    } else {
        mb |= (1ULL << 23);
    }

    exp = ea + eb - 127;
    prod = ma * mb; /* bit 46 or 47 is MSB */
    if (prod >= (1ULL << 47)) {
        exp++;
        sig = (prod >> 21) | ((prod & ((1ULL << 21) - 1ULL)) != 0);
    } else {
        sig = (prod >> 20) | ((prod & ((1ULL << 20) - 1ULL)) != 0);
    }
    return f32_pack_rne(sign, exp, sig);
}

u32 sf32_div(u32 a, u32 b)
{
    u32 sign = F32_SIGN(a) ^ F32_SIGN(b);
    s32 ea = (s32)F32_EXP(a), eb = (s32)F32_EXP(b);
    u64 ma = F32_FRAC(a), mb = F32_FRAC(b);
    u64 q, rem, sig;
    s32 exp;

    if (f32_isnan(a) || f32_isnan(b))
        return F32_NAN;
    if (ea == 0xFF) {
        if (eb == 0xFF)
            return F32_NAN;
        return F32_INF(sign);
    }
    if (eb == 0xFF)
        return sign << 31;
    if ((b & 0x7FFFFFFFU) == 0)
        return ((a & 0x7FFFFFFFU) == 0) ? F32_NAN : F32_INF(sign);
    if ((a & 0x7FFFFFFFU) == 0)
        return sign << 31;

    if (ea == 0) {
        ea = 1;
        while ((ma & (1ULL << 23)) == 0) {
            ma <<= 1;
            ea--;
        }
    } else {
        ma |= (1ULL << 23);
    }
    if (eb == 0) {
        eb = 1;
        while ((mb & (1ULL << 23)) == 0) {
            mb <<= 1;
            eb--;
        }
    } else {
        mb |= (1ULL << 23);
    }

    exp = ea - eb + 127;
    if (ma < mb) {
        ma <<= 1;
        exp--;
    }
    q = (ma << 26) / mb;
    rem = (ma << 26) % mb;
    sig = q | (rem != 0);
    return f32_pack_rne(sign, exp, sig);
}

int sf32_cmp(u32 a, u32 b)
{
    u32 mag_a = a & 0x7FFFFFFFU, mag_b = b & 0x7FFFFFFFU;
    u32 sa = F32_SIGN(a), sb = F32_SIGN(b);

    if (mag_a == 0 && mag_b == 0)
        return 0;
    if (sa != sb)
        return sa ? -1 : 1;
    if (mag_a == mag_b)
        return 0;
    if (sa)
        return (mag_a > mag_b) ? -1 : 1;
    return (mag_a < mag_b) ? -1 : 1;
}

bool sf32_gt(u32 a, u32 b)
{
    if (f32_isnan(a) || f32_isnan(b))
        return false;
    return sf32_cmp(a, b) > 0;
}

u64 sf32_to_f64(u32 a)
{
    u32 sign = F32_SIGN(a);
    s32 exp = (s32)F32_EXP(a);
    u64 frac = F32_FRAC(a);

    if (f32_isnan(a))
        return F64_NAN;
    if (exp == 0xFF)
        return F64_INF(sign);
    if ((a & 0x7FFFFFFFU) == 0)
        return (u64)sign << 63;
    if (exp == 0) {
        exp = 1;
        while ((frac & (1ULL << 23)) == 0) {
            frac <<= 1;
            exp--;
        }
        frac &= 0x7FFFFFULL;
    }
    return ((u64)sign << 63) | ((u64)(exp - 127 + 1023) << 52) | (frac << 29);
}

u32 sf64_to_f32(u64 a)
{
    u32 sign = F64_SIGN(a);
    s32 exp = F64_EXP(a);
    u64 frac = F64_FRAC(a);
    u64 sig27;

    if (f64_isnan(a))
        return F32_NAN;
    if (exp == 0x7FF)
        return F32_INF(sign);
    if ((a & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return sign << 31;
    if (exp == 0)
        return sign << 31; /* tiny subnormal underflows cleanly to 0 in f32 */
    sig27 = (1ULL << 26) | (frac >> 26) | ((frac & ((1ULL << 26) - 1ULL)) != 0);
    return f32_pack_rne(sign, exp - 1023 + 127, sig27);
}

u64 sf64_from_u32(u32 v)
{
    int lz;
    s32 exp;
    u64 frac;

    if (v == 0)
        return SF64_ZERO;
    lz = __builtin_clz(v);
    exp = 1023 + (31 - lz);
    frac = ((u64)v << (lz + 1)) & 0xFFFFFFFFULL; /* bits [31:0] are the top frac bits */
    return ((u64)exp << 52) | (frac << 20);
}

u64 sf64_from_s32(s32 v)
{
    u32 sign = (v < 0) ? 1U : 0U;
    u32 mag = sign ? (u32)(-(s64)v) : (u32)v;
    u64 r = sf64_from_u32(mag);
    return sign ? (r | (1ULL << 63)) : r;
}

u32 sf64_to_u32_trunc(u64 a)
{
    s32 exp;
    u64 mant;
    s32 shift;

    if (f64_isnan(a) || F64_SIGN(a) || (a & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return 0;
    exp = F64_EXP(a) - 1023;
    if (exp < 0)
        return 0;
    if (exp >= 32)
        return 0xFFFFFFFFU;
    mant = F64_FRAC(a) | (1ULL << 52);
    shift = 52 - exp;
    return (u32)(mant >> shift);
}

u64 sf64_add(u64 a, u64 b)
{
    u32 sa = F64_SIGN(a), sb = F64_SIGN(b);
    s32 ea = F64_EXP(a), eb = F64_EXP(b);
    u64 ma = F64_FRAC(a), mb = F64_FRAC(b);
    s32 diff, exp;
    u32 sign;
    u64 sig;

    if (f64_isnan(a) || f64_isnan(b))
        return F64_NAN;
    if (ea == 0x7FF) {
        if (eb == 0x7FF && sa != sb)
            return F64_NAN;
        return a;
    }
    if (eb == 0x7FF)
        return b;
    if ((a & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return ((b & 0x7FFFFFFFFFFFFFFFULL) == 0 && sa != sb) ? 0ULL : b;
    if ((b & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return a;

    if (ea == 0)
        ea = 1;
    else
        ma |= (1ULL << 52);
    if (eb == 0)
        eb = 1;
    else
        mb |= (1ULL << 52);

    ma <<= 3;
    mb <<= 3;

    if (ea < eb || (ea == eb && ma < mb)) {
        s32 te = ea; ea = eb; eb = te;
        u64 tm = ma; ma = mb; mb = tm;
        u32 ts = sa; sa = sb; sb = ts;
    }

    sign = sa;
    exp = ea;
    diff = ea - eb;
    if (diff > 0) {
        if (diff >= 57) {
            mb = (mb != 0) ? 1ULL : 0ULL;
        } else {
            u64 sticky = (mb & ((1ULL << diff) - 1ULL)) != 0;
            mb = (mb >> diff) | sticky;
        }
    }

    if (sa == sb) {
        sig = ma + mb;
    } else {
        sig = ma - mb;
        if (sig == 0)
            return 0ULL;
    }
    if (sig >= (1ULL << 56))
        return f64_pack_rne(sign, exp, sig);
    while (sig < (1ULL << 55) && exp > 0) {
        sig <<= 1;
        exp--;
    }
    return f64_pack_rne(sign, exp, sig);
}

u64 sf64_sub(u64 a, u64 b)
{
    return sf64_add(a, sf64_neg(b));
}

u64 sf64_mul(u64 a, u64 b)
{
    u32 sign = F64_SIGN(a) ^ F64_SIGN(b);
    s32 ea = F64_EXP(a), eb = F64_EXP(b);
    u64 ma = F64_FRAC(a), mb = F64_FRAC(b);
    agx_u128 prod;
    u64 sig;
    s32 exp;

    if (f64_isnan(a) || f64_isnan(b))
        return F64_NAN;
    if (ea == 0x7FF || eb == 0x7FF) {
        if ((a & 0x7FFFFFFFFFFFFFFFULL) == 0 || (b & 0x7FFFFFFFFFFFFFFFULL) == 0)
            return F64_NAN;
        return F64_INF(sign);
    }
    if ((a & 0x7FFFFFFFFFFFFFFFULL) == 0 || (b & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return (u64)sign << 63;

    if (ea == 0) {
        ea = 1;
        while ((ma & (1ULL << 52)) == 0) {
            ma <<= 1;
            ea--;
        }
    } else {
        ma |= (1ULL << 52);
    }
    if (eb == 0) {
        eb = 1;
        while ((mb & (1ULL << 52)) == 0) {
            mb <<= 1;
            eb--;
        }
    } else {
        mb |= (1ULL << 52);
    }

    exp = ea + eb - 1023;
    prod = (agx_u128)ma * (agx_u128)mb; /* bit 104 or 105 is MSB */
    if (prod >= ((agx_u128)1 << 105)) {
        exp++;
        sig = (u64)(prod >> 50) | ((prod & (((agx_u128)1 << 50) - 1)) != 0);
    } else {
        sig = (u64)(prod >> 49) | ((prod & (((agx_u128)1 << 49) - 1)) != 0);
    }
    return f64_pack_rne(sign, exp, sig);
}

u64 sf64_div(u64 a, u64 b)
{
    u32 sign = F64_SIGN(a) ^ F64_SIGN(b);
    s32 ea = F64_EXP(a), eb = F64_EXP(b);
    u64 ma = F64_FRAC(a), mb = F64_FRAC(b);
    u64 r, q = 0;
    s32 exp, i;

    if (f64_isnan(a) || f64_isnan(b))
        return F64_NAN;
    if (ea == 0x7FF) {
        if (eb == 0x7FF)
            return F64_NAN;
        return F64_INF(sign);
    }
    if (eb == 0x7FF)
        return (u64)sign << 63;
    if ((b & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return ((a & 0x7FFFFFFFFFFFFFFFULL) == 0) ? F64_NAN : F64_INF(sign);
    if ((a & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return (u64)sign << 63;

    if (ea == 0) {
        ea = 1;
        while ((ma & (1ULL << 52)) == 0) {
            ma <<= 1;
            ea--;
        }
    } else {
        ma |= (1ULL << 52);
    }
    if (eb == 0) {
        eb = 1;
        while ((mb & (1ULL << 52)) == 0) {
            mb <<= 1;
            eb--;
        }
    } else {
        mb |= (1ULL << 52);
    }

    exp = ea - eb + 1023;
    if (ma < mb) {
        ma <<= 1;
        exp--;
    }
    r = ma;
    for (i = 55; i >= 0; i--) {
        q <<= 1;
        if (r >= mb) {
            r -= mb;
            q |= 1ULL;
        }
        if (i > 0)
            r <<= 1;
    }
    return f64_pack_rne(sign, exp, q | (r != 0));
}

static int sf64_cmp(u64 a, u64 b)
{
    u64 mag_a = a & 0x7FFFFFFFFFFFFFFFULL, mag_b = b & 0x7FFFFFFFFFFFFFFFULL;
    u32 sa = F64_SIGN(a), sb = F64_SIGN(b);

    if (mag_a == 0 && mag_b == 0)
        return 0;
    if (sa != sb)
        return sa ? -1 : 1;
    if (mag_a == mag_b)
        return 0;
    if (sa)
        return (mag_a > mag_b) ? -1 : 1;
    return (mag_a < mag_b) ? -1 : 1;
}

bool sf64_lt(u64 a, u64 b)
{
    if (f64_isnan(a) || f64_isnan(b))
        return false;
    return sf64_cmp(a, b) < 0;
}

bool sf64_gt(u64 a, u64 b)
{
    if (f64_isnan(a) || f64_isnan(b))
        return false;
    return sf64_cmp(a, b) > 0;
}

u64 sf64_min(u64 a, u64 b)
{
    if (f64_isnan(a))
        return b;
    if (f64_isnan(b))
        return a;
    return sf64_lt(a, b) ? a : b;
}

u64 sf64_max(u64 a, u64 b)
{
    if (f64_isnan(a))
        return b;
    if (f64_isnan(b))
        return a;
    return sf64_gt(a, b) ? a : b;
}

u64 sf64_ln(u64 x)
{
    /* ln(2) Cody-Waite hi + lo, and sqrt(2) threshold */
    static const u64 LN2_HI  = 0x3FE62E42FEFA39EFULL;
    static const u64 LN2_LO  = 0x3C7ABC9E3B39803FULL;
    static const u64 SQRT2   = 0x3FF6A09E667F3BCDULL;
    s32 k, i;
    u64 m, u, u2, acc, s, kf;

    if (f64_isnan(x) || F64_SIGN(x) || (x & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return (x & 0x7FFFFFFFFFFFFFFFULL) == 0 ? F64_INF(1) : F64_NAN;
    if (x == SF64_ONE)
        return SF64_ZERO;

    k = F64_EXP(x) - 1023;
    m = (x & 0x000FFFFFFFFFFFFFULL) | 0x3FF0000000000000ULL;
    if (F64_EXP(x) == 0) {
        u64 frac = F64_FRAC(x);
        k = -1022;
        while ((frac & (1ULL << 52)) == 0) {
            frac <<= 1;
            k--;
        }
        m = (frac & 0x000FFFFFFFFFFFFFULL) | 0x3FF0000000000000ULL;
    }

    if (sf64_gt(m, SQRT2)) {
        m -= (1ULL << 52); /* m /= 2 */
        k++;
    }

    u = sf64_div(sf64_sub(m, SF64_ONE), sf64_add(m, SF64_ONE));
    u2 = sf64_mul(u, u);

    /* Series 2 * u * sum_{i=0..11} u2^i / (2i + 1), evaluated inside-out */
    acc = SF64_ZERO;
    for (i = 23; i >= 1; i -= 2)
        acc = sf64_add(sf64_div(SF64_ONE, sf64_from_u32((u32)i)), sf64_mul(u2, acc));
    s = sf64_mul(sf64_mul(SF64_2P0, u), acc);

    if (k == 0)
        return s;
    kf = sf64_from_s32(k);
    return sf64_add(sf64_mul(kf, LN2_HI), sf64_add(s, sf64_mul(kf, LN2_LO)));
}

static s32 sf64_round_to_s32(u64 x)
{
    /* Nearest integer (half away from zero) for |x| < 2000 */
    static const u64 HALF = 0x3FE0000000000000ULL;
    u32 s = F64_SIGN(x);
    u64 mag = sf64_add(x & 0x7FFFFFFFFFFFFFFFULL, HALF);
    u32 n = sf64_to_u32_trunc(mag);
    return s ? -(s32)n : (s32)n;
}

u64 sf64_exp(u64 x)
{
    static const u64 INV_LN2  = 0x3FF71547652B82FEULL; /* 1 / ln(2) */
    static const u64 LN2_HI   = 0x3FE62E42FEFA39EFULL;
    static const u64 LN2_LO   = 0x3C7ABC9E3B39803FULL;
    static const u64 OVERFLOW = 0x40862E42FEFA39EFULL; /* ~709.78 */
    static const u64 UNDER    = 0xC0874910D52D3051ULL; /* ~-745.13 */
    s32 k, n;
    u64 kf, r, acc;

    if (f64_isnan(x))
        return F64_NAN;
    if ((x & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return SF64_ONE;
    if (sf64_gt(x, OVERFLOW))
        return F64_INF(0);
    if (sf64_lt(x, UNDER))
        return SF64_ZERO;

    k = sf64_round_to_s32(sf64_mul(x, INV_LN2));
    kf = sf64_from_s32(k);
    r = sf64_sub(sf64_sub(x, sf64_mul(kf, LN2_HI)), sf64_mul(kf, LN2_LO));

    acc = SF64_ONE;
    for (n = 14; n >= 1; n--)
        acc = sf64_add(SF64_ONE, sf64_div(sf64_mul(r, acc), sf64_from_u32((u32)n)));

    if (k != 0) {
        s32 exp = F64_EXP(acc) + k;
        if (exp >= 0x7FF)
            return F64_INF(0);
        if (exp <= 0) {
            s32 shift = 1 - exp;
            if (shift >= 56)
                return SF64_ZERO;
            u64 sig = ((1ULL << 52) | F64_FRAC(acc)) << 3;
            u64 sticky = (sig & ((1ULL << shift) - 1ULL)) != 0;
            return f64_pack_rne(0, 0, (sig >> shift) | sticky);
        }
        acc = ((u64)exp << 52) | F64_FRAC(acc);
    }
    return acc;
}

u64 sf64_pow(u64 base, u64 exp)
{
    if ((exp & 0x7FFFFFFFFFFFFFFFULL) == 0 || base == SF64_ONE)
        return SF64_ONE;
    if ((base & 0x7FFFFFFFFFFFFFFFULL) == 0)
        return F64_SIGN(exp) ? F64_INF(0) : SF64_ZERO;
    return sf64_exp(sf64_mul(exp, sf64_ln(base)));
}

u32 sf32_pow(u32 base, u32 exp)
{
    return sf64_to_f32(sf64_pow(sf32_to_f64(base), sf32_to_f64(exp)));
}
