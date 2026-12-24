#ifndef CMOTIVE_EXTENDED80_DECIMAL_H
#define CMOTIVE_EXTENDED80_DECIMAL_H
#include "extended80.h"
#include <stddef.h>
enum cm_ext80_decimal_flags {CM_EXT80_FMT_LEFT=1,CM_EXT80_FMT_PLUS=2,CM_EXT80_FMT_SPACE=4,
    CM_EXT80_FMT_ALT=8,CM_EXT80_FMT_ZERO=16};
#define CM_EXT80_DECIMAL_MAX_FIELD 1048576u
/* C-locale, nearest-even decimal f/F/e/E/g/G formatting. Precision -1
 * selects the standard default; width and precision are bounded to 1 MiB.
 * NULL destination sizes the output; insufficient capacity returns 0 and
 * leaves the destination unchanged. Return length excludes NUL. */
size_t cm_ext80_format_decimal(cm_ext80 value,char conversion,int precision,unsigned width,
                               unsigned flags,char *destination,size_t capacity);
#endif
