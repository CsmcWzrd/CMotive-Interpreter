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
int cm_ext80_cbrt(cm_ext80 value,cm_ext80 *out);
/* Exact squared sum and one nearest-even rounding, including subnormals. */
int cm_ext80_hypot(cm_ext80 lhs,cm_ext80 rhs,cm_ext80 *out);
/* Certified RNE log2. Unresolved bounded intervals fail without writing output. */
int cm_ext80_log2(cm_ext80 value,cm_ext80 *out);
/* Certified RNE natural logarithm, single final rounding. */
int cm_ext80_log(cm_ext80 value,cm_ext80 *out);
/* Certified RNE decimal logarithm, single final rounding. */
int cm_ext80_log10(cm_ext80 value,cm_ext80 *out);
/* Certified RNE log(1+x), without rounding 1+x first. */
int cm_ext80_log1p(cm_ext80 value,cm_ext80 *out);
/* Certified RNE fractional exp2, including final subnormal rounding. */
int cm_ext80_exp2(cm_ext80 value,cm_ext80 *out);
/* Certified RNE natural exponential, single final rounding. */
int cm_ext80_exp(cm_ext80 value,cm_ext80 *out);
/* Certified RNE exp(x)-1, subtract one before final rounding. */
int cm_ext80_expm1(cm_ext80 value,cm_ext80 *out);
/* Certified RNE tanh, using outward unrounded exponential ratios. */
int cm_ext80_tanh(cm_ext80 value,cm_ext80 *out);
/* Certified RNE sinh/cosh, using outward unrounded exponential and reciprocal bounds. */
int cm_ext80_sinh(cm_ext80 value,cm_ext80 *out);
int cm_ext80_cosh(cm_ext80 value,cm_ext80 *out);
/* Certified bounded RNE atanh from unrounded log2 magnitude intervals. */
int cm_ext80_atanh(cm_ext80 value,cm_ext80 *out);
/* Certified bounded RNE atan by dyadic reduction and alternating series. */
int cm_ext80_atan(cm_ext80 value,cm_ext80 *out);
/* Certified bounded RNE atan2(y,x). */
int cm_ext80_atan2(cm_ext80 y,cm_ext80 x,cm_ext80 *out);
/* Certified bounded RNE asin/acos with integer square-root enclosures. */
int cm_ext80_asin(cm_ext80 v,cm_ext80 *out);
int cm_ext80_acos(cm_ext80 v,cm_ext80 *out);
/* Certified bounded RNE sine and cosine, without using host long double. */
int cm_ext80_sin(cm_ext80 v,cm_ext80 *out);
int cm_ext80_cos(cm_ext80 v,cm_ext80 *out);
int cm_ext80_tan(cm_ext80 v,cm_ext80 *out);
int cm_ext80_pow(cm_ext80 x,cm_ext80 y,cm_ext80 *out);
int cm_ext80_erf(cm_ext80 v,cm_ext80 *out);
int cm_ext80_erfc(cm_ext80 v,cm_ext80 *out);
int cm_ext80_fmod(cm_ext80 lhs,cm_ext80 rhs,cm_ext80 *out);
int cm_ext80_remainder(cm_ext80 lhs,cm_ext80 rhs,cm_ext80 *out);
/* Software exception bits, never native FE_* or errno constants.
 * RNE, tininess after rounding, quiet-only input NaNs. A failed call
 * (including language-level divide by zero) changes neither output. */
enum cm_ext80_exception {
    CM_EXT80_INVALID=1, CM_EXT80_DIVBYZERO=2, CM_EXT80_OVERFLOW=4,
    CM_EXT80_UNDERFLOW=8, CM_EXT80_INEXACT=16
};
enum cm_ext80_error { CM_EXT80_ERROR_NONE=0, CM_EXT80_ERROR_DOMAIN, CM_EXT80_ERROR_RANGE };
typedef struct cm_ext80_status { unsigned exceptions; enum cm_ext80_error error; } cm_ext80_status;
enum cm_ext80_operation {
    CM_EXT80_ADD, CM_EXT80_SUB, CM_EXT80_MUL, CM_EXT80_DIV, CM_EXT80_SCALE,
    CM_EXT80_FMA, CM_EXT80_SQRT, CM_EXT80_FMOD, CM_EXT80_REMAINDER,
    CM_EXT80_CEILING, CM_EXT80_FLOORING, CM_EXT80_TRUNC, CM_EXT80_ROUND,
    CM_EXT80_RINT, CM_EXT80_NEARBYINT, CM_EXT80_ABS, CM_EXT80_COPYSIGN,
    CM_EXT80_NEXTAFTER, CM_EXT80_FMIN, CM_EXT80_FMAX, CM_EXT80_FDIM, CM_EXT80_LOGB,
    CM_EXT80_CBRT, CM_EXT80_EXP2_INTEGER, CM_EXT80_LOG2_POWER, CM_EXT80_HYPOT, CM_EXT80_LOG2, CM_EXT80_EXP2, CM_EXT80_LOG, CM_EXT80_LOG10, CM_EXT80_EXP, CM_EXT80_LOG1P, CM_EXT80_EXPM1, CM_EXT80_TANH, CM_EXT80_SINH, CM_EXT80_COSH, CM_EXT80_ATANH, CM_EXT80_ATAN, CM_EXT80_ATAN2, CM_EXT80_ASIN, CM_EXT80_ACOS, CM_EXT80_SIN, CM_EXT80_COS, CM_EXT80_TAN, CM_EXT80_POW, CM_EXT80_ERF, CM_EXT80_ERFC
};
int cm_ext80_execute(enum cm_ext80_operation op,cm_ext80 a,cm_ext80 b,cm_ext80 c,
                     int32_t n,cm_ext80 *out,cm_ext80_status *status);
#endif
