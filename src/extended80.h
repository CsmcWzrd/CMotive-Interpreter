/* Portable canonical binary80 value codec. Boost Software License 1.0.
 * Candidate component: no native long double, compiler-specific 128-bit
 * integer, architecture assumptions, or dynamic allocation. */
#ifndef CMOTIVE_EXTENDED80_H
#define CMOTIVE_EXTENDED80_H
#include <stdint.h>
typedef struct cm_ext80 {
    uint64_t significand;
    uint16_t sign_exponent;
} cm_ext80;
enum cm_ext80_class {
    CM_EXT80_NAN=0, CM_EXT80_INFINITY=1, CM_EXT80_ZERO=2,
    CM_EXT80_SUBNORMAL=3, CM_EXT80_NORMAL=4
};
/* 16-byte VM wire encoding: 64-bit explicit significand, 15-bit biased
 * exponent + sign, six zero padding bytes. Quiet NaNs only. All fallible
 * calls return 0 without changing *out on invalid data/range/null. */
int cm_ext80_valid(cm_ext80 value);
int cm_ext80_decode(const unsigned char wire[16], cm_ext80 *out);
int cm_ext80_encode(cm_ext80 value, unsigned char wire[16]);
int cm_ext80_classify(cm_ext80 value, enum cm_ext80_class *out);
cm_ext80 cm_ext80_from_i64(int64_t value);
cm_ext80 cm_ext80_from_u64(uint64_t value);
cm_ext80 cm_ext80_from_binary64(uint64_t bits);
cm_ext80 cm_ext80_from_binary32(uint32_t bits);
int cm_ext80_to_i64(cm_ext80 value, int64_t *out);
int cm_ext80_to_u64(cm_ext80 value, uint64_t *out);
/* Nearest-even rounding for finite in-range inputs; any finite magnitude
 * above the destination's maximum finite value maps to signed infinity,
 * consistent with current CMotive Ldouble narrowing. NaNs are quieted. */
int cm_ext80_to_binary64(cm_ext80 value, uint64_t *out);
int cm_ext80_to_binary32(cm_ext80 value, uint32_t *out);
/* -1,0,+1, or 2 (unordered/NaN). Positive and negative zero compare equal. */
int cm_ext80_compare(cm_ext80 lhs, cm_ext80 rhs, int *out);
int cm_ext80_negate(cm_ext80 value, cm_ext80 *out);
/* Correctly rounded nearest-even finite add, subtract, multiply and divide, including
 * subnormals, overflow to infinity, signed zero and quiet NaN propagation.
 * No dependence on native floating arithmetic or floating-point environment. */
int cm_ext80_add(cm_ext80 lhs, cm_ext80 rhs, cm_ext80 *out);
int cm_ext80_sub(cm_ext80 lhs, cm_ext80 rhs, cm_ext80 *out);
int cm_ext80_mul(cm_ext80 lhs, cm_ext80 rhs, cm_ext80 *out);
/* Division by either signed zero fails, matching current CMotive semantics. */
int cm_ext80_div(cm_ext80 lhs, cm_ext80 rhs, cm_ext80 *out);
/* Exact power-of-two scaling with final nearest-even rounding. */
int cm_ext80_scalbn(cm_ext80 value,int32_t exponent,cm_ext80 *out);
/* Fused multiply-add, one nearest-even rounding; no native FP arithmetic. */
int cm_ext80_fma(cm_ext80 lhs,cm_ext80 rhs,cm_ext80 addend,cm_ext80 *out);
/* Integral rounding and exact adjacent representable values. NaNs are quiet. */
enum cm_ext80_round_mode { CM_EXT80_TRUNCATE=0,CM_EXT80_FLOOR=1,
    CM_EXT80_CEIL=2,CM_EXT80_HALF_AWAY=3,CM_EXT80_NEAREST_EVEN=4 };
int cm_ext80_round_integral(cm_ext80 value,enum cm_ext80_round_mode mode,cm_ext80 *out);
int cm_ext80_abs(cm_ext80 value,cm_ext80 *out);
int cm_ext80_copysign(cm_ext80 value,cm_ext80 sign,cm_ext80 *out);
int cm_ext80_nextafter(cm_ext80 from,cm_ext80 toward,cm_ext80 *out);
int cm_ext80_fmin(cm_ext80 lhs,cm_ext80 rhs,cm_ext80 *out);
int cm_ext80_fmax(cm_ext80 lhs,cm_ext80 rhs,cm_ext80 *out);
int cm_ext80_fdim(cm_ext80 lhs,cm_ext80 rhs,cm_ext80 *out);
int cm_ext80_logb(cm_ext80 value,cm_ext80 *out);
/* Exact elementary services, nearest-even square root and IEEE remainder. */
int cm_ext80_sqrt(cm_ext80 value,cm_ext80 *out);
int cm_ext80_fmod(cm_ext80 lhs,cm_ext80 rhs,cm_ext80 *out);
int cm_ext80_remainder(cm_ext80 lhs,cm_ext80 rhs,cm_ext80 *out);
#endif
