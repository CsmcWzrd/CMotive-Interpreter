/* Portable scientific formatter roundtrip and native x87 oracle. */
#include "extended80_format.h"
#include "extended80_parse.h"
#include <float.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#define I80 UINT64_C(0x8000000000000000)
static unsigned count;
#define CHECK(c) do{++count;if(!(c)){fprintf(stderr,"line %d failed: %s; text=%s\n",__LINE__,#c,text);return 1;}}while(0)
static uint64_t rng(void){static uint64_t s=UINT64_C(0x829ec54a73b6d011);s^=s<<13;s^=s>>7;s^=s<<17;return s;}
static int equal(cm_ext80 a,cm_ext80 b){return a.sign_exponent==b.sign_exponent&&a.significand==b.significand;}
int main(void){
    cm_ext80 v,w;char text[80]={0};unsigned k;size_t n;char general[80];
    struct row {cm_ext80 v;const char *want;} known[]={
        {{0,0},"0.00000000000000000000e+00"},{{0,0x8000},"-0.00000000000000000000e+00"},
        {{I80,16383},"1.00000000000000000000e+00"},{{I80,0x7fff},"inf"},
        {{I80,0xffff},"-inf"},{{I80|UINT64_C(0x4000000000000000),0x7fff},"nan"},
        {{1,0},"3.64519953188247460253e-4951"},
        {{UINT64_MAX,0x7ffe},"1.18973149535723176502e+4932"}};
    for(k=0;k<sizeof(known)/sizeof(known[0]);++k){
        n=cm_ext80_format_scientific(known[k].v,text,sizeof(text));
        CHECK(n==strlen(known[k].want)&&!strcmp(text,known[k].want));
        CHECK(cm_ext80_parse(text,&w)==CM_EXT80_PARSE_OK&&equal(w,known[k].v));
    }
    strcpy(text,"unchanged");CHECK(!cm_ext80_format_scientific(cm_ext80_from_i64(1),text,2)&&!strcmp(text,"unchanged"));
    for(k=0;k<1500;++k){
        unsigned exp=k%4==0?(unsigned)(rng()%0x7fff):16000+(unsigned)(rng()%800);
        if(k%9==0)exp=0;
        v=(cm_ext80){rng(),(uint16_t)(exp|((rng()&1)?0x8000:0))};
        if(exp)v.significand|=I80;else v.significand&=~I80;
        n=cm_ext80_format_scientific(v,text,sizeof(text));
        CHECK(n&&n==strlen(text));CHECK(cm_ext80_parse(text,&w)==CM_EXT80_PARSE_OK&&equal(v,w));
        n=cm_ext80_format_general(v,general,sizeof(general));
        CHECK(n&&n==strlen(general));CHECK(cm_ext80_parse(general,&w)==CM_EXT80_PARSE_OK&&equal(v,w));
#if LDBL_MANT_DIG==64 && LDBL_MAX_EXP==16384
        if(sizeof(long double)==12||sizeof(long double)==16){
            unsigned char wire[16];long double x=0;char want[80];
            CHECK(cm_ext80_encode(v,wire));memcpy(&x,wire,10);
            CHECK(snprintf(want,sizeof(want),"%.20Le",x)>0);
            CHECK(!strcmp(text,want));
            CHECK(snprintf(want,sizeof(want),"%.21Lg",x)>0);
            CHECK(!strcmp(general,want));
        }
#endif
    }
    printf("portable binary80 scientific/general formatting: %u checks passed\n",count);return 0;
}
