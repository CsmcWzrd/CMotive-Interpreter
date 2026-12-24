/* Canonical x87-style hexadecimal wire rendering; Boost 1.0. */
#include "extended80_hex.h"
#include <stdint.h>
#include <string.h>
#define I80 UINT64_C(0x8000000000000000)
size_t cm_ext80_format_hex(cm_ext80 v,char conversion,int precision,unsigned width,
                           unsigned flags,char *destination,size_t capacity){
    unsigned field=v.sign_exponent&0x7fff,p,upper=conversion=='A',exp_count=0;
    unsigned i,shift,x;int exponent,point,special=field==0x7fff;
    uint64_t s=v.significand;char sign=0,rev[8];size_t at=0,core,pad,total;
    const char *hex=upper?"0123456789ABCDEF":"0123456789abcdef";
    if(!cm_ext80_valid(v)||(conversion!='a'&&conversion!='A')||precision< -1||
       precision>(int)CM_EXT80_DECIMAL_MAX_FIELD||width>CM_EXT80_DECIMAL_MAX_FIELD||(flags&~31u))return 0;
    if(v.sign_exponent&0x8000)sign='-';else if(flags&CM_EXT80_FMT_PLUS)sign='+';
    else if(flags&CM_EXT80_FMT_SPACE)sign=' ';
    exponent=!s?0:(field?(int)field-16383:1-16383)-3;
    if(special){core=3u+(sign!=0);flags&=~CM_EXT80_FMT_ZERO;p=0;point=0;}
    else{
        if(precision<0){
            p=15;while(p&&((s>>(60-4*p))&15u)==0)--p;
        }else{
            p=(unsigned)precision;
            if(p<15){
                uint64_t mask,remain,half,retained,step;
                shift=60-4*p;step=UINT64_C(1)<<shift;mask=step-1;
                remain=s&mask;half=step>>1;retained=s&~mask;
                if(remain>half||(remain==half&&(retained&step))){
                    retained+=step;if(!retained){retained=UINT64_C(1)<<60;exponent+=4;}
                }
                s=retained;
            }
        }
        point=p!=0||(flags&CM_EXT80_FMT_ALT);
        x=(unsigned)(exponent<0?-exponent:exponent);
        do{rev[exp_count++]=(char)('0'+x%10);x/=10;}while(x);
        core=2u+1u+(unsigned)point+p+2u+exp_count+(sign!=0);
    }
    total=core>width?core:width;pad=total-core;
    if(!destination)return total;
    if(capacity<=total)return 0;
    if(!(flags&CM_EXT80_FMT_LEFT)&&!(flags&CM_EXT80_FMT_ZERO))
        while(pad){destination[at++]=' ';--pad;}
    if(sign)destination[at++]=sign;
    if(special){
        const char *word=s==I80?(upper?"INF":"inf"):(upper?"NAN":"nan");
        memcpy(destination+at,word,3);at+=3;
    }else{
        destination[at++]='0';destination[at++]=upper?'X':'x';
        if(!(flags&CM_EXT80_FMT_LEFT)&&(flags&CM_EXT80_FMT_ZERO))
            while(pad){destination[at++]='0';--pad;}
        destination[at++]=hex[s>>60];
        if(point)destination[at++]='.';
        for(i=1;i<=p;++i)destination[at++]=i<=15?hex[(s>>(60-4*i))&15u]:'0';
        destination[at++]=upper?'P':'p';destination[at++]=exponent<0?'-':'+';
        while(exp_count)destination[at++]=rev[--exp_count];
    }
    while(pad){destination[at++]=' ';--pad;}
    destination[at]=0;return at;
}
