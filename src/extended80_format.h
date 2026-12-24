/* Portable canonical binary80 roundtrip scientific formatting. Boost 1.0. */
#ifndef CMOTIVE_EXTENDED80_FORMAT_H
#define CMOTIVE_EXTENDED80_FORMAT_H
#include "extended80.h"
#include <stddef.h>
/* Produce locale-independent scientific notation with exactly 21 significant
 * decimal digits (20 after the decimal point), nearest-even. Inf and NaN
 * use lower-case strings; signed zero is retained. No heap allocation.
 * Returns byte count excluding NUL, or 0 without changing destination. */
size_t cm_ext80_format_scientific(cm_ext80 value,char *destination,size_t capacity);
/* Default Ldouble print style: 21 significant digits, strip insignificant
 * trailing zeros, scientific when exponent < -4 or >= 21 (C %.21Lg). */
size_t cm_ext80_format_general(cm_ext80 value,char *destination,size_t capacity);
#endif
