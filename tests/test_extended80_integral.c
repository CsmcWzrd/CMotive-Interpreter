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
    CMPR(CM_EXT80_TRUNCATE,truncl);CMPR(CM_EXT80_FLOOR,floorl);CMPR(CM_EXT80_CEIL,ceill);
    CMPR(CM_EXT80_HALF_AWAY,roundl);CMPR(CM_EXT80_NEAREST_EVEN,nearbyintl);
    CMP1(abs,fabsl);CMP2(copysign,copysignl);CMP2(nextafter,nextafterl);
    CMP1(logb,logbl);CMP2(fdim,fdiml);
    if(x||y){CMP2(fmin,fminl);CMP2(fmax,fmaxl);}
}
#endif
int main(void){
    const uint64_t I=UINT64_C(0x8000000000000000);
    cm_ext80 one=make(I,16383,0),zero=make(0,0,0),nzero=make(0,0,1);
    cm_ext80 inf=make(I,32767,0),nan=make(I|(I>>1),32767,0),ninf=make(I,32767,1),out;
    cm_ext80 half=make(I,16382,0),nhalf=make(I,16382,1),minnorm=make(I,1,0),minsub=make(1,0,0),max=make(UINT64_MAX,32766,0);
    assert(cm_ext80_round_integral(half,CM_EXT80_NEAREST_EVEN,&out));equal(out,zero,"half even");
    assert(cm_ext80_round_integral(nhalf,CM_EXT80_NEAREST_EVEN,&out));equal(out,nzero,"negative half even");
    assert(cm_ext80_round_integral(nhalf,CM_EXT80_HALF_AWAY,&out));equal(out,make(I,16383,1),"negative half away");
    assert(cm_ext80_round_integral(make(I+(I>>1),16383,0),CM_EXT80_NEAREST_EVEN,&out));equal(out,cm_ext80_from_i64(2),"1.5 nearest");
    assert(cm_ext80_round_integral(make(UINT64_MAX,16445,0),CM_EXT80_CEIL,&out));equal(out,make(I,16446,0),"carry rounding");
    assert(cm_ext80_nextafter(zero,ninf,&out));equal(out,make(1,0,1),"negative minsub");
    assert(cm_ext80_nextafter(nzero,zero,&out));equal(out,zero,"signed zero direction");
    assert(cm_ext80_nextafter(minsub,zero,&out));equal(out,zero,"minsub to zero");
    assert(cm_ext80_nextafter(minnorm,zero,&out));equal(out,make(I-1,0,0),"normal to subnormal");
    assert(cm_ext80_nextafter(make(I-1,0,0),one,&out));equal(out,minnorm,"subnormal to normal");
    assert(cm_ext80_nextafter(max,inf,&out));equal(out,inf,"max to infinity");
    assert(cm_ext80_nextafter(inf,zero,&out));equal(out,max,"infinity to max");
    assert(cm_ext80_logb(minsub,&out));equal(out,cm_ext80_from_i64(-16445),"subnormal binary exponent");
    assert(cm_ext80_logb(zero,&out));equal(out,ninf,"zero binary exponent");
    assert(cm_ext80_fmax(nzero,zero,&out));equal(out,zero,"max signed zero");
    assert(cm_ext80_fmin(zero,nzero,&out));equal(out,nzero,"min signed zero");
    assert(cm_ext80_fmax(nan,one,&out));equal(out,one,"max NaN and number");
    assert(cm_ext80_fmin(one,nan,&out));equal(out,one,"min number and NaN");
    assert(cm_ext80_fdim(one,inf,&out));equal(out,zero,"positive difference clamp");
    out=one;assert(!cm_ext80_round_integral(one,(enum cm_ext80_round_mode)99,&out));equal(out,one,"invalid mode leaves output");
    assert(!cm_ext80_nextafter(make(I,0,0),one,&out));equal(out,one,"invalid encoding leaves output");
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && !defined(CM_EXT80_NO_NATIVE_ORACLE)
    if(!native_ok()){fprintf(stderr,"native x87 wire oracle unavailable\n");return 2;}
    for(unsigned i=0;i<100000u;i++){
        compare(finite((unsigned)(rand64()%32767)),finite((unsigned)(rand64()%32767)));
        compare(finite((unsigned)(rand64()%75)+16375),finite((unsigned)(rand64()%75)+16375));
    }
    for(unsigned i=0;i<10000u;i++)compare(finite((unsigned)(rand64()%5)),finite((unsigned)(rand64()%5)));
    compare(inf,one);compare(ninf,one);compare(nan,one);compare(one,nan);compare(zero,one);compare(nzero,one);
    puts("native x87 differential oracle executed");
#else
    (void)finite;
    puts("native x87 differential oracle not run in this profile");
#endif
    printf("portable binary80 integral/adjacent services: %lu checks passed\n",checks);return 0;
}
