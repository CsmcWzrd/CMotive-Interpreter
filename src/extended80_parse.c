/* Exact bounded portable CMotive binary80 literal conversion. Boost 1.0. */
#include "extended80_parse.h"
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#define WORDS 1024u
#define MAX_DIGITS 1024u
#define MAX_INPUT 2048u
#define I80 UINT64_C(0x8000000000000000)
#define Q80 UINT64_C(0x4000000000000000)
#define BIAS80 16383
typedef struct big {uint32_t word[WORDS];unsigned used;} big;
static void zero(big *v){v->used=0;memset(v->word,0,sizeof(v->word));}
static void trim(big *v){while(v->used&&!v->word[v->used-1])--v->used;}
static int muladd(big *v,unsigned scale,unsigned add){
    uint64_t carry=add;unsigned i;
    for(i=0;i<v->used;i++){
        carry+=(uint64_t)v->word[i]*scale;v->word[i]=(uint32_t)carry;carry>>=32;
    }
    if(carry){if(v->used==WORDS)return 0;v->word[v->used++]=(uint32_t)carry;}
    return 1;
}
static unsigned bits(const big *v){
    uint32_t high;unsigned n;
    if(!v->used)return 0;
    high=v->word[v->used-1];n=32*(v->used-1);
    while(high){high>>=1;++n;}return n;
}
static int cmp(const big *a,const big *b){
    unsigned i=a->used;
    if(a->used!=b->used)return a->used>b->used?1:-1;
    while(i--){if(a->word[i]!=b->word[i])return a->word[i]>b->word[i]?1:-1;}
    return 0;
}
static int shifted(const big *v,unsigned shift,big *out){
    unsigned words=shift/32,rem=shift%32,i;uint64_t carry=0;
    zero(out);if(!v->used)return 1;
    if(words>=WORDS||v->used>WORDS-words)return 0;
    for(i=0;i<v->used;i++){
        carry|=(uint64_t)v->word[i]<<rem;
        out->word[i+words]=(uint32_t)carry;carry>>=32;
    }
    out->used=i+words;
    if(carry){if(out->used==WORDS)return 0;out->word[out->used++]=(uint32_t)carry;}
    return 1;
}
static void subtract(big *a,const big *b){
    uint64_t borrow=0;unsigned i;
    for(i=0;i<a->used;i++){
        uint64_t sub=(i<b->used?b->word[i]:0)+borrow;
        uint64_t word=a->word[i];a->word[i]=(uint32_t)(word-sub);borrow=word<sub;
    }
    trim(a);
}
static int floor_log2_ratio(const big *n,const big *d,int *out){
    big t;int guess=(int)bits(n)-(int)bits(d);
    int relation;
    if(guess>=0){if(!shifted(d,(unsigned)guess,&t))return 0;relation=cmp(n,&t);}
    else{if(!shifted(n,(unsigned)-guess,&t))return 0;relation=cmp(&t,d);}
    *out=guess-(relation<0);return 1;
}
/* quotient is at most 64 bits. Compute it with exact shift/subtract,
 * then compare twice the remainder against the denominator for ties. */
static int rounded_quotient(big *n,const big *d,uint64_t *out,int *carry){
    big t;int shift=(int)bits(n)-(int)bits(d),relation;
    uint64_t q=0;
    if(shift>64)return 0;
    for(;shift>=0;--shift){
        if(!shifted(d,(unsigned)shift,&t))return 0;
        if(cmp(n,&t)>=0){
            if(shift>=64)return 0;
            subtract(n,&t);q|=UINT64_C(1)<<shift;
        }
    }
    if(!shifted(n,1,&t))return 0;
    relation=cmp(&t,d);
    *carry=0;
    if(relation>0||(relation==0&&(q&1))){if(++q==0)*carry=1;}
    *out=q;return 1;
}
static int digit(char c){
    if(c>='0'&&c<='9')return c-'0';
    if(c>='a'&&c<='f')return c-'a'+10;
    if(c>='A'&&c<='F')return c-'A'+10;
    return -1;
}
static char lower(char c){return c>='A'&&c<='Z'?(char)(c+'a'-'A'):c;}
static int word_equal(const char *p,const char *constant){
    while(*constant&&lower(*p)==*constant){++p;++constant;}
    return !*p&&!*constant;
}
enum cm_ext80_parse_result cm_ext80_parse(const char *text,cm_ext80 *out){
    const char *p;
    big n,d,a,b;cm_ext80 result;unsigned count=0,significant=0,frac=0,i,length=0;
    int neg=0,hex=0,dot=0,saw=0,value,e=0,e_neg=0,exponent_digits=0,q,scale,exponent,shift,carry;
    uint64_t sig;
    if(!text||!out)return CM_EXT80_PARSE_SYNTAX;
    for(p=text;*p;++p)if(++length>MAX_INPUT)return CM_EXT80_PARSE_LIMIT;
    p=text;if(*p=='+'||*p=='-'){neg=*p=='-';++p;}
    if(word_equal(p,"inf")||word_equal(p,"infinity")){
        result=(cm_ext80){I80,(uint16_t)(0x7fff|(neg?0x8000:0))};*out=result;return CM_EXT80_PARSE_OK;}
    if(word_equal(p,"nan")){
        result=(cm_ext80){I80|Q80,(uint16_t)(0x7fff|(neg?0x8000:0))};*out=result;return CM_EXT80_PARSE_OK;}
    if(p[0]=='0'&&lower(p[1])=='x'){hex=1;p+=2;}
    zero(&n);zero(&d);muladd(&d,1,1);
    for(;;++p){
        value=digit(*p);
        if(value>=0&&value<(hex?16:10)){
            saw=1;if(++count>MAX_DIGITS)return CM_EXT80_PARSE_LIMIT;
            if(dot)++frac;
            if(value||significant)++significant;
            if(!muladd(&n,hex?16:10,(unsigned)value))return CM_EXT80_PARSE_LIMIT;
        }else if(*p=='.'&&!dot)dot=1;
        else break;
    }
    if(!saw)return CM_EXT80_PARSE_SYNTAX;
    if(lower(*p)==(hex?'p':'e')){
        ++p;if(*p=='+'||*p=='-'){e_neg=*p=='-';++p;}
        while(*p>='0'&&*p<='9'){
            exponent_digits=1;
            if(e<100000)e=e*10+(*p-'0');
            ++p;
        }
        if(!exponent_digits)return CM_EXT80_PARSE_SYNTAX;
        if(e_neg)e=-e;
    }
    if(*p)return CM_EXT80_PARSE_SYNTAX;
    if(!n.used){result=(cm_ext80){0,(uint16_t)(neg?0x8000:0)};*out=result;return CM_EXT80_PARSE_OK;}
    if(hex){
        q=e-4*(int)frac;scale=q;
        if(q+(int)bits(&n)>16386||q+(int)bits(&n)<-16447)return CM_EXT80_PARSE_RANGE;
    }else{
        q=e-(int)frac;scale=q;
        if(q+(int)significant>4935||q+(int)significant< -4955)return CM_EXT80_PARSE_RANGE;
        if(q>=0){for(i=0;i<(unsigned)q;++i)if(!muladd(&n,5,0))return CM_EXT80_PARSE_LIMIT;}
        else{for(i=0;i<(unsigned)-q;++i)if(!muladd(&d,5,0))return CM_EXT80_PARSE_LIMIT;}
    }
    if(!floor_log2_ratio(&n,&d,&exponent))return CM_EXT80_PARSE_LIMIT;
    exponent+=scale;
    if(exponent>16383||exponent< -16446)return CM_EXT80_PARSE_RANGE;
    if(exponent< -16382)exponent=-16382;
    shift=scale+63-exponent;
    if(shift>=0){if(!shifted(&n,(unsigned)shift,&a))return CM_EXT80_PARSE_LIMIT;b=d;}
    else{if(!shifted(&d,(unsigned)-shift,&b))return CM_EXT80_PARSE_LIMIT;a=n;}
    if(!rounded_quotient(&a,&b,&sig,&carry))return CM_EXT80_PARSE_LIMIT;
    if(carry){sig=I80;++exponent;}
    if(!sig||exponent>16383)return CM_EXT80_PARSE_RANGE;
    result.significand=sig;
    result.sign_exponent=(uint16_t)((sig&I80?(unsigned)(exponent+BIAS80):0)|(neg?0x8000:0));
    if(!cm_ext80_valid(result))return CM_EXT80_PARSE_RANGE;
    *out=result;return CM_EXT80_PARSE_OK;
}

/* Share the parser's bounded integer primitives; work on exact rationals
 * rather than performing any native floating-point conversion. */
#include "extended80_format.h"
static unsigned bit64(uint64_t v){unsigned n=0;while(v>>1){v>>=1;++n;}return n;}
static int decimal_exponent_guess(int e){
    int scaled=e*30103;
    return scaled>=0?scaled/100000:-((-scaled+99999)/100000);
}
size_t cm_ext80_format_scientific(cm_ext80 v,char *destination,size_t capacity){
    char tmp[48];unsigned char digit_buf[21]={0};
    big n,d,a,b,t;unsigned i,field=(unsigned)v.sign_exponent&0x7fff,negative=v.sign_exponent>>15;
    int binary_scale,decimal_exponent=0,shift,relation,j;
    unsigned at=0,abs_exp;
    if(!destination||!cm_ext80_valid(v))return 0;
    if(negative)tmp[at++]='-';
    if(field==0x7fff){
        const char *word=v.significand==I80?"inf":"nan";
        memcpy(tmp+at,word,3);at+=3;goto done;
    }
    if(v.significand){
        binary_scale=(field?(int)field-BIAS80:1-BIAS80)-63;
        decimal_exponent=decimal_exponent_guess(binary_scale+(int)bit64(v.significand));
        zero(&n);zero(&d);n.word[0]=(uint32_t)v.significand;n.word[1]=(uint32_t)(v.significand>>32);n.used=n.word[1]?2:1;
        if(!muladd(&d,1,1))return 0;
        /* Form value / 10^decimal_exponent. The exponent estimate is only
         * a starting point; exact integer comparisons correct it. */
        if(decimal_exponent>=0){
            for(i=0;i<(unsigned)decimal_exponent;++i)if(!muladd(&d,5,0))return 0;
        }else{
            for(i=0;i<(unsigned)-decimal_exponent;++i)if(!muladd(&n,5,0))return 0;
        }
        shift=binary_scale-decimal_exponent;
        if(shift>=0){if(!shifted(&n,(unsigned)shift,&a))return 0;b=d;}
        else{if(!shifted(&d,(unsigned)-shift,&b))return 0;a=n;}
        while(cmp(&a,&b)<0){if(!muladd(&a,10,0))return 0;--decimal_exponent;}
        for(;;){
            t=b;if(!muladd(&t,10,0))return 0;
            if(cmp(&a,&t)<0)break;
            b=t;++decimal_exponent;
        }
        for(i=0;i<21;++i){
            while(cmp(&a,&b)>=0){subtract(&a,&b);if(++digit_buf[i]>9)return 0;}
            if(i<20&&!muladd(&a,10,0))return 0;
        }
        if(!shifted(&a,1,&t))return 0;
        relation=cmp(&t,&b);
        if(relation>0||(relation==0&&(digit_buf[20]&1))){
            for(j=20;j>=0&&digit_buf[j]==9;--j)digit_buf[j]=0;
            if(j<0){digit_buf[0]=1;++decimal_exponent;}
            else ++digit_buf[j];
        }
    }
    tmp[at++]=(char)('0'+digit_buf[0]);tmp[at++]='.';
    for(i=1;i<21;++i)tmp[at++]=(char)('0'+digit_buf[i]);
    tmp[at++]='e';tmp[at++]=decimal_exponent<0?'-':'+';
    abs_exp=(unsigned)(decimal_exponent<0?-decimal_exponent:decimal_exponent);
    {char rev[8];unsigned count=0;
     do{rev[count++]=(char)('0'+abs_exp%10);abs_exp/=10;}while(abs_exp);
     while(count<2)rev[count++]='0';
     while(count)tmp[at++]=rev[--count];}
done:
    if(capacity<=at)return 0;
    tmp[at]=0;memcpy(destination,tmp,at+1);return at;
}
size_t cm_ext80_format_general(cm_ext80 v,char *destination,size_t capacity){
    char scientific[48],tmp[60],digits[21];
    const char *p,*exponent_text;
    size_t n;unsigned at=0,used=21,i,places;
    int exponent=0,neg_exp;
    if(!destination||(n=cm_ext80_format_scientific(v,scientific,sizeof(scientific)))==0)return 0;
    p=scientific;if(*p=='-')tmp[at++]=*p++;
    exponent_text=strchr(p,'e');
    if(!exponent_text){
        if(capacity<=n)return 0;
        memcpy(destination,scientific,n+1);return n;
    }
    digits[0]=p[0];memcpy(digits+1,p+2,20);
    while(used>1&&digits[used-1]=='0')--used;
    p=exponent_text+1;neg_exp=*p=='-';++p;
    while(*p){exponent=exponent*10+*p-'0';++p;}
    if(neg_exp)exponent=-exponent;
    if(exponent< -4||exponent>=21){
        tmp[at++]=digits[0];
        if(used>1){tmp[at++]='.';memcpy(tmp+at,digits+1,used-1);at+=used-1;}
        n=strlen(exponent_text);memcpy(tmp+at,exponent_text,n);at+=(unsigned)n;
    }else if(exponent<0){
        tmp[at++]='0';tmp[at++]='.';
        for(i=0;i<(unsigned)(-exponent-1);++i)tmp[at++]='0';
        memcpy(tmp+at,digits,used);at+=used;
    }else{
        places=(unsigned)exponent+1;
        for(i=0;i<places;++i)tmp[at++]=i<used?digits[i]:'0';
        if(used>places){tmp[at++]='.';memcpy(tmp+at,digits+places,used-places);at+=used-places;}
    }
    if(capacity<=at)return 0;
    tmp[at]=0;memcpy(destination,tmp,at+1);return at;
}
