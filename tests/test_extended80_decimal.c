#include "extended80_decimal.h"
#include <assert.h>
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
static uint64_t seed=UINT64_C(0x728ece87a4aab547);
static unsigned long checks;
static uint64_t rand64(void){seed^=seed<<13;seed^=seed>>7;seed^=seed<<17;return seed;}
static cm_ext80 make(uint64_t s,unsigned e,int neg){cm_ext80 x={s,(uint16_t)(e|(neg?0x8000:0))};return x;}
static void expected(cm_ext80 a,char c,int p,unsigned w,unsigned f,const char *want){
    char *got;size_t n=cm_ext80_format_decimal(a,c,p,w,f,NULL,0);
    assert(n==strlen(want));got=malloc(n+1);assert(got);
    memset(got,0x5a,n+1);
    assert(!cm_ext80_format_decimal(a,c,p,w,f,got,n));
    assert(got[0]==0x5a&&got[n]==0x5a);
    assert(cm_ext80_format_decimal(a,c,p,w,f,got,n+1)==n);
    if(strcmp(want,got)){
        fprintf(stderr,"format %c prec %d width %u flags %u: expected '%s', received '%s'\n",c,p,w,f,want,got);
        abort();
    }
    ++checks;free(got);
}
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && !defined(CM_EXT80_NO_NATIVE_ORACLE)
static int native_ok(void){
    const long double one=1.0L;unsigned char expected[16];
    assert(cm_ext80_encode(cm_ext80_from_i64(1),expected));return (sizeof(long double)==12||sizeof(long double)==16)&&!memcmp(&one,expected,10);
}
static long double unpack(cm_ext80 v){
    unsigned char wire[16];long double y=0;assert(cm_ext80_encode(v,wire));memcpy(&y,wire,10);return y;
}
static cm_ext80 random_finite(unsigned exponent){
    uint64_t s=rand64();
    if(exponent)s|=UINT64_C(0x8000000000000000);else s&=UINT64_C(0x7fffffffffffffff);
    return make(s,exponent,(int)(rand64()&1));
}
static void compare(cm_ext80 a,char c,int p,unsigned w,unsigned f){
    char fmt[64],buf[10000];unsigned at=0;int n;long double x=unpack(a);
    fmt[at++]='%';
    if(f&1)fmt[at++]='-';
    if(f&2)fmt[at++]='+';
    if(f&4)fmt[at++]=' ';
    if(f&8)fmt[at++]='#';
    if(f&16)fmt[at++]='0';
    if(w)at+=(unsigned)snprintf(fmt+at,sizeof(fmt)-at,"%u",w);
    if(p>=0)at+=(unsigned)snprintf(fmt+at,sizeof(fmt)-at,".%d",p);
    fmt[at++]='L';fmt[at++]=c;fmt[at]=0;
    n=snprintf(buf,sizeof(buf),fmt,x);assert(n>0&&(size_t)n<sizeof(buf));
    expected(a,c,p,w,f,buf);
}
#endif
int main(void){
    const uint64_t I=UINT64_C(0x8000000000000000);
    cm_ext80 one=make(I,16383,0),zero=make(0,0,0),negative_zero=make(0,0,1);
    cm_ext80 half=make(I,16382,0),negative_half=make(I,16382,1),inf=make(I,32767,0),nan=make(I|(I>>1),32767,1);
    expected(one,'f',-1,0,0,"1.000000");expected(one,'F',0,0,CM_EXT80_FMT_ALT,"1.");
    expected(zero,'e',2,0,0,"0.00e+00");expected(negative_zero,'g',0,0,0,"-0");
    expected(half,'f',0,0,0,"0");expected(negative_half,'f',0,0,0,"-0");
    expected(make(I+(I>>1),16383,0),'f',0,0,0,"2");
    expected(make(I+(I>>2),16384,0),'f',0,0,0,"2");
    expected(one,'g',5,0,CM_EXT80_FMT_ALT,"1.0000");
    expected(one,'E',0,10,CM_EXT80_FMT_PLUS|CM_EXT80_FMT_ZERO,"+00001E+00");
    expected(one,'f',1,9,CM_EXT80_FMT_LEFT|CM_EXT80_FMT_ZERO,"1.0      ");
    expected(inf,'G',3,8,CM_EXT80_FMT_PLUS|CM_EXT80_FMT_ZERO,"    +INF");
    expected(nan,'F',0,0,0,"-NAN");
    assert(!cm_ext80_format_decimal(one,'a',0,0,0,NULL,0));
    assert(!cm_ext80_format_decimal(make(I,0,0),'f',0,0,0,NULL,0));
    assert(cm_ext80_format_decimal(one,'f',1048576,0,0,NULL,0)==1048578);
    assert(!cm_ext80_format_decimal(one,'f',1048577,0,0,NULL,0));
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384 && !defined(CM_EXT80_NO_NATIVE_ORACLE)
    static const char conversions[]="fe gFEG";
    if(!native_ok()){fprintf(stderr,"native x87 wire oracle unavailable\n");return 2;}
    for(unsigned i=0;i<6000u;i++){
        const char codes[]="fegFEG";char c=codes[rand64()%6];
        cm_ext80 x=random_finite((unsigned)(rand64()%120)+16320);
        int p=(int)(rand64()%74)-1;unsigned w=(unsigned)(rand64()%38),f=(unsigned)(rand64()%32);
        compare(x,c,p,w,f);
    }
    for(unsigned i=0;i<750u;i++){
        const char codes[]="fegFEG";char c=codes[rand64()%6];
        compare(random_finite((unsigned)(rand64()%32767)),c,(int)(rand64()%60),0,0);
    }
    for(unsigned i=0;i<6;i++){
        char c="fegFEG"[i];compare(make(1,0,0),c,0,0,0);compare(make(I,1,0),c,31,14,17);
        compare(make(UINT64_MAX,32766,0),c,21,0,0);compare(negative_zero,c,7,9,3);
        compare(inf,c,5,8,31);compare(nan,c,2,10,16);
    }
    (void)conversions;
    puts("native x87 differential oracle executed");
#else
    (void)rand64;
    puts("native x87 differential oracle not run in this profile");
#endif
    printf("portable binary80 decimal formatting: %lu checks passed\n",checks);return 0;
}
