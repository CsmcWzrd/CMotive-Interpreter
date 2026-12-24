#include "extended80.h"
#include <assert.h>
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
static uint64_t seed=UINT64_C(0xb857529f45b7f179);
static unsigned long checks;
static uint64_t rand64(void){seed^=seed<<13;seed^=seed>>7;seed^=seed<<17;return seed;}
static cm_ext80 make(uint64_t s,unsigned e,int neg){cm_ext80 x={s,(uint16_t)(e|(neg?0x8000:0))};return x;}
static int same(cm_ext80 a,cm_ext80 b){
    enum cm_ext80_class ca,cb;
    return cm_ext80_classify(a,&ca)&&cm_ext80_classify(b,&cb)&&
      ((ca==CM_EXT80_NAN&&cb==CM_EXT80_NAN)||(a.significand==b.significand&&a.sign_exponent==b.sign_exponent));
}
static void equal(cm_ext80 actual,cm_ext80 expected,const char *name){
    ++checks;
    if(!same(actual,expected)){
        fprintf(stderr,"%s got %04x:%016llx expected %04x:%016llx\n",name,
                actual.sign_exponent,(unsigned long long)actual.significand,
                expected.sign_exponent,(unsigned long long)expected.significand);
        exit(1);
    }
}
static cm_ext80 finite(unsigned exp){
    uint64_t s=rand64();
    if(exp)s|=UINT64_C(0x8000000000000000);else s&=UINT64_C(0x7fffffffffffffff);
    return make(s,exp,(int)(rand64()&1));
}
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && !defined(CM_EXT80_NO_NATIVE_ORACLE)
static int native_ok(void){
    const long double one=1.0L;unsigned char expected[16];
    assert(cm_ext80_encode(cm_ext80_from_i64(1),expected));
    return (sizeof(long double)==12||sizeof(long double)==16)&&!memcmp(&one,expected,10);
}
static long double unpack(cm_ext80 v){
    unsigned char wire[16];long double y=0;
    assert(cm_ext80_encode(v,wire));memcpy(&y,wire,10);return y;
}
static cm_ext80 pack(long double v){
    unsigned char wire[16]={0};cm_ext80 out;
    memcpy(wire,&v,10);
    if((wire[8]==255&&(wire[9]&127)==127)&&isnan(v))wire[7]|=0x40;
    assert(cm_ext80_decode(wire,&out));return out;
}
#define CMP1(op,reference) do{assert(cm_ext80_##op(a,&out));equal(out,pack(reference(x)),#op);}while(0)
#define CMP2(op,reference) do{assert(cm_ext80_##op(a,b,&out));equal(out,pack(reference(x,y)),#op);}while(0)
#define CMPR(mode,reference) do{assert(cm_ext80_round_integral(a,mode,&out));equal(out,pack(reference(x)),#mode);}while(0)
static void compare(cm_ext80 a,cm_ext80 b){
    cm_ext80 out;volatile long double x=unpack(a),y=unpack(b);
    CMP1(sqrt,sqrtl);CMP2(fmod,fmodl);CMP2(remainder,remainderl);
}
#endif
int main(void){
    const uint64_t I=UINT64_C(0x8000000000000000);
    cm_ext80 one=make(I,16383,0),zero=make(0,0,0),nzero=make(0,0,1);
    cm_ext80 inf=make(I,32767,0),nan=make(I|(I>>1),32767,0),ninf=make(I,32767,1),out;
    cm_ext80 two=cm_ext80_from_i64(2),three=cm_ext80_from_i64(3),five=cm_ext80_from_i64(5);
    assert(cm_ext80_sqrt(cm_ext80_from_i64(4),&out));equal(out,two,"sqrt four");
    assert(cm_ext80_sqrt(one,&out));equal(out,one,"sqrt one");
    assert(cm_ext80_sqrt(nzero,&out));equal(out,nzero,"sqrt negative zero");
    assert(cm_ext80_sqrt(inf,&out));equal(out,inf,"sqrt infinity");
    assert(cm_ext80_sqrt(ninf,&out));equal(out,nan,"sqrt negative infinity");
    assert(cm_ext80_sqrt(cm_ext80_from_i64(-1),&out));equal(out,nan,"sqrt negative");
    assert(cm_ext80_fmod(five,two,&out));equal(out,one,"5 fmod 2");
    assert(cm_ext80_fmod(cm_ext80_from_i64(-5),two,&out));equal(out,cm_ext80_from_i64(-1),"negative fmod");
    assert(cm_ext80_remainder(five,two,&out));equal(out,one,"even quotient tie");
    assert(cm_ext80_remainder(three,two,&out));equal(out,cm_ext80_from_i64(-1),"odd quotient tie");
    assert(cm_ext80_remainder(cm_ext80_from_i64(-3),two,&out));equal(out,one,"negative odd tie");
    assert(cm_ext80_fmod(cm_ext80_from_i64(-4),two,&out));equal(out,nzero,"negative divisible");
    assert(cm_ext80_fmod(five,zero,&out));equal(out,nan,"zero divisor");
    assert(cm_ext80_fmod(inf,two,&out));equal(out,nan,"infinite dividend");
    assert(cm_ext80_remainder(three,inf,&out));equal(out,three,"infinite divisor");
    assert(cm_ext80_remainder(one,three,&out));equal(out,one,"less than half");
    assert(cm_ext80_remainder(two,three,&out));equal(out,cm_ext80_from_i64(-1),"greater than half");
    out=one;assert(!cm_ext80_sqrt(make(I,0,0),&out));equal(out,one,"invalid leaves value");
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && !defined(CM_EXT80_NO_NATIVE_ORACLE)
    if(!native_ok()){fprintf(stderr,"native x87 wire oracle unavailable\n");return 2;}
    for(unsigned i=0;i<100000u;i++){
        unsigned e=(unsigned)(rand64()%32740)+10;
        int delta=(int)(rand64()%21)-10;
        compare(finite(e),finite((unsigned)((int)e+delta)));
    }
    for(unsigned i=0;i<5000u;i++)compare(finite((unsigned)(rand64()%32767)),finite((unsigned)(rand64()%32767)));
    for(unsigned i=0;i<10000u;i++)compare(finite((unsigned)(rand64()%6)),finite((unsigned)(rand64()%6)));
    compare(inf,one);compare(ninf,one);compare(nan,one);compare(one,nan);compare(zero,one);compare(nzero,one);
    puts("native x87 differential oracle executed");
#else
    (void)finite;
    puts("native x87 differential oracle not run in this profile");
#endif
    printf("portable binary80 sqrt/remainder: %lu checks passed\n",checks);return 0;
}
