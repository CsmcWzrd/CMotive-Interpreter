/* Exact bounded portable CMotive binary80 literal conversion. Boost 1.0. */
#ifndef CMOTIVE_EXTENDED80_PARSE_H
#define CMOTIVE_EXTENDED80_PARSE_H
#include "extended80.h"
enum cm_ext80_parse_result { CM_EXT80_PARSE_OK=0, CM_EXT80_PARSE_SYNTAX=1,
    CM_EXT80_PARSE_RANGE=2, CM_EXT80_PARSE_LIMIT=3 };
/* Locale-independent decimal/hex input, optional sign, inf/infinity/nan.
 * No leading/trailing whitespace or suffix. Max 1024 significand digits,
 * 2048 total bytes; overflow and nonzero underflow to zero fail explicitly.
 * On error, *out is unchanged. Exact nearest-even binary80 rounding. */
enum cm_ext80_parse_result cm_ext80_parse(const char *text, cm_ext80 *out);
#endif
