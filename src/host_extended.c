/* Native x87 compatibility and portable canonical binary80 carrier. BSL-1.0. */
#include "host_services.h"
#include <float.h>
#include <limits.h>
#include <string.h>

#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && LDBL_MIN_EXP==-16381
int cm_host_ldouble_supported(void) {
    /* The fixed 16-byte VM wire value is not the native ABI's sizeof.
     * i386 SysV commonly stores the same 80 bits in a 12-byte object. */
    const uint16_t endian=1;
    const long double one=1.0L, negative_zero=-0.0L;
    static const unsigned char one80[10]={0,0,0,0,0,0,0,0x80,0xff,0x3f};
    static const unsigned char negative_zero80[10]={0,0,0,0,0,0,0,0,0,0x80};
    if(CHAR_BIT!=8 || (sizeof(long double)!=12 && sizeof(long double)!=16) ||
       LDBL_MANT_DIG!=64 || LDBL_MAX_EXP!=16384 || LDBL_MIN_EXP!=-16381 ||
       *(const unsigned char *)&endian!=1) return 0;
    /* Never infer the encoding from size/mantissa alone, nor inspect padding. */
    return !memcmp(&one,one80,sizeof(one80)) &&
           !memcmp(&negative_zero,negative_zero80,sizeof(negative_zero80));
}
static int ldouble_encoding_valid(const unsigned char *bytes) {
    unsigned exponent=(unsigned)bytes[8]|((unsigned)(bytes[9]&0x7f)<<8);
    unsigned integer_bit=bytes[7]>>7;size_t k;int fraction=(bytes[7]&0x7f)!=0;
    for(k=0;k<7;k++)if(bytes[k])fraction=1;
    for(k=10;k<CM_HOST_LDOUBLE_BYTES;k++)if(bytes[k])return 0;
    if((exponent==0&&integer_bit)||(exponent!=0&&!integer_bit))return 0;
    if(exponent==0x7fff&&fraction&&!(bytes[7]&0x40))return 0;
    return 1;
}
int cm_host_ldouble_pack(long double value,unsigned char bytes[16]) {
    unsigned exponent;size_t k;int fraction;
    if(!bytes||!cm_host_ldouble_supported())return 0;
    memset(bytes,0,CM_HOST_LDOUBLE_BYTES);memcpy(bytes,&value,10);
    exponent=(unsigned)bytes[8]|((unsigned)(bytes[9]&0x7f)<<8);
    fraction=(bytes[7]&0x7f)!=0;for(k=0;k<7;k++)if(bytes[k])fraction=1;
    if(exponent==0x7fff&&fraction)bytes[7]|=0x40;
    return ldouble_encoding_valid(bytes);
}
int cm_host_ldouble_unpack(const unsigned char bytes[16],long double *value) {
    if(!bytes||!value||!cm_host_ldouble_supported()||!ldouble_encoding_valid(bytes))return 0;
    memset(value,0,sizeof(*value));memcpy(value,bytes,10);return 1;
}
#else
/* Do not even compile native memcpy paths on binary64/binary128 ABIs. */
int cm_host_ldouble_supported(void) { return 0; }
int cm_host_ldouble_pack(long double value,unsigned char bytes[16]) {
    (void)value;(void)bytes;return 0;
}
int cm_host_ldouble_unpack(const unsigned char bytes[16],long double *value) {
    (void)bytes;(void)value;return 0;
}
#endif
int cm_host_ldouble_uses_portable(void) {
#if defined(CMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE) && CMOTIVE_EXPERIMENTAL_PORTABLE_LDOUBLE
    return 1;
#else
    return 0;
#endif
}
int cm_host_value_set_extended_wire(cm_host_value *value,const unsigned char bytes[16]) {
    cm_ext80 decoded;
    long double mirror=0.0L;
    if(!value||value->kind!=CM_HOST_EXTENDED||!cm_ext80_decode(bytes,&decoded))return 0;
    if(cm_host_ldouble_supported()&&!cm_host_ldouble_unpack(bytes,&mirror))return 0;
    value->extended=mirror;
    value->extended_wire=decoded;
    value->extended_wire_valid=1;
    return 1;
}
int cm_host_value_get_extended_wire(const cm_host_value *value,unsigned char bytes[16]) {
    if(!value||value->kind!=CM_HOST_EXTENDED||!bytes)return 0;
    if(value->extended_wire_valid)return cm_ext80_encode(value->extended_wire,bytes);
    return cm_host_ldouble_pack(value->extended,bytes);
}
