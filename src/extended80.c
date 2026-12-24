/* Portable canonical binary80 value codec. Boost Software License 1.0. */
#include "extended80.h"
#include <limits.h>
#include <stddef.h>
#include <string.h>

#define I80 UINT64_C(0x8000000000000000)
#define Q80 UINT64_C(0x4000000000000000)
#define F80 UINT64_C(0x7fffffffffffffff)
#define E80 UINT16_C(0x7fff)
#define S80 UINT16_C(0x8000)
#define BIAS80 16383
_Static_assert(CHAR_BIT == 8, "CMotive binary80 byte requires 8 bits");

static unsigned exponent80(cm_ext80 v) { return v.sign_exponent & E80; }
static int negative80(cm_ext80 v) { return (v.sign_exponent & S80) != 0; }
static cm_ext80 create(uint64_t significand, unsigned exponent, int negative) {
    cm_ext80 v;
    v.significand=significand;
    v.sign_exponent=(uint16_t)(exponent|(negative?S80:0));
    return v;
}
int cm_ext80_valid(cm_ext80 v) {
    unsigned exp=exponent80(v);
    if ((exp==0 && (v.significand&I80)) || (exp!=0 && !(v.significand&I80))) return 0;
    if (exp==E80 && (v.significand&F80) && !(v.significand&Q80)) return 0;
    return 1;
}
int cm_ext80_decode(const unsigned char wire[16], cm_ext80 *out) {
    cm_ext80 v; unsigned i; uint64_t significand=0;
    if (!wire||!out) return 0;
    for(i=10;i<16;i++) if(wire[i]) return 0;
    for(i=0;i<8;i++) significand|=(uint64_t)wire[i]<<(8*i);
    v.significand=significand;
    v.sign_exponent=(uint16_t)((unsigned)wire[8]|((unsigned)wire[9]<<8));
    if(!cm_ext80_valid(v)) return 0;
    *out=v;return 1;
}
int cm_ext80_encode(cm_ext80 v, unsigned char wire[16]) {
    unsigned i;unsigned char tmp[16]={0};
    if(!wire||!cm_ext80_valid(v)) return 0;
    for(i=0;i<8;i++) tmp[i]=(unsigned char)(v.significand>>(8*i));
    tmp[8]=(unsigned char)v.sign_exponent;tmp[9]=(unsigned char)(v.sign_exponent>>8);
    memcpy(wire,tmp,sizeof(tmp));return 1;
}
int cm_ext80_classify(cm_ext80 v, enum cm_ext80_class *out) {
    unsigned exp=exponent80(v);
    if(!out||!cm_ext80_valid(v))return 0;
    *out=exp==E80?((v.significand&F80)?CM_EXT80_NAN:CM_EXT80_INFINITY):
        exp==0?(v.significand?CM_EXT80_SUBNORMAL:CM_EXT80_ZERO):CM_EXT80_NORMAL;
    return 1;
}
static unsigned highest_bit(uint64_t v) {
    unsigned i=0;
    while(v>>1){v>>=1;++i;}
    return i;
}
cm_ext80 cm_ext80_from_u64(uint64_t v) {
    unsigned bit;
    if(!v)return create(0,0,0);
    bit=highest_bit(v);
    return create(v<<(63-bit),BIAS80+bit,0);
}
cm_ext80 cm_ext80_from_i64(int64_t v) {
    cm_ext80 result=cm_ext80_from_u64(v<0?UINT64_C(0)-(uint64_t)v:(uint64_t)v);
    if(v<0)result.sign_exponent|=S80;
    return result;
}
static cm_ext80 from_ieee(uint64_t bits,unsigned fraction_bits,unsigned exponent_bits,int bias) {
    uint64_t implicit=UINT64_C(1)<<fraction_bits, fraction=bits&(implicit-1);
    unsigned max_exp=(1u<<exponent_bits)-1u, exp=(unsigned)(bits>>fraction_bits)&max_exp;
    int negative=(int)((bits>>(fraction_bits+exponent_bits))&1);
    unsigned bit;
    if(exp==max_exp)
        return create(I80|(fraction?(fraction<<(63-fraction_bits))|Q80:0),E80,negative);
    if(exp)
        return create((fraction|implicit)<<(63-fraction_bits),(unsigned)((int)exp-bias+BIAS80),negative);
    if(!fraction)return create(0,0,negative);
    bit=highest_bit(fraction);
    return create(fraction<<(63-bit),(unsigned)(1-bias-(int)fraction_bits+(int)bit+BIAS80),negative);
}
cm_ext80 cm_ext80_from_binary64(uint64_t bits){return from_ieee(bits,52,11,1023);}
cm_ext80 cm_ext80_from_binary32(uint32_t bits){return from_ieee(bits,23,8,127);}

static int truncated_magnitude(cm_ext80 v,uint64_t *out) {
    int exp=(int)exponent80(v)-BIAS80;
    if(!cm_ext80_valid(v)||exponent80(v)==E80||exp>63)return 0;
    *out=exp<0?0:v.significand>>(63-exp);
    return 1;
}
int cm_ext80_to_u64(cm_ext80 v,uint64_t *out) {
    uint64_t n;
    if(!out||!truncated_magnitude(v,&n)||(negative80(v)&&n))return 0;
    *out=n;return 1;
}
int cm_ext80_to_i64(cm_ext80 v,int64_t *out) {
    uint64_t n;
    if(!out||!truncated_magnitude(v,&n))return 0;
    if(negative80(v)) {
        if(n>I80)return 0;
        *out=n==I80?INT64_MIN:-(int64_t)n;
    }else{
        if(n>(uint64_t)INT64_MAX)return 0;
        *out=(int64_t)n;
    }
    return 1;
}
/* Shift and round a nonnegative 64-bit integer to nearest-even. The shift
 * reaches 64 for half of a minimum target subnormal; never shift by 64. */
static uint64_t round_shift(uint64_t value,unsigned shift) {
    uint64_t quotient, remainder, half;
    if(!shift)return value;
    if(shift>64)return 0;
    if(shift==64)return value>I80?1:0;
    quotient=value>>shift;
    half=UINT64_C(1)<<(shift-1);
    remainder=value&((UINT64_C(1)<<shift)-1);
    return quotient+(remainder>half||(remainder==half&&(quotient&1)));
}
static int to_ieee(cm_ext80 v,unsigned fraction_bits,unsigned exponent_bits,int bias,uint64_t *out) {
    unsigned max_exp=(1u<<exponent_bits)-1u;
    uint64_t sign=(uint64_t)negative80(v)<<(fraction_bits+exponent_bits);
    uint64_t implicit=UINT64_C(1)<<fraction_bits, inf=(uint64_t)max_exp<<fraction_bits;
    uint64_t mant, result;
    int exp=(int)exponent80(v)-BIAS80;
    unsigned tail=63-fraction_bits;
    if(!out||!cm_ext80_valid(v))return 0;
    if(exponent80(v)==E80){
        result=inf;
        if(v.significand&F80)result|=((v.significand&F80)>>tail)|(implicit>>1);
    }else if(!v.significand){
        result=0;
    }else if(exp>bias || (exp==bias&&v.significand>((implicit*2-1)<<tail))){
        result=inf;
    }else if(exp>=1-bias){
        mant=round_shift(v.significand,tail);
        if(mant==implicit*2){mant>>=1;++exp;}
        result=((uint64_t)(exp+bias)<<fraction_bits)|(mant&(implicit-1));
    }else{
        int shift=(int)tail+(1-bias)-exp;
        result=round_shift(v.significand,(unsigned)shift);
        /* Rounded subnormal's carry into the implicit bit represents the
         * minimum normal directly in IEEE encoding. */
    }
    *out=sign|result;
    return 1;
}
int cm_ext80_to_binary64(cm_ext80 v,uint64_t *out){return to_ieee(v,52,11,1023,out);}
int cm_ext80_to_binary32(cm_ext80 v,uint32_t *out){
    uint64_t bits;
    if(!out||!to_ieee(v,23,8,127,&bits))return 0;
    *out=(uint32_t)bits;return 1;
}
int cm_ext80_compare(cm_ext80 a,cm_ext80 b,int *out){
    enum cm_ext80_class ca, cb;
    int order;
    if(!out||!cm_ext80_classify(a,&ca)||!cm_ext80_classify(b,&cb))return 0;
    if(ca==CM_EXT80_NAN||cb==CM_EXT80_NAN)order=2;
    else if(ca==CM_EXT80_ZERO&&cb==CM_EXT80_ZERO)order=0;
    else if(negative80(a)!=negative80(b))order=negative80(a)?-1:1;
    else {
        unsigned ea=exponent80(a),eb=exponent80(b);
        order=ea<eb?-1:ea>eb?1:a.significand<b.significand?-1:a.significand>b.significand?1:0;
        if(negative80(a))order=-order;
    }
    *out=order;return 1;
}
int cm_ext80_negate(cm_ext80 v,cm_ext80 *out){
    if(!out||!cm_ext80_valid(v))return 0;
    v.sign_exponent^=S80;*out=v;return 1;
}

/* Two 64-bit words, not a compiler-specific wide integer. In the rounded
 * significand representation the high word is retained, low is guard/round/
 * sticky. Bits discarded by alignment are folded into the low sticky bit. */
typedef struct wide80 { uint64_t hi,lo; } wide80;
static wide80 shift_right_jam(wide80 a,unsigned n) {
    wide80 r;
    if(!n)return a;
    if(n<64){
        r.hi=a.hi>>n;r.lo=(a.hi<<(64-n))|(a.lo>>n);
        r.lo|=(a.lo<<(64-n))!=0;
    }else if(n==64){r.hi=0;r.lo=a.hi|(a.lo!=0);}
    else if(n<128){
        n-=64;r.hi=0;r.lo=(a.hi>>n)|((a.hi<<(64-n))!=0||a.lo!=0);
    }else{r.hi=0;r.lo=(a.hi!=0||a.lo!=0);}
    return r;
}
static wide80 shift_left_one(wide80 a){
    wide80 r={(a.hi<<1)|(a.lo>>63),a.lo<<1};return r;
}
static wide80 wide_add(wide80 a,wide80 b,int *carry){
    wide80 r;uint64_t h;
    r.lo=a.lo+b.lo;h=a.hi+b.hi;
    *carry=h<a.hi;r.hi=h+(r.lo<a.lo);*carry|=r.hi<h;
    return r;
}
static wide80 wide_sub(wide80 a,wide80 b){
    wide80 r={a.hi-b.hi-(a.lo<b.lo),a.lo-b.lo};return r;
}
static wide80 wide_mul(uint64_t a,uint64_t b){
    const uint64_t mask=UINT64_C(0xffffffff);
    uint64_t a0=a&mask,a1=a>>32,b0=b&mask,b1=b>>32;
    uint64_t w0=a0*b0,t=a1*b0+(w0>>32),w1=t&mask,w2=t>>32;
    wide80 r;
    w1+=a0*b1;
    r.hi=a1*b1+w2+(w1>>32);r.lo=(w1<<32)|(w0&mask);return r;
}
static int effective_exp(cm_ext80 v){
    return exponent80(v)?(int)exponent80(v)-BIAS80:1-BIAS80;
}
static int is_nan80(cm_ext80 v){return exponent80(v)==E80&&(v.significand&F80);}
static int is_inf80(cm_ext80 v){return exponent80(v)==E80&&v.significand==I80;}
static cm_ext80 infinity80(int neg){return create(I80,E80,neg);}
static cm_ext80 invalid_nan80(void){return create(I80|Q80,E80,0);}
static cm_ext80 normalize_round(wide80 v,int exp,int neg,unsigned *flags){
    const int min_exp=1-BIAS80;
    unsigned field;
    if(!v.hi&&!v.lo)return create(0,0,neg);
    while(!(v.hi&I80)&&exp>min_exp){v=shift_left_one(v);--exp;}
    if(exp<min_exp){v=shift_right_jam(v,(unsigned)(min_exp-exp));exp=min_exp;}
    if(v.lo&&flags)*flags|=CM_EXT80_INEXACT;
    if(v.lo>I80||(v.lo==I80&&(v.hi&1))){
        if(++v.hi==0){v.hi=I80;++exp;}
    }
    if(exp>BIAS80){
        if(flags)*flags|=CM_EXT80_OVERFLOW|CM_EXT80_INEXACT;
        return infinity80(neg);
    }
    field=v.hi&I80?(unsigned)(exp+BIAS80):0;
    if(!field&&flags&&(*flags&CM_EXT80_INEXACT))*flags|=CM_EXT80_UNDERFLOW;
    if(!v.hi)return create(0,0,neg);
    return create(v.hi,field,neg);
}
static int add_impl(cm_ext80 a,cm_ext80 b,cm_ext80 *out,unsigned *flags){
    wide80 x,y,z;int exp,be,neg,carry=0;
    if(!out||!cm_ext80_valid(a)||!cm_ext80_valid(b))return 0;
    if(is_nan80(a)){*out=a;return 1;}
    if(is_nan80(b)){*out=b;return 1;}
    if(is_inf80(a)||is_inf80(b)){
        *out=is_inf80(a)&&is_inf80(b)&&negative80(a)!=negative80(b)?invalid_nan80():is_inf80(a)?a:b;
        return 1;
    }
    if(!a.significand&&!b.significand){*out=create(0,0,negative80(a)&&negative80(b));return 1;}
    if(!a.significand){*out=b;return 1;}
    if(!b.significand){*out=a;return 1;}
    exp=effective_exp(a);be=effective_exp(b);
    if(exp<be||(exp==be&&a.significand<b.significand)){
        cm_ext80 t=a;int te=exp;a=b;b=t;exp=be;be=te;
    }
    neg=negative80(a);x=(wide80){a.significand,0};
    y=shift_right_jam((wide80){b.significand,0},(unsigned)(exp-be));
    if(neg==negative80(b)){
        z=wide_add(x,y,&carry);
        if(carry){
            z.lo=(z.lo>>1)|(z.hi<<63)|(z.lo&1);
            z.hi=(z.hi>>1)|I80;++exp;
        }
    }else{
        z=wide_sub(x,y);
        if(!z.hi&&!z.lo){*out=create(0,0,0);return 1;}
    }
    *out=normalize_round(z,exp,neg,flags);return 1;
}
static int sub_impl(cm_ext80 a,cm_ext80 b,cm_ext80 *out,unsigned *flags){
    if(!cm_ext80_valid(b))return 0;
    b.sign_exponent^=S80;
    return add_impl(a,b,out,flags);
}
static int mul_impl(cm_ext80 a,cm_ext80 b,cm_ext80 *out,unsigned *flags){
    int neg;
    if(!out||!cm_ext80_valid(a)||!cm_ext80_valid(b))return 0;
    if(is_nan80(a)){*out=a;return 1;}
    if(is_nan80(b)){*out=b;return 1;}
    neg=negative80(a)!=negative80(b);
    if(is_inf80(a)||is_inf80(b)){
        *out=(!a.significand||!b.significand)?invalid_nan80():infinity80(neg);
        return 1;
    }
    if(!a.significand||!b.significand){*out=create(0,0,neg);return 1;}
    *out=normalize_round(wide_mul(a.significand,b.significand),effective_exp(a)+effective_exp(b)+1,neg,flags);
    return 1;
}
/* Generate another quotient bit with a 65-bit conceptual doubled
 * remainder, using a single carry bit and defined unsigned subtraction. */
static unsigned quotient_bit(uint64_t *rem,uint64_t divisor){
    uint64_t v=*rem;
    unsigned carry=(unsigned)(v>>63);
    v<<=1;
    if(carry||v>=divisor){*rem=v-divisor;return 1;}
    *rem=v;return 0;
}
static int div_impl(cm_ext80 a,cm_ext80 b,cm_ext80 *out,unsigned *flags){
    uint64_t numerator,divisor,remainder;
    wide80 result={I80,0};int n,exp,be,neg;
    if(!out||!cm_ext80_valid(a)||!cm_ext80_valid(b)||!b.significand)return 0;
    if(is_nan80(a)){*out=a;return 1;}
    if(is_nan80(b)){*out=b;return 1;}
    neg=negative80(a)!=negative80(b);
    if(is_inf80(a)){*out=is_inf80(b)?invalid_nan80():infinity80(neg);return 1;}
    if(!a.significand||is_inf80(b)){*out=create(0,0,neg);return 1;}
    numerator=a.significand;divisor=b.significand;
    exp=effective_exp(a);be=effective_exp(b);
    while(!(numerator&I80)){numerator<<=1;--exp;}
    while(!(divisor&I80)){divisor<<=1;--be;}
    exp-=be;
    if(numerator>=divisor)remainder=numerator-divisor;
    else {--exp;remainder=numerator-(divisor-numerator);}
    for(n=62;n>=0;--n)result.hi|=(uint64_t)quotient_bit(&remainder,divisor)<<n;
    for(n=63;n>=0;--n)result.lo|=(uint64_t)quotient_bit(&remainder,divisor)<<n;
    if(remainder)result.lo|=1;
    *out=normalize_round(result,exp,neg,flags);return 1;
}

/* Scaling uses exact binary exponent adjustment, with a single nearest-even
 * rounding at the subnormal boundary. Use int64_t for hostile int32 exponents. */
static int scalbn_impl(cm_ext80 v,int32_t n,cm_ext80 *out,unsigned *flags) {
    int64_t exp;
    if(!out||!cm_ext80_valid(v))return 0;
    if(!v.significand||exponent80(v)==E80){*out=v;return 1;}
    exp=(int64_t)effective_exp(v)+n;
    while(!(v.significand&I80)){v.significand<<=1;--exp;}
    if(exp>BIAS80){if(flags)*flags|=CM_EXT80_OVERFLOW|CM_EXT80_INEXACT;*out=infinity80(negative80(v));return 1;}
    if(exp<1-BIAS80-64){if(flags)*flags|=CM_EXT80_UNDERFLOW|CM_EXT80_INEXACT;*out=create(0,0,negative80(v));return 1;}
    *out=normalize_round((wide80){v.significand,0},(int)exp,negative80(v),flags);return 1;
}

/* Fused multiply-add: retain the exact 128-bit product, and a third 64-bit
 * word for alignment, cancellation and sticky bits. Only the final result
 * is rounded, even when the exact product alone would overflow/underflow.
 * Terms are normalized before alignment and compared without native FP. */
typedef struct wide192 { uint64_t hi,mid,lo; } wide192;
static int w192_empty(wide192 a){return !(a.hi||a.mid||a.lo);}
static int w192_compare(wide192 a,wide192 b) {
    if(a.hi!=b.hi)return a.hi>b.hi?1:-1;
    if(a.mid!=b.mid)return a.mid>b.mid?1:-1;
    return a.lo>b.lo?1:a.lo<b.lo?-1:0;
}
static wide192 w192_right(wide192 a,unsigned n) {
    wide192 r={0,0,0};
    if(!n)return a;
    if(n<64){
        r.hi=a.hi>>n;r.mid=(a.hi<<(64-n))|(a.mid>>n);
        r.lo=(a.mid<<(64-n))|(a.lo>>n);r.lo|=(a.lo<<(64-n))!=0;
    }else if(n==64){r.mid=a.hi;r.lo=a.mid|(a.lo!=0);}
    else if(n<128){
        n-=64;r.mid=a.hi>>n;r.lo=(a.hi<<(64-n))|(a.mid>>n);
        r.lo|=((a.mid<<(64-n))!=0||a.lo!=0);
    }else if(n==128){r.lo=a.hi|(a.mid!=0||a.lo!=0);}
    else if(n<192){
        n-=128;r.lo=(a.hi>>n)|((a.hi<<(64-n))!=0||a.mid!=0||a.lo!=0);
    }else r.lo=!w192_empty(a);
    return r;
}
static wide192 w192_left_one(wide192 a) {
    wide192 r={(a.hi<<1)|(a.mid>>63),(a.mid<<1)|(a.lo>>63),a.lo<<1};return r;
}
static wide192 w192_add(wide192 a,wide192 b,int *carry) {
    wide192 r;uint64_t mid,high;int q;
    r.lo=a.lo+b.lo;mid=a.mid+b.mid;r.mid=mid+(r.lo<a.lo);
    q=mid<a.mid||r.mid<mid;
    high=a.hi+b.hi;r.hi=high+(unsigned)q;
    *carry=high<a.hi||r.hi<high;return r;
}
static wide192 w192_sub(wide192 a,wide192 b) {
    wide192 r;uint64_t mid,borrow;
    r.lo=a.lo-b.lo;borrow=a.lo<b.lo;mid=a.mid-b.mid;
    r.mid=mid-borrow;borrow=a.mid<b.mid||r.mid>mid;
    r.hi=a.hi-b.hi-borrow;return r;
}
static int fma_impl(cm_ext80 a,cm_ext80 b,cm_ext80 c,cm_ext80 *out,unsigned *flags) {
    wide80 product;wide192 x,y,z;int exp,ce,negative,cn,carry=0;
    if(!out||!cm_ext80_valid(a)||!cm_ext80_valid(b)||!cm_ext80_valid(c))return 0;
    if(is_nan80(a)){*out=a;return 1;}
    if(is_nan80(b)){*out=b;return 1;}
    if(is_nan80(c)){*out=c;return 1;}
    negative=negative80(a)!=negative80(b);cn=negative80(c);
    if(is_inf80(a)||is_inf80(b)){
        *out=(!a.significand||!b.significand||(is_inf80(c)&&negative!=cn))?
            invalid_nan80():infinity80(negative);return 1;
    }
    if(is_inf80(c)){*out=c;return 1;}
    if(!a.significand||!b.significand){
        *out=c.significand?c:create(0,0,negative&&cn);return 1;
    }
    product=wide_mul(a.significand,b.significand);
    exp=effective_exp(a)+effective_exp(b)+1;
    while(!(product.hi&I80)){product=shift_left_one(product);--exp;}
    if(!c.significand){*out=normalize_round(product,exp,negative,flags);return 1;}
    x=(wide192){product.hi,product.lo,0};y=(wide192){c.significand,0,0};
    ce=effective_exp(c);
    while(!(y.hi&I80)){y=w192_left_one(y);--ce;}
    if(exp<ce||(exp==ce&&w192_compare(x,y)<0)){
        wide192 t=x;int te=exp,tn=negative;x=y;y=t;exp=ce;ce=te;negative=cn;cn=tn;
    }
    y=w192_right(y,(unsigned)(exp-ce));
    if(negative==cn){
        z=w192_add(x,y,&carry);
        if(carry){z=w192_right(z,1);z.hi|=I80;++exp;}
    }else{
        z=w192_sub(x,y);
        if(w192_empty(z)){*out=create(0,0,0);return 1;}
    }
    /* Normalize full precision before jamming bottom word: cancellation
     * may expose bits from the exact product's low word. */
    while(!(z.hi&I80)){z=w192_left_one(z);--exp;}
    *out=normalize_round((wide80){z.hi,z.mid|(z.lo!=0)},exp,negative,flags);return 1;
}

/* Explicit rounding modes keep behavior independent of the host's native
 * long-double representation; nearest-even is CMotive's default rounding. */
int cm_ext80_round_integral(cm_ext80 v,enum cm_ext80_round_mode mode,cm_ext80 *out) {
    int exp,negative,increment=0;uint64_t step,mask,discard,retained;
    if(!out||!cm_ext80_valid(v)||mode<CM_EXT80_TRUNCATE||mode>CM_EXT80_NEAREST_EVEN)return 0;
    if(!v.significand||exponent80(v)==E80){*out=v;return 1;}
    exp=effective_exp(v);negative=negative80(v);
    if(exp>=63){*out=v;return 1;}
    if(exp<0){
        if(mode==CM_EXT80_FLOOR)increment=negative;
        else if(mode==CM_EXT80_CEIL)increment=!negative;
        else if(mode==CM_EXT80_HALF_AWAY)increment=exp==-1;
        else if(mode==CM_EXT80_NEAREST_EVEN)increment=exp==-1&&v.significand>I80;
        *out=increment?create(I80,BIAS80,negative):create(0,0,negative);return 1;
    }
    step=UINT64_C(1)<<(63-exp);mask=step-1;discard=v.significand&mask;retained=v.significand&~mask;
    if(!discard){*out=v;return 1;}
    if(mode==CM_EXT80_FLOOR)increment=negative;
    else if(mode==CM_EXT80_CEIL)increment=!negative;
    else if(mode==CM_EXT80_HALF_AWAY)increment=discard>=step/2;
    else if(mode==CM_EXT80_NEAREST_EVEN)increment=discard>step/2||(discard==step/2&&(retained&step));
    if(increment&&!(retained+=step)){retained=I80;++exp;}
    *out=create(retained,(unsigned)(exp+BIAS80),negative);return 1;
}
int cm_ext80_abs(cm_ext80 v,cm_ext80 *out) {
    if(!out||!cm_ext80_valid(v))return 0;
    v.sign_exponent&=E80;*out=v;return 1;
}
int cm_ext80_copysign(cm_ext80 v,cm_ext80 sign,cm_ext80 *out) {
    if(!out||!cm_ext80_valid(v)||!cm_ext80_valid(sign))return 0;
    v.sign_exponent=(uint16_t)((v.sign_exponent&E80)|(sign.sign_exponent&S80));*out=v;return 1;
}
int cm_ext80_nextafter(cm_ext80 a,cm_ext80 b,cm_ext80 *out) {
    int order,negative,increase;unsigned exp;uint64_t s;
    if(!out||!cm_ext80_compare(a,b,&order))return 0;
    if(order==2){*out=is_nan80(a)?a:b;return 1;}
    if(order==0){*out=b;return 1;}
    if(!a.significand){*out=create(1,0,order>0);return 1;}
    negative=negative80(a);exp=exponent80(a);s=a.significand;
    increase=negative?order>0:order<0;
    if(increase){
        if(exp==0){if(++s==I80)exp=1;}
        else if(++s==0){s=I80;++exp;}
    }else{
        if(exp==E80){s=UINT64_MAX;exp=E80-1;}
        else if(exp==0)--s;
        else if(s==I80){--exp;s=exp?UINT64_MAX:I80-1;}
        else --s;
    }
    *out=create(s,exp,negative);return 1;
}
static int choose_extreme(cm_ext80 a,cm_ext80 b,int minimum,cm_ext80 *out){
    int order;
    if(!out||!cm_ext80_compare(a,b,&order))return 0;
    if(order==2){*out=is_nan80(a)&&!is_nan80(b)?b:a;return 1;}
    if(order==0){
        if(!a.significand&&!b.significand)*out=create(0,0,minimum?(negative80(a)||negative80(b)):(negative80(a)&&negative80(b)));
        else *out=a;
    }else *out=(minimum?order<0:order>0)?a:b;
    return 1;
}
int cm_ext80_fmin(cm_ext80 a,cm_ext80 b,cm_ext80 *out){return choose_extreme(a,b,1,out);}
int cm_ext80_fmax(cm_ext80 a,cm_ext80 b,cm_ext80 *out){return choose_extreme(a,b,0,out);}
int cm_ext80_fdim(cm_ext80 a,cm_ext80 b,cm_ext80 *out){
    int order;
    if(!out||!cm_ext80_compare(a,b,&order))return 0;
    if(order==2){*out=is_nan80(a)?a:b;return 1;}
    if(order<=0){*out=create(0,0,0);return 1;}
    return cm_ext80_sub(a,b,out);
}
int cm_ext80_logb(cm_ext80 v,cm_ext80 *out){
    int exponent;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)){*out=v;return 1;}
    if(is_inf80(v)){*out=infinity80(0);return 1;}
    if(!v.significand){*out=infinity80(1);return 1;}
    exponent=effective_exp(v)-(63-(int)highest_bit(v.significand));
    *out=cm_ext80_from_i64(exponent);return 1;
}

/* Binary80 square root without native arithmetic. The exact 128-bit
 * radicand is formed from a normalized significand, then tested against
 * each root bit using the existing exact integer multiplier. Nearest-even
 * ties cannot occur for a nonzero integer radicand between two squares. */
static int wide_cmp(wide80 a,wide80 b){
    return a.hi>b.hi?1:a.hi<b.hi?-1:a.lo>b.lo?1:a.lo<b.lo?-1:0;
}
static int sqrt_impl(cm_ext80 v,cm_ext80 *out,unsigned *flags){
    wide80 radicand,remainder;uint64_t root=0,candidate,s;int exponent,half,parity,i;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)||!v.significand){*out=v;return 1;}
    if(negative80(v)){*out=invalid_nan80();return 1;}
    if(is_inf80(v)){*out=v;return 1;}
    exponent=effective_exp(v);s=v.significand;
    while(!(s&I80)){s<<=1;--exponent;}
    half=exponent/2;if(exponent<0&&exponent%2)--half;
    parity=exponent-2*half;
    radicand=parity?(wide80){s,0}:(wide80){s>>1,s<<63};
    for(i=63;i>=0;--i){
        candidate=root|(UINT64_C(1)<<i);
        if(wide_cmp(wide_mul(candidate,candidate),radicand)<=0)root=candidate;
    }
    remainder=wide_sub(radicand,wide_mul(root,root));
    if(flags&&(remainder.hi||remainder.lo))*flags|=CM_EXT80_INEXACT;
    if(remainder.hi||remainder.lo>root){
        if(++root==0){root=I80;++half;}
    }
    *out=create(root,(unsigned)(half+BIAS80),0);return 1;
}
/* The quotient never needs to be represented: obtain its least-significant
 * bit while doing exact modular doubling. This also permits the IEEE
 * nearest-even remainder operation without double rounding or overflow. */
static int binary_remainder(cm_ext80 a,cm_ext80 b,int nearest,cm_ext80 *out){
    uint64_t as,bs,rem;int ae,be,delta,negative,odd=0;
    if(!out||!cm_ext80_valid(a)||!cm_ext80_valid(b))return 0;
    if(is_nan80(a)){*out=a;return 1;}if(is_nan80(b)){*out=b;return 1;}
    if(is_inf80(a)||!b.significand){*out=invalid_nan80();return 1;}
    if(!a.significand||is_inf80(b)){*out=a;return 1;}
    negative=negative80(a);as=a.significand;bs=b.significand;
    ae=effective_exp(a);be=effective_exp(b);
    while(!(as&I80)){as<<=1;--ae;}while(!(bs&I80)){bs<<=1;--be;}
    delta=ae-be;
    if(delta<0){
        if(nearest&&delta==-1&&as>bs){
            /* |a| > |b|/2: nearest quotient is one. Difference is exact. */
            a.sign_exponent&=E80;b.sign_exponent&=E80;
            if(!cm_ext80_sub(b,a,out))return 0;
            if(!negative)out->sign_exponent|=S80;
        }else *out=a;
        return 1;
    }
    rem=as;
    if(rem>=bs){rem-=bs;odd=1;}
    while(delta--){
        unsigned carry=(unsigned)(rem>>63);
        rem<<=1;odd=carry||rem>=bs;if(odd)rem-=bs;
    }
    if(nearest&&rem&&(rem>bs-rem||(rem==bs-rem&&odd))){rem=bs-rem;negative=!negative;}
    *out=normalize_round((wide80){rem,0},be,negative,NULL);return 1;
}
int cm_ext80_fmod(cm_ext80 a,cm_ext80 b,cm_ext80 *out){return binary_remainder(a,b,0,out);}
int cm_ext80_remainder(cm_ext80 a,cm_ext80 b,cm_ext80 *out){return binary_remainder(a,b,1,out);}

int cm_ext80_add(cm_ext80 a,cm_ext80 b,cm_ext80 *out){return add_impl(a,b,out,NULL);}
int cm_ext80_sub(cm_ext80 a,cm_ext80 b,cm_ext80 *out){return sub_impl(a,b,out,NULL);}
int cm_ext80_mul(cm_ext80 a,cm_ext80 b,cm_ext80 *out){return mul_impl(a,b,out,NULL);}
int cm_ext80_div(cm_ext80 a,cm_ext80 b,cm_ext80 *out){return div_impl(a,b,out,NULL);}
int cm_ext80_scalbn(cm_ext80 v,int32_t n,cm_ext80 *out){return scalbn_impl(v,n,out,NULL);}
int cm_ext80_fma(cm_ext80 a,cm_ext80 b,cm_ext80 c,cm_ext80 *out){return fma_impl(a,b,c,out,NULL);}
int cm_ext80_sqrt(cm_ext80 v,cm_ext80 *out){return sqrt_impl(v,out,NULL);}
/* Exact integer cube-root rounding. With s a normalized 64-bit
 * significand and e=3q+r, cube the target significand to solve
 * root^3 = s * 2^(126+r). All intermediates fit in three 64-bit words.
 * Compare 8*(radicand-root^3) to 12*root^2+6*root+1, avoiding both
 * double rounding and a native floating-point dependency. */
static wide192 cube64(uint64_t v){
    wide80 square=wide_mul(v,v),lo=wide_mul(square.lo,v),hi=wide_mul(square.hi,v);
    uint64_t mid=hi.lo+lo.hi;
    return (wide192){hi.hi+(mid<hi.lo),mid,lo.lo};
}
static wide192 w192_lshift(wide192 a,unsigned n){while(n--)a=w192_left_one(a);return a;}

/* Correctly rounded hypot, using exact squared significands. Work in units
 * of 1/4 of the squared output ULP at the larger operand's effective
 * exponent. With d = ea-eb >= 0 the exact scaled radicand is
 * 4*a_sig^2 + (4*b_sig^2)*2^(-2*d). Its integer floor fits in 131 bits.
 * A separate sticky bit preserves whether that floor is exact; unlike a
 * jammed integer it cannot change the square or midpoint comparisons.
 * When the sum crosses 2^128, double the output unit before rounding.
 * No native floating arithmetic, intermediate overflow or double rounding.
 */
static wide192 w192_floor_right(wide192 v,unsigned n,int *sticky){
    *sticky=0;
    if(n>=192){*sticky=!w192_empty(v);return (wide192){0,0,0};}
    while(n--){
        *sticky|=(int)(v.lo&1);
        v=(wide192){v.hi>>1,(v.mid>>1)|(v.hi<<63),(v.lo>>1)|(v.mid<<63)};
    }
    return v;
}
static wide192 w192_square_scaled(uint64_t v,unsigned shift){
    wide80 sq=wide_mul(v,v);
    return w192_lshift((wide192){0,sq.hi,sq.lo},shift);
}
static int hypot_impl(cm_ext80 a,cm_ext80 b,cm_ext80 *out,unsigned *flags){
    int ea,eb,sticky,carry,i,order,inexact;unsigned shift,field;
    wide192 sum,tail,floor_square,threshold;
    uint64_t root=0,candidate;
    if(!out||!cm_ext80_valid(a)||!cm_ext80_valid(b))return 0;
    /* C hypot: infinity takes precedence over a quiet NaN. */
    if(is_inf80(a)||is_inf80(b)){*out=infinity80(0);return 1;}
    if(is_nan80(a)){*out=a;return 1;}
    if(is_nan80(b)){*out=b;return 1;}
    if(!a.significand||!b.significand){
        cm_ext80 v=a.significand?a:b;v.sign_exponent&=E80;*out=v;return 1;
    }
    ea=effective_exp(a);eb=effective_exp(b);
    if(ea<eb){cm_ext80 tmp=a;a=b;b=tmp;i=ea;ea=eb;eb=i;}
    sum=w192_square_scaled(a.significand,2);
    tail=w192_floor_right(w192_square_scaled(b.significand,2),(unsigned)(2*(ea-eb)),&sticky);
    sum=w192_add(sum,tail,&carry);
    /* 4*2^128 is bit 130; no sum can reach bit 131. */
    shift=2;
    if(sum.hi>=4){++ea;shift=4;}
    for(i=63;i>=0;--i){
        candidate=root|(UINT64_C(1)<<i);
        if(w192_compare(w192_square_scaled(candidate,shift),sum)<=0)root=candidate;
    }
    floor_square=w192_square_scaled(root,shift);
    inexact=sticky||w192_compare(sum,floor_square)!=0;
    if(inexact){
        if(flags)*flags|=CM_EXT80_INEXACT;
        /* Scaled square of midpoint (root+1/2):
         * floor_square + root * 2^shift + 2^(shift-2). */
        threshold=w192_add(floor_square,w192_lshift((wide192){0,0,root},shift),&carry);
        threshold=w192_add(threshold,(wide192){0,0,UINT64_C(1)<<(shift-2)},&carry);
        order=w192_compare(sum,threshold);
        if(order>0||(order==0&&(sticky||(root&1)))){
            if(++root==0){root=I80;++ea;}
        }
    }
    if(ea>BIAS80){
        if(flags)*flags|=CM_EXT80_OVERFLOW|CM_EXT80_INEXACT;
        *out=infinity80(0);return 1;
    }
    field=(root&I80)?(unsigned)(ea+BIAS80):0;
    if(!field&&inexact&&flags)*flags|=CM_EXT80_UNDERFLOW;
    *out=create(root,field,0);return 1;
}
int cm_ext80_hypot(cm_ext80 a,cm_ext80 b,cm_ext80 *out){return hypot_impl(a,b,out,NULL);}

static int cbrt_impl(cm_ext80 v,cm_ext80 *out,unsigned *flags){
    uint64_t s,root=0,candidate;int e,q,r,i,carry;
    wide192 radicand,rem,square,base,threshold;wide80 sq;
    if(!out||!cm_ext80_valid(v))return 0;
    if(!v.significand||exponent80(v)==E80){*out=v;return 1;}
    s=v.significand;e=effective_exp(v);
    while(!(s&I80)){s<<=1;--e;}
    q=e/3;if(e<0&&e%3)--q;r=e-3*q;
    radicand=r==2?(wide192){s,0,0}:r==1?(wide192){s>>1,s<<63,0}:(wide192){s>>2,s<<62,0};
    for(i=63;i>=0;--i){
        candidate=root|(UINT64_C(1)<<i);
        if(w192_compare(cube64(candidate),radicand)<=0)root=candidate;
    }
    rem=w192_sub(radicand,cube64(root));
    if(!w192_empty(rem)){
        if(flags)*flags|=CM_EXT80_INEXACT;
        sq=wide_mul(root,root);square=(wide192){0,sq.hi,sq.lo};base=(wide192){0,0,root};
        threshold=w192_add(w192_lshift(square,3),w192_lshift(square,2),&carry);
        threshold=w192_add(threshold,w192_lshift(base,2),&carry);
        threshold=w192_add(threshold,w192_lshift(base,1),&carry);
        threshold=w192_add(threshold,(wide192){0,0,1},&carry);
        /* Equality impossible: the threshold is odd, remainder*8 is even. */
        if(w192_compare(w192_lshift(rem,3),threshold)>0&&++root==0){root=I80;++q;}
    }
    *out=create(root,(unsigned)(q+BIAS80),negative80(v));return 1;
}
int cm_ext80_cbrt(cm_ext80 v,cm_ext80 *out){return cbrt_impl(v,out,NULL);}
/* Exact restricted transcendental domains; other finite arguments fail
 * explicitly until general correctly rounded implementations are available. */
static int integer_exp2(cm_ext80 v,cm_ext80 *out,unsigned *flags){
    cm_ext80 integral;int order;int64_t n;int32_t scale;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)){*out=v;return 1;}
    if(is_inf80(v)){*out=negative80(v)?create(0,0,0):v;return 1;}
    if(!cm_ext80_round_integral(v,CM_EXT80_TRUNCATE,&integral)||
       !cm_ext80_compare(v,integral,&order)||order!=0)return 0;
    if(!cm_ext80_to_i64(v,&n))scale=negative80(v)?INT32_MIN:INT32_MAX;
    else scale=n<INT32_MIN?INT32_MIN:n>INT32_MAX?INT32_MAX:(int32_t)n;
    return scalbn_impl(create(I80,BIAS80,0),scale,out,flags);
}
static int power_log2(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)){*out=v;return 1;}
    if(!v.significand){*out=infinity80(1);st->exceptions=CM_EXT80_DIVBYZERO;st->error=CM_EXT80_ERROR_RANGE;return 1;}
    if(negative80(v)){*out=invalid_nan80();st->exceptions=CM_EXT80_INVALID;st->error=CM_EXT80_ERROR_DOMAIN;return 1;}
    if(is_inf80(v)){*out=v;return 1;}
    if(v.significand&(v.significand-1))return 0;
    return cm_ext80_logb(v,out);
}

/* The status contract is independent of libc and fenv. Validate only the
 * operands used by the selected operation; commit output/status together. */
int cm_ext80_execute(enum cm_ext80_operation op,cm_ext80 a,cm_ext80 b,cm_ext80 c,int32_t n,cm_ext80 *out,cm_ext80_status *status){
    cm_ext80 z;cm_ext80_status st={0,CM_EXT80_ERROR_NONE};int ok=0,order=0;
    if(!out||!status)return 0;
    switch(op){
    case CM_EXT80_ADD:ok=add_impl(a,b,&z,&st.exceptions);break;
    case CM_EXT80_SUB:ok=sub_impl(a,b,&z,&st.exceptions);break;
    case CM_EXT80_MUL:ok=mul_impl(a,b,&z,&st.exceptions);break;
    case CM_EXT80_DIV:ok=div_impl(a,b,&z,&st.exceptions);break;
    case CM_EXT80_SCALE:ok=scalbn_impl(a,n,&z,&st.exceptions);break;
    case CM_EXT80_FMA:ok=fma_impl(a,b,c,&z,&st.exceptions);break;
    case CM_EXT80_SQRT:ok=sqrt_impl(a,&z,&st.exceptions);break;
    case CM_EXT80_CBRT:ok=cbrt_impl(a,&z,&st.exceptions);break;
    case CM_EXT80_HYPOT:ok=hypot_impl(a,b,&z,&st.exceptions);break;
    case CM_EXT80_EXP2_INTEGER:ok=integer_exp2(a,&z,&st.exceptions);break;
    case CM_EXT80_LOG2_POWER:ok=power_log2(a,&z,&st);break;
    case CM_EXT80_FMOD:ok=cm_ext80_fmod(a,b,&z);break;
    case CM_EXT80_REMAINDER:ok=cm_ext80_remainder(a,b,&z);break;
    case CM_EXT80_CEILING:ok=cm_ext80_round_integral(a,CM_EXT80_CEIL,&z);break;
    case CM_EXT80_FLOORING:ok=cm_ext80_round_integral(a,CM_EXT80_FLOOR,&z);break;
    case CM_EXT80_TRUNC:ok=cm_ext80_round_integral(a,CM_EXT80_TRUNCATE,&z);break;
    case CM_EXT80_ROUND:ok=cm_ext80_round_integral(a,CM_EXT80_HALF_AWAY,&z);break;
    case CM_EXT80_NEARBYINT:case CM_EXT80_RINT:
        ok=cm_ext80_round_integral(a,CM_EXT80_NEAREST_EVEN,&z);
        if(ok&&op==CM_EXT80_RINT&&cm_ext80_compare(a,z,&order)&&order!=0&&order!=2)st.exceptions|=CM_EXT80_INEXACT;
        break;
    case CM_EXT80_ABS:ok=cm_ext80_abs(a,&z);break;
    case CM_EXT80_COPYSIGN:ok=cm_ext80_copysign(a,b,&z);break;
    case CM_EXT80_FMIN:ok=cm_ext80_fmin(a,b,&z);break;
    case CM_EXT80_FMAX:ok=cm_ext80_fmax(a,b,&z);break;
    case CM_EXT80_FDIM:
        if(cm_ext80_compare(a,b,&order)){
            if(order==1)ok=sub_impl(a,b,&z,&st.exceptions);
            else ok=cm_ext80_fdim(a,b,&z);
        }break;
    case CM_EXT80_NEXTAFTER:
        ok=cm_ext80_nextafter(a,b,&z);
        if(ok&&cm_ext80_compare(a,b,&order)&&order!=0&&order!=2){
            if(is_inf80(z)&&!is_inf80(a))st.exceptions|=CM_EXT80_OVERFLOW|CM_EXT80_INEXACT;
            else if(exponent80(z)==0)st.exceptions|=CM_EXT80_UNDERFLOW|CM_EXT80_INEXACT;
        }break;
    case CM_EXT80_LOGB:
        ok=cm_ext80_logb(a,&z);
        if(ok&&!a.significand)st.exceptions|=CM_EXT80_DIVBYZERO;
        break;
    default:return 0;
    }
    if(!ok)return 0;
    /* Quiet input NaNs do not signal. A newly generated NaN in one of
     * these operations indicates an invalid arithmetic/domain operation. */
    if(is_nan80(z)&&!is_nan80(a)){
        if(op==CM_EXT80_SQRT)st.exceptions|=CM_EXT80_INVALID;
        else if((op==CM_EXT80_ADD||op==CM_EXT80_SUB||op==CM_EXT80_MUL||op==CM_EXT80_DIV||
                 op==CM_EXT80_FMOD||op==CM_EXT80_REMAINDER||op==CM_EXT80_FMA)&&
                !is_nan80(b)&&(op!=CM_EXT80_FMA||!is_nan80(c)))st.exceptions|=CM_EXT80_INVALID;
    }
    if((st.exceptions&CM_EXT80_INVALID)&&(op==CM_EXT80_SQRT||op==CM_EXT80_FMOD||op==CM_EXT80_REMAINDER))
        st.error=CM_EXT80_ERROR_DOMAIN;
    if((st.exceptions&CM_EXT80_OVERFLOW)&&(op==CM_EXT80_SCALE||op==CM_EXT80_EXP2_INTEGER||op==CM_EXT80_NEXTAFTER||op==CM_EXT80_FDIM||op==CM_EXT80_HYPOT))
        st.error=CM_EXT80_ERROR_RANGE;
    if((st.exceptions&CM_EXT80_UNDERFLOW)&&
       (((op==CM_EXT80_SCALE||op==CM_EXT80_EXP2_INTEGER)&&!z.significand)||(op==CM_EXT80_NEXTAFTER&&a.significand)||op==CM_EXT80_HYPOT))
        st.error=CM_EXT80_ERROR_RANGE;
    *out=z;*status=st;return 1;
}
