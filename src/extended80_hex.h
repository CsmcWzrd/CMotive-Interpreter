#ifndef CMOTIVE_EXTENDED80_HEX_H
#define CMOTIVE_EXTENDED80_HEX_H
#include "extended80_decimal.h"
/* C-locale x87-style %La/%LA representation: leading hexadecimal nibble,
 * binary exponent, lossless default precision; explicit nearest-even rounding.
 * Same flags and sizing behavior as decimal renderer, no native FP. */
size_t cm_ext80_format_hex(cm_ext80 value,char conversion,int precision,unsigned width,
                           unsigned flags,char *destination,size_t capacity);
#endif
