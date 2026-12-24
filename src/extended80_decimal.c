/* Exact portable decimal rendering for canonical binary80. Boost 1.0. */
#include "extended80_decimal.h"
#include <stdint.h>
#include <string.h>
#define LIMBS 1290u
#define EXACT_DIGITS (LIMBS*9u)
#define BASE UINT32_C(1000000000)
#define I80 UINT64_C(0x8000000000000000)
typedef struct decimal80 {char digits[EXACT_DIGITS];unsigned count;int exponent;} decimal80;
typedef struct decimal_integer {uint32_t words[LIMBS];unsigned count;} decimal_integer;
static int multiply(decimal_integer *a,uint32_t factor){
    uint64_t carry=0;unsigned i;
    for(i=0;i<a->count;i++){uint64_t v=(uint64_t)a->words[i]*factor+carry;
        a->words[i]=(uint32_t)(v%BASE);carry=v/BASE;}
    while(carry){if(a->count==LIMBS)return 0;a->words[a->count++]=(uint32_t)(carry%BASE);carry/=BASE;}
    return 1;
}
static int exact_digits(cm_ext80 v,decimal80 *d){
    decimal_integer a;uint64_t s=v.significand;unsigned e=v.sign_exponent&0x7fff,scale_abs,at=0;
    int scale=(e?(int)e-16383:1-16383)-63;
    uint32_t base,chunk;unsigned power,n;
    if(!s){d->digits[0]='0';d->count=1;d->exponent=0;return 1;}
    a.count=0;
    while(s){a.words[a.count++]=(uint32_t)(s%BASE);s/=BASE;}
    scale_abs=(unsigned)(scale<0?-scale:scale);
    base=scale<0?5u:2u;power=scale<0?13u:30u;
    chunk=scale<0?UINT32_C(1220703125):UINT32_C(1073741824);
    n=scale_abs;
    while(n>=power){if(!multiply(&a,chunk))return 0;n-=power;}
    chunk=1;while(n--)chunk*=base;if(!multiply(&a,chunk))return 0;
    while(a.count){
        char reverse[9];unsigned count=0;uint32_t x=a.words[--a.count];
        do{reverse[count++]=(char)('0'+x%10);x/=10;}while(x);
        if(at)while(count<9)reverse[count++]='0';
        while(count)d->digits[at++]=reverse[--count];
    }
    d->count=at;d->exponent=(int)at-1+(scale<0?scale:0);return 1;
}
static int any_nonzero(const decimal80 *d,unsigned start){
    unsigned i;for(i=start;i<d->count;++i)if(d->digits[i]!='0')return 1;return 0;
}
static void make_zero(decimal80 *d){d->digits[0]='0';d->count=1;d->exponent=0;}
static void round_significant(decimal80 *d,int keep,int fixed_quantum){
    int round_up,j;
    if(d->digits[0]=='0')return;
    if(keep<=0){
        round_up=keep==0&&(d->digits[0]>'5'||(d->digits[0]=='5'&&any_nonzero(d,1)));
        if(round_up){d->digits[0]='1';d->count=1;d->exponent=fixed_quantum;}
        else make_zero(d);
        return;
    }
    if((unsigned)keep>=d->count)return;
    round_up=d->digits[keep]>'5'||(d->digits[keep]=='5'&&(any_nonzero(d,(unsigned)keep+1)||(d->digits[keep-1]-'0')%2));
    d->count=(unsigned)keep;
    if(!round_up)return;
    for(j=keep-1;j>=0&&d->digits[j]=='9';--j)d->digits[j]='0';
    if(j<0){d->digits[0]='1';++d->exponent;}else ++d->digits[j];
}
static char digit(const decimal80 *d,int index){
    return index>=0&&(unsigned)index<d->count?d->digits[index]:'0';
}
static unsigned exponent_digits(int exponent,char reversed[8]){
    unsigned n=0,x=(unsigned)(exponent<0?-exponent:exponent);
    do{reversed[n++]=(char)('0'+x%10);x/=10;}while(x);
    while(n<2)reversed[n++]='0';
    return n;
}
size_t cm_ext80_format_decimal(cm_ext80 v,char conversion,int precision,unsigned width,
                               unsigned flags,char *destination,size_t capacity){
    decimal80 d;char sign='\0',reversed[8],lower=conversion;unsigned upper=0,p,frac=0,exp_digits=0;
    unsigned field=v.sign_exponent&0x7fff,significant,integer_digits=0;
    size_t core,total,padding,at=0,i;int scientific=0,point=0,special=field==0x7fff;
    if(!cm_ext80_valid(v)||precision< -1||precision>(int)CM_EXT80_DECIMAL_MAX_FIELD||
       width>CM_EXT80_DECIMAL_MAX_FIELD||(flags&~31u))return 0;
    if(conversion=='F'||conversion=='E'||conversion=='G'){upper=1;lower=(char)(conversion-'A'+'a');}
    if(lower!='f'&&lower!='e'&&lower!='g')return 0;
    if(v.sign_exponent&0x8000)sign='-';else if(flags&CM_EXT80_FMT_PLUS)sign='+';
    else if(flags&CM_EXT80_FMT_SPACE)sign=' ';
    p=precision<0?6u:(unsigned)precision;
    if(special){core=3u+(sign!=0);flags&=~CM_EXT80_FMT_ZERO;}
    else{
        if(!exact_digits(v,&d))return 0;
        if(lower=='f'){
            round_significant(&d,d.exponent+1+(int)p,-(int)p);frac=p;
        }else if(lower=='e'){
            round_significant(&d,(int)p+1,0);scientific=1;frac=p;
        }else {
            if(!p)p=1;
            round_significant(&d,(int)p,0);
            scientific=d.exponent< -4||d.exponent>=(int)p;
            significant=(flags&CM_EXT80_FMT_ALT)?p:d.count;
            if(!(flags&CM_EXT80_FMT_ALT))while(significant>1&&d.digits[significant-1]=='0')--significant;
            if(scientific)frac=significant-1;
            else frac=(int)significant-1>d.exponent?(unsigned)((int)significant-1-d.exponent):0;
        }
        point=frac!=0||(flags&CM_EXT80_FMT_ALT);
        if(scientific){exp_digits=exponent_digits(d.exponent,reversed);core=1u+(unsigned)point+frac+2u+exp_digits;}
        else{integer_digits=d.exponent>=0?(unsigned)d.exponent+1u:1u;core=integer_digits+(unsigned)point+frac;}
        core+=(sign!=0);
    }
    total=core>width?core:width;padding=total-core;
    if(!destination)return total;
    if(capacity<=total)return 0;
    if(!(flags&CM_EXT80_FMT_LEFT)&&!(flags&CM_EXT80_FMT_ZERO))
        while(padding){destination[at++]=' ';--padding;}
    if(sign)destination[at++]=sign;
    if(!(flags&CM_EXT80_FMT_LEFT)&&(flags&CM_EXT80_FMT_ZERO))
        while(padding){destination[at++]='0';--padding;}
    if(special){
        const char *word=v.significand==I80?(upper?"INF":"inf"):(upper?"NAN":"nan");
        memcpy(destination+at,word,3);at+=3;
    }else if(scientific){
        destination[at++]=digit(&d,0);if(point)destination[at++]='.';
        for(i=1;i<=frac;++i)destination[at++]=digit(&d,(int)i);
        destination[at++]=upper?'E':'e';destination[at++]=d.exponent<0?'-':'+';
        while(exp_digits)destination[at++]=reversed[--exp_digits];
    }else{
        for(i=0;i<integer_digits;++i)destination[at++]=d.exponent<0?'0':digit(&d,(int)i);
        if(point)destination[at++]='.';
        for(i=1;i<=frac;++i)destination[at++]=digit(&d,d.exponent+(int)i);
    }
    while(padding){destination[at++]=' ';--padding;}
    destination[at]=0;return at;
}
