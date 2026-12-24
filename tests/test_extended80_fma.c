#include "extended80.h"
#include <assert.h>
#include <float.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static uint64_t seed=UINT64_C(0x9142026ac756c38d);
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
static void compare_fma(cm_ext80 a,cm_ext80 b,cm_ext80 c){
    cm_ext80 actual;volatile long double x=unpack(a),y=unpack(b),z=unpack(c);
    assert(cm_ext80_fma(a,b,c,&actual));equal(actual,pack(fmal(x,y,z)),"fma oracle");
}
static void compare_scale(cm_ext80 a,int exponent){
    cm_ext80 actual;volatile long double x=unpack(a);
    assert(cm_ext80_scalbn(a,exponent,&actual));equal(actual,pack(scalbnl(x,exponent)),"scalbn oracle");
}
#endif
int main(void){
    const uint64_t I=UINT64_C(0x8000000000000000);
    cm_ext80 one=make(I,16383,0),zero=make(0,0,0),nzero=make(0,0,1);
    cm_ext80 inf=make(I,32767,0),nan=make(I|(I>>1),32767,0),ninf=make(I,32767,1),out;
    cm_ext80 minnorm=make(I,1,0),minsub=make(1,0,0),max=make(UINT64_MAX,32766,0);
    cm_ext80 invalid=make(I,0,0);
    assert(cm_ext80_scalbn(one,INT32_MIN,&out));equal(out,zero,"extreme scale underflow");
    assert(cm_ext80_scalbn(one,INT32_MAX,&out));equal(out,inf,"extreme scale overflow");
    assert(cm_ext80_scalbn(minnorm,-63,&out));equal(out,minsub,"min subnormal");
    assert(cm_ext80_scalbn(minnorm,-64,&out));equal(out,zero,"half min tie");
    assert(cm_ext80_scalbn(minsub,63,&out));equal(out,minnorm,"normalize subnormal");
    assert(cm_ext80_scalbn(nzero,INT32_MAX,&out));equal(out,nzero,"signed zero");
    assert(cm_ext80_scalbn(ninf,INT32_MIN,&out));equal(out,ninf,"infinity");
    assert(cm_ext80_fma(one,one,make(I,16383,1),&out));equal(out,zero,"exact cancel");
    assert(cm_ext80_fma(nzero,one,nzero,&out));equal(out,nzero,"negative zero");
    assert(cm_ext80_fma(nzero,one,zero,&out));equal(out,zero,"mixed zero");
    assert(cm_ext80_fma(inf,zero,one,&out));equal(out,nan,"invalid inf zero");
    assert(cm_ext80_fma(inf,one,ninf,&out));equal(out,nan,"invalid opposite infinities");
    assert(cm_ext80_fma(max,make(I,16384,0),make(UINT64_MAX,32766,1),&out));equal(out,max,"overflow before cancellation");
    assert(cm_ext80_fma(make(I+1,16383,0),make(UINT64_MAX-1,16382,0),make(I,16383,1),&out));equal(out,make(I,16257,1),"fused cancellation of rounded product");
    out=one;assert(!cm_ext80_fma(invalid,one,one,&out));equal(out,one,"invalid leaves value");
    assert(!cm_ext80_scalbn(invalid,0,&out));equal(out,one,"invalid scale leaves value");
    assert(!cm_ext80_fma(one,one,one,NULL));assert(!cm_ext80_scalbn(one,0,NULL));
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && !defined(CM_EXT80_NO_NATIVE_ORACLE)
    if(!native_ok()){fprintf(stderr,"native x87 wire oracle unavailable\n");return 2;}
    for(unsigned i=0;i<150000u;i++){
        cm_ext80 a=finite((unsigned)(rand64()%32767)),b=finite((unsigned)(rand64()%32767)),c=finite((unsigned)(rand64()%32767));
        compare_fma(a,b,c);
        compare_scale(a,(int)(rand64()%70001)-35000);
    }
    /* Stress near cancellation, exact-product exponent windows and ties. */
    for(unsigned i=0;i<150000u;i++){
        unsigned e=(unsigned)(rand64()%32755)+6;
        int delta=(int)(rand64()%9)-4;
        cm_ext80 a=finite(e),b=finite(16383),c=finite((unsigned)((int)e+delta)),p;
        assert(cm_ext80_mul(a,b,&p));
        assert(cm_ext80_negate(p,&p));
        compare_fma(a,b,p);compare_fma(a,b,c);
    }
    for(unsigned i=0;i<40000u;i++){
        cm_ext80 a=finite((unsigned)(rand64()%5)),b=finite((unsigned)(rand64()%9)+16379),c=finite((unsigned)(rand64()%6));
        compare_fma(a,b,c);compare_scale(a,(int)(rand64()%261)-130);
    }
    puts("native x87 differential oracle executed");
#else
    /* Same raw-bit boundary assertions are executable under alternate ABI
       compiler profiles. No oracle/qualification credit in that profile. */
    (void)finite;
    puts("native x87 differential oracle not run in this profile");
#endif
    printf("portable binary80 scale/fma: %lu checks passed\n",checks);return 0;
}
