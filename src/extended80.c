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

/* Portable log2: a certified interval for normalized m in [1,2).
 * Squaring and (when >=2) halving emits one exact binary log bit.
 * Endpoints are fixed-point integers, rounded outward at every step.
 * If a threshold cannot be separated, or final RNE endpoints differ,
 * double precision and restart. No guessed or host-libm value is returned.
 * For non-powers of two log2 of a positive dyadic is irrational:
 * a rational log2 would imply a rational power of two that is dyadic
 * only for an integer exponent, so a successful non-power is inexact.
 * The bounded implementation fails closed on an unresolved interval. */
#define L2_MAX_FRACTION 1024u
#define L2_MAX_LIMBS ((2u*L2_MAX_FRACTION+64u)/32u+1u)
static void l2_square(const uint32_t *a,unsigned n,uint32_t *p){
    unsigned i,j;
    memset(p,0,2u*n*sizeof(*p));
    for(i=0;i<n;++i){
        uint64_t carry=0;
        for(j=0;j<n;++j){
            uint64_t v=(uint64_t)a[i]*a[j]+p[i+j]+carry;
            p[i+j]=(uint32_t)v;carry=v>>32;
        }
        p[i+n]=(uint32_t)carry;
    }
}
static void l2_inc(uint32_t *a,unsigned n){
    unsigned i;for(i=0;i<n;++i)if(++a[i])break;
}
static void l2_dec(uint32_t *a,unsigned n){
    unsigned i;for(i=0;i<n;++i)if(a[i]--)break;
}
static void l2_shift_square(uint32_t *dst,const uint32_t *p,unsigned k,
                            unsigned bit,int upward){
    unsigned i;int sticky=bit&&(p[k]&1u);
    for(i=0;i<k;++i)if(p[i])sticky=1;
    for(i=0;i<=k;++i){
        dst[i]=p[k+i]>>bit;
        if(bit)dst[i]|=p[k+i+1]<<31;
    }
    if(upward&&sticky)l2_inc(dst,k+1);
}
static unsigned l2_getbit(const uint32_t *a,unsigned i){
    return (a[i/32u]>>(i%32u))&1u;
}
static cm_ext80 l2_round(const uint32_t *a,unsigned n,unsigned frac,int neg){
    unsigned i=n,bit;int top,exp,sticky=0;
    uint64_t q=0;
    while(i&&!a[i-1])--i;
    if(!i)return create(0,0,neg);
    top=(int)((i-1u)*32u+highest_bit(a[i-1]));
    exp=top-(int)frac;
    for(i=0;i<64u;++i){q<<=1;if(top>=(int)i)q|=l2_getbit(a,(unsigned)(top-(int)i));}
    if(top>=64){
        bit=(unsigned)(top-64);
        for(i=0;i<bit;++i)if(l2_getbit(a,i)){sticky=1;break;}
        if(l2_getbit(a,bit)&&(sticky||(q&1u))&&++q==0){q=I80;++exp;}
    }
    /* All finite nonzero binary80 logarithms lie in normal range.
     * Endpoint working values are also normal for the chosen precision. */
    return create(q,(unsigned)(exp+BIAS80),neg);
}
/* Accept initial outward normalized fixed-point bounds, possibly with
 * more than 64 significant bits (log1p forms 1+x exactly). Mutate the
 * caller's scratch endpoints during bit extraction. */
static int l2_interval_bounds(uint32_t *lower,uint32_t *upper,int exponent,unsigned frac,
                              uint32_t *low_result,uint32_t *high_result){
    uint32_t a[2u*L2_MAX_LIMBS],b[2u*L2_MAX_LIMBS];
    uint32_t prefix[L2_MAX_FRACTION/32u+1u]={0};
    unsigned k=(2u*frac+64u)/32u,n=k+1u,f=frac/32u,i,bit,other,index;
    memset(low_result,0,(f+1u)*sizeof(*low_result));
    memset(high_result,0,(f+1u)*sizeof(*high_result));
    /* Exact normalized 1 has a zero fractional logarithm. */
    if(lower[k]==1u&&upper[k]==1u){
        for(i=0;i<k;++i)if(lower[i]||upper[i])break;
        if(i==k){
            low_result[f]=high_result[f]=(uint32_t)(exponent<0?-exponent:exponent);
            return 1;
        }
    }
    for(i=0;i<frac;++i){
        l2_square(lower,n,a);l2_square(upper,n,b);
        /* Values remain bounded by 2, therefore the full squares'
         * integer parts are <=4 and higher limbs are zero. */
        bit=a[2u*k]>=2u;other=b[2u*k]>=2u;
        if(bit!=other)return 0;
        l2_shift_square(lower,a,k,bit,0);
        l2_shift_square(upper,b,k,bit,1);
        index=frac-1u-i;
        if(bit)prefix[index/32u]|=UINT32_C(1)<<(index%32u);
    }
    /* E + prefix/2^frac <= log2(x) <= E + (prefix+1)/2^frac.
     * For E<0, invert the magnitude endpoints. */
    if(exponent>=0){
        memcpy(low_result,prefix,(f+1u)*sizeof(*prefix));
        low_result[f]=(uint32_t)exponent;
        memcpy(high_result,low_result,(f+1u)*sizeof(*prefix));l2_inc(high_result,f+1u);
    }else{
        uint64_t borrow=0;
        high_result[f]=(uint32_t)(-exponent);
        for(i=0;i<=f;++i){
            uint64_t old=high_result[i],sub=(uint64_t)prefix[i]+borrow;
            high_result[i]=(uint32_t)(old-sub);borrow=old<sub;
        }
        memcpy(low_result,high_result,(f+1u)*sizeof(*prefix));l2_dec(low_result,f+1u);
    }
    return 1;
}
static int l2_bounds(uint64_t sig,int exponent,unsigned frac,uint32_t *low_result,uint32_t *high_result){
    uint32_t lower[L2_MAX_LIMBS]={0},upper[L2_MAX_LIMBS]={0};
    unsigned k=(2u*frac+64u)/32u,n=k+1u;
    lower[k]=(uint32_t)(sig>>63);
    lower[k-1]=(uint32_t)(sig>>31);
    lower[k-2]=(uint32_t)(sig<<1);
    memcpy(upper,lower,n*sizeof(*lower));
    return l2_interval_bounds(lower,upper,exponent,frac,low_result,high_result);
}
static int l2_enclosure(uint64_t sig,int exponent,unsigned frac,cm_ext80 *out){
    uint32_t low_result[L2_MAX_FRACTION/32u+1u],high_result[L2_MAX_FRACTION/32u+1u];
    unsigned f=frac/32u;cm_ext80 lo,hi;
    if(!l2_bounds(sig,exponent,frac,low_result,high_result))return 0;
    lo=l2_round(low_result,f+1u,frac,exponent<0);
    hi=l2_round(high_result,f+1u,frac,exponent<0);
    if(lo.significand!=hi.significand||lo.sign_exponent!=hi.sign_exponent)return 0;
    *out=lo;return 1;
}
static int log2_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned precisions[]={160u,256u,512u,1024u};
    uint64_t sig;int exponent;unsigned i;
    /* Handles zeros, NaNs, infinities, negatives, and all exact powers. */
    if(power_log2(v,out,st))return 1;
    if(!out||!cm_ext80_valid(v))return 0;
    sig=v.significand;exponent=effective_exp(v);
    while(!(sig&I80)){sig<<=1;--exponent;}
    for(i=0;i<sizeof(precisions)/sizeof(precisions[0]);++i)
        if(l2_enclosure(sig,exponent,precisions[i],out)){
            st->exceptions|=CM_EXT80_INEXACT;return 1;
        }
    return 0;
}
int cm_ext80_log2(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return log2_impl(v,out,&st);
}

/* Fractional exp2: multiply exact dyadic fractional input by a certified
 * enclosure of ln(2), then enclose the positive exp series. All arithmetic
 * is fixed-point with explicit outward rounding; bound the omitted tail.
 * Round the scaled interval once, including subnormals. Fail closed if
 * either endpoint cannot establish the same binary80 result. */
static const uint32_t e2_ln2_floor[32]={
    UINT32_C(0x0f3fd5c6), UINT32_C(0xda2d97c5), UINT32_C(0x2f20e3a2), UINT32_C(0x655fa187),
    UINT32_C(0x38303248), UINT32_C(0xf5dfa6bd), UINT32_C(0x9d6548ca), UINT32_C(0x72ce87b1),
    UINT32_C(0x7657f74b), UINT32_C(0x256fa0ec), UINT32_C(0xb136603b), UINT32_C(0xb9ea9bc3),
    UINT32_C(0x317c387e), UINT32_C(0x1acbda11), UINT32_C(0x224ae8c5), UINT32_C(0x3e96ca16),
    UINT32_C(0x1169b825), UINT32_C(0x27573b29), UINT32_C(0xc1382144), UINT32_C(0xed2eae35),
    UINT32_C(0x4afa1b10), UINT32_C(0x559552fb), UINT32_C(0x6debac98), UINT32_C(0xe7b87620),
    UINT32_C(0x8baafa2b), UINT32_C(0x8a0d175b), UINT32_C(0x7298b62d), UINT32_C(0x40f34326),
    UINT32_C(0x03f2f6af), UINT32_C(0xc9e3b398), UINT32_C(0xd1cf79ab), UINT32_C(0xb17217f7)
};
static void e2_mul_shift(uint32_t *out,const uint32_t *x,const uint32_t *y,
                         unsigned k,int upward){
    uint32_t p[2u*L2_MAX_LIMBS];unsigned n=k+1u,i,j;
    memset(p,0,2u*n*sizeof(*p));
    for(i=0;i<n;++i){
        uint64_t carry=0;
        for(j=0;j<n;++j){
            uint64_t v=(uint64_t)x[i]*y[j]+p[i+j]+carry;
            p[i+j]=(uint32_t)v;carry=v>>32;
        }
        p[i+n]=(uint32_t)carry;
    }
    l2_shift_square(out,p,k,0,upward);
}
static void e2_div_small(uint32_t *a,unsigned n,unsigned d,int upward){
    unsigned i=n;uint64_t rem=0;
    while(i){uint64_t v=(rem<<32)|a[--i];a[i]=(uint32_t)(v/d);rem=v%d;}
    if(upward&&rem)l2_inc(a,n);
}
static void e2_add(uint32_t *a,const uint32_t *b,unsigned n){
    unsigned i;uint64_t carry=0;
    for(i=0;i<n;++i){uint64_t v=(uint64_t)a[i]+b[i]+carry;a[i]=(uint32_t)v;carry=v>>32;}
}
static int e2_at_most_one_unit(const uint32_t *a,unsigned n){
    unsigned i;for(i=1;i<n;++i)if(a[i])return 0;
    return a[0]<=1u;
}
static cm_ext80 e2_round_scaled(const uint32_t *a,unsigned n,unsigned frac,int exponent){
    unsigned i=n,j,shift;int top,e,sticky=0;
    uint64_t q=0;cm_ext80 z;
    while(i&&!a[i-1])--i;
    if(!i)return create(0,0,0);
    top=(int)((i-1u)*32u+highest_bit(a[i-1]));
    e=exponent+top-(int)frac;
    if(e>=1-BIAS80){
        z=l2_round(a,n,frac,0);e=(int)exponent80(z)-BIAS80+exponent;
        if(e>BIAS80)return infinity80(0);
        return create(z.significand,(unsigned)(e+BIAS80),0);
    }
    /* Subnormal spacing is 2^-16445. Directly round that integer,
     * not a previously rounded normalized significand. */
    shift=(unsigned)((int)frac-exponent-16445);
    if(top>=(int)shift)
        for(j=(unsigned)top+1u;j>shift;){--j;q=(q<<1)|l2_getbit(a,j);}
    if(shift&&shift-1u<=(unsigned)top){
        for(j=0;j<shift-1u;++j)if(l2_getbit(a,j)){sticky=1;break;}
        if(l2_getbit(a,shift-1u)&&(sticky||(q&1u)))++q;
    }
    return q==I80?create(I80,1,0):create(q,0,0);
}
/* Shared positive exponential interval, with 0 <= tlo <= thi < 1. */
static int e2_residual_bounds(const uint32_t *tlo,const uint32_t *thi,
                              unsigned frac,uint32_t *sumlo,uint32_t *sumhi){
    uint32_t termlo[L2_MAX_LIMBS]={0},termhi[L2_MAX_LIMBS]={0};
    unsigned k=frac/32u,n=k+1u,i;
    memset(sumlo,0,n*sizeof(*sumlo));memset(sumhi,0,n*sizeof(*sumhi));
    termlo[k]=termhi[k]=sumlo[k]=sumhi[k]=1u;
    for(i=1;i<=frac+2u;++i){
        e2_mul_shift(termlo,termlo,tlo,k,0);e2_div_small(termlo,n,i,0);
        e2_mul_shift(termhi,termhi,thi,k,1);e2_div_small(termhi,n,i,1);
        e2_add(sumlo,termlo,n);e2_add(sumhi,termhi,n);
        /* t < 1. After ith term (i>=1), the positive omitted
         * tail is <= 2*ith term. At most two fixed units. */
        if(e2_at_most_one_unit(termhi,n)){l2_inc(sumhi,n);l2_inc(sumhi,n);break;}
    }
    return i<=frac+2u;
}
static int e2_residual_enclosure(const uint32_t *tlo,const uint32_t *thi,
                                 int exponent,unsigned frac,cm_ext80 *out){
    uint32_t sumlo[L2_MAX_LIMBS],sumhi[L2_MAX_LIMBS];
    unsigned n=frac/32u+1u;cm_ext80 lo,hi;
    if(!e2_residual_bounds(tlo,thi,frac,sumlo,sumhi))return 0;
    lo=e2_round_scaled(sumlo,n,frac,exponent);hi=e2_round_scaled(sumhi,n,frac,exponent);
    if(lo.significand!=hi.significand||lo.sign_exponent!=hi.sign_exponent)return 0;
    *out=lo;return 1;
}
static int e2_enclosure(uint64_t rem,unsigned input_bits,int negative,int exponent,
                        unsigned frac,cm_ext80 *out){
    uint32_t f[L2_MAX_LIMBS]={0},lnlo[L2_MAX_LIMBS]={0},lnhi[L2_MAX_LIMBS]={0};
    uint32_t tlo[L2_MAX_LIMBS],thi[L2_MAX_LIMBS];
    unsigned k=frac/32u,n=k+1u,i,j,off=frac-input_bits;
    /* f = rem/2^input_bits, or 1-f for a negative noninteger. */
    for(i=0;i<64u;++i)if((rem>>i)&1u){
        j=off+i;f[j/32u]|=UINT32_C(1)<<(j%32u);
    }
    if(negative){
        uint64_t borrow=0;
        for(i=0;i<n;++i){uint64_t old=i==k?1u:0u,sub=(uint64_t)f[i]+borrow;f[i]=(uint32_t)(old-sub);borrow=old<sub;}
    }
    memcpy(lnlo,e2_ln2_floor+(32u-k),k*sizeof(*lnlo));
    memcpy(lnhi,lnlo,n*sizeof(*lnlo));l2_inc(lnhi,n);
    e2_mul_shift(tlo,f,lnlo,k,0);e2_mul_shift(thi,f,lnhi,k,1);
    return e2_residual_enclosure(tlo,thi,exponent,frac,out);
}
static int exp2_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned precisions[]={160u,256u,512u,1024u};
    uint64_t sig,rem;int e,negative,integer;unsigned bits,i;
    /* Special and all integer arguments retain exact existing semantics. */
    if(integer_exp2(v,out,&st->exceptions))return 1;
    if(!out||!cm_ext80_valid(v))return 0;
    sig=v.significand;e=effective_exp(v);negative=negative80(v);
    while(!(sig&I80)){sig<<=1;--e;}
    /* For |x|<2^-65: 2^|x|-1<2|x|<2^-64 and
     * 1-2^-|x|<|x|<2^-65. Both round to 1 at binary80 RNE. */
    if(e<=-66){*out=create(I80,BIAS80,0);st->exceptions|=CM_EXT80_INEXACT;return 1;}
    if(e>=15)integer=32768;
    else integer=e<0?0:(int)(sig>>(63-e));
    if((!negative&&integer>=16384)||(negative&&integer>=16446)){
        *out=negative?create(0,0,0):infinity80(0);
        st->exceptions|=(negative?CM_EXT80_UNDERFLOW:CM_EXT80_OVERFLOW)|CM_EXT80_INEXACT;
        st->error=CM_EXT80_ERROR_RANGE;return 1;
    }
    bits=(unsigned)(63-e);rem=bits>=64u?sig:sig&((UINT64_C(1)<<bits)-1u);
    if(negative)integer=-integer-1;
    for(i=0;i<sizeof(precisions)/sizeof(precisions[0]);++i)
        if(e2_enclosure(rem,bits,negative,integer,precisions[i],out)){
            st->exceptions|=CM_EXT80_INEXACT;
            if(is_inf80(*out)){st->exceptions|=CM_EXT80_OVERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
            else if(!exponent80(*out)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
            return 1;
        }
    return 0;
}
int cm_ext80_exp2(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return exp2_impl(v,out,&st);
}

static const uint32_t e2_log2e_floor[33]={
    UINT32_C(0x5c6142e6), UINT32_C(0xc25e11f7), UINT32_C(0x19abb71e), UINT32_C(0x9cfc406b),
    UINT32_C(0x8cf39281), UINT32_C(0x4f199e10), UINT32_C(0xdeb692ce), UINT32_C(0x33352906),
    UINT32_C(0x56c64a78), UINT32_C(0x1a39e8af), UINT32_C(0x75050a8d), UINT32_C(0x16bd777e),
    UINT32_C(0xf3ab440c), UINT32_C(0x643687aa), UINT32_C(0x4c2fb3ab), UINT32_C(0x5fc52926),
    UINT32_C(0xa7be7366), UINT32_C(0x897f5e06), UINT32_C(0x1895213f), UINT32_C(0xd52173cc),
    UINT32_C(0x82d7c167), UINT32_C(0x49b25eeb), UINT32_C(0xaa2ed9ac), UINT32_C(0xbc3887ee),
    UINT32_C(0xa342648f), UINT32_C(0x164a2cd9), UINT32_C(0xbad2b4b1), UINT32_C(0xd6aef551),
    UINT32_C(0xd23a7d11), UINT32_C(0x7d0ffda0), UINT32_C(0xb82fe177), UINT32_C(0x71547652),
    UINT32_C(0x00000001)
};
/* Multiply a fixed-point endpoint by the bounded small range-reduction
 * integer (< 65536); return failure on an impossible carry. */
static int ex_mul_small(uint32_t *a,unsigned n,unsigned m){
    unsigned i;uint64_t carry=0;
    for(i=0;i<n;++i){uint64_t z=(uint64_t)a[i]*m+carry;a[i]=(uint32_t)z;carry=z>>32;}
    return carry==0;
}
static int ex_sub(uint32_t *out,const uint32_t *a,const uint32_t *b,unsigned n){
    unsigned i;uint64_t borrow=0;
    for(i=0;i<n;++i){uint64_t av=a[i],bv=(uint64_t)b[i]+borrow;out[i]=(uint32_t)(av-bv);borrow=av<bv;}
    return borrow==0;
}
/* Positive integer right shift with explicit outward rounding. */
static void ex_shift_right(uint32_t *out,const uint32_t *in,unsigned n,unsigned shift,int upward){
    unsigned bits=n*32u,i,j;int sticky=0;
    memset(out,0,n*sizeof(*out));
    for(i=shift;i<bits;++i)if(l2_getbit(in,i)){j=i-shift;out[j/32u]|=UINT32_C(1)<<(j%32u);}
    if(upward){
        for(i=0;i<bits&&i<shift;++i)if(l2_getbit(in,i)){sticky=1;break;}
        if(sticky)l2_inc(out,n);
    }
}
/* exp(x)-1 from the UNROUNDED residual exponential endpoints.
 * Positive x: subtract 2^-E in the residual scale, outward rounding
 * if it is below a fixed unit. Negative x: scale exp(x) downward with
 * outward rounding and subtract it from exact 1, reversing endpoints.
 * No rounded exp or binary80 subtraction is used. */
static int expm1_residual(const uint32_t *rlo,const uint32_t *rhi,
                          int exponent,unsigned frac,cm_ext80 *out){
    uint32_t sumlo[L2_MAX_LIMBS],sumhi[L2_MAX_LIMBS];
    uint32_t lower[L2_MAX_LIMBS],upper[L2_MAX_LIMBS],one[L2_MAX_LIMBS]={0};
    uint32_t scale_lo[L2_MAX_LIMBS],scale_hi[L2_MAX_LIMBS];
    unsigned n=frac/32u+1u,k=frac/32u,bit;cm_ext80 lo,hi;
    if(!e2_residual_bounds(rlo,rhi,frac,sumlo,sumhi))return 0;
    if(exponent>=0){
        if((unsigned)exponent<=frac){
            bit=frac-(unsigned)exponent;one[bit/32u]=UINT32_C(1)<<(bit%32u);
            if(!ex_sub(lower,sumlo,one,n)||!ex_sub(upper,sumhi,one,n))return 0;
        }else{
            /* 0 < 2^(frac-E) < 1: floor(lower-1), ceil(upper). */
            one[0]=1u;
            if(!ex_sub(lower,sumlo,one,n))return 0;
            memcpy(upper,sumhi,n*sizeof(*upper));
        }
        lo=e2_round_scaled(lower,n,frac,exponent);
        hi=e2_round_scaled(upper,n,frac,exponent);
    }else{
        one[k]=1u;
        ex_shift_right(scale_lo,sumlo,n,(unsigned)-exponent,0);
        ex_shift_right(scale_hi,sumhi,n,(unsigned)-exponent,1);
        if(!ex_sub(lower,one,scale_hi,n)||!ex_sub(upper,one,scale_lo,n))return 0;
        lo=e2_round_scaled(lower,n,frac,0);
        hi=e2_round_scaled(upper,n,frac,0);
        lo.sign_exponent|=UINT16_C(0x8000);hi.sign_exponent|=UINT16_C(0x8000);
    }
    if(lo.significand!=hi.significand||lo.sign_exponent!=hi.sign_exponent)return 0;
    *out=lo;return 1;
}
/* Outward integer division of a nonnegative proper fraction. Each
 * remainder is less than denominator; the extra integer limb can hold
 * twice the denominator (here < 8 fixed-point units). The endpoint
 * quotient lies in [0,1), with an optional outward increment. */
static int ex_compare(const uint32_t *a,const uint32_t *b,unsigned n){
    while(n){--n;if(a[n]!=b[n])return a[n]<b[n]?-1:1;}
    return 0;
}
static int ex_fraction(uint32_t *out,const uint32_t *a,const uint32_t *b,
                       unsigned frac,int upward){
    uint32_t rem[L2_MAX_LIMBS];unsigned n=frac/32u+1u,i;
    int comparison=ex_compare(a,b,n);
    if(comparison>0)return 0;
    memset(out,0,n*sizeof(*out));
    if(!comparison){
        /* The reciprocal of a nonzero exact unit is exactly one. */
        for(i=0;i<n;++i)if(b[i])break;
        if(i==n)return 0;
        out[frac/32u]=1u;return 1;
    }
    memcpy(rem,a,n*sizeof(*rem));
    for(i=frac;i;){
        --i;e2_add(rem,rem,n);
        if(ex_compare(rem,b,n)>=0){
            if(!ex_sub(rem,rem,b,n))return 0;
            out[i/32u]|=UINT32_C(1)<<(i%32u);
        }
    }
    if(upward){for(i=0;i<n;++i)if(rem[i]){l2_inc(out,n);break;}}
    return 1;
}
/* tanh(x)=(E-1)/(E+1), E=exp(2|x|). The function of E is
 * increasing, so use each unrounded exponential endpoint together
 * in numerator and denominator. 0 <= |x| < 32 implies exponent < 93,
 * and 2^-exponent has an exact representation at all chosen precisions.
 * For each endpoint, binary long division rounds outward; round the
 * result only once to binary80 after both bounds agree. */
static int tanh_residual(const uint32_t *rlo,const uint32_t *rhi,
                         int exponent,unsigned frac,cm_ext80 *out){
    uint32_t sumlo[L2_MAX_LIMBS],sumhi[L2_MAX_LIMBS];
    uint32_t num[L2_MAX_LIMBS],den[L2_MAX_LIMBS],one[L2_MAX_LIMBS]={0};
    uint32_t lower[L2_MAX_LIMBS],upper[L2_MAX_LIMBS];
    unsigned n=frac/32u+1u,bit;cm_ext80 lo,hi;
    if(exponent<0||(unsigned)exponent>frac)return 0;
    bit=frac-(unsigned)exponent;one[bit/32u]=UINT32_C(1)<<(bit%32u);
    if(!e2_residual_bounds(rlo,rhi,frac,sumlo,sumhi))return 0;
    if(!ex_sub(num,sumlo,one,n))return 0;
    memcpy(den,sumlo,n*sizeof(*den));e2_add(den,one,n);
    if(!ex_fraction(lower,num,den,frac,0))return 0;
    if(!ex_sub(num,sumhi,one,n))return 0;
    memcpy(den,sumhi,n*sizeof(*den));e2_add(den,one,n);
    if(!ex_fraction(upper,num,den,frac,1))return 0;
    lo=e2_round_scaled(lower,n,frac,0);hi=e2_round_scaled(upper,n,frac,0);
    if(lo.significand!=hi.significand||lo.sign_exponent!=hi.sign_exponent)return 0;
    *out=lo;return 1;
}
/* For E = exp(|x|) = R * 2^e (R in [1,2]), evaluate
 * sinh/cosh = (R +/- 2^(-2e)/R) * 2^(e-1).
 * No intermediate binary80 result is rounded. Reciprocal reverses
 * the interval, and shifting uses the outward direction even when
 * the correction is below one fixed-point unit. */
static int hyperbolic_residual(const uint32_t *rlo,const uint32_t *rhi,
                               int exponent,unsigned frac,int cosine,cm_ext80 *out){
    uint32_t sumlo[L2_MAX_LIMBS],sumhi[L2_MAX_LIMBS];
    uint32_t invlo[L2_MAX_LIMBS],invhi[L2_MAX_LIMBS],one[L2_MAX_LIMBS]={0};
    uint32_t corrlo[L2_MAX_LIMBS],corrhi[L2_MAX_LIMBS];
    uint32_t lower[L2_MAX_LIMBS],upper[L2_MAX_LIMBS];
    unsigned k=frac/32u,n=k+1u;cm_ext80 lo,hi;
    if(exponent<0||exponent>16384)return 0;
    one[k]=1u;
    if(!e2_residual_bounds(rlo,rhi,frac,sumlo,sumhi))return 0;
    if(!ex_fraction(invlo,one,sumhi,frac,0)||!ex_fraction(invhi,one,sumlo,frac,1))return 0;
    ex_shift_right(corrlo,invlo,n,2u*(unsigned)exponent,0);
    ex_shift_right(corrhi,invhi,n,2u*(unsigned)exponent,1);
    if(cosine){
        memcpy(lower,sumlo,n*sizeof(*lower));e2_add(lower,corrlo,n);
        memcpy(upper,sumhi,n*sizeof(*upper));e2_add(upper,corrhi,n);
    }else if(!ex_sub(lower,sumlo,corrhi,n)||!ex_sub(upper,sumhi,corrlo,n))return 0;
    lo=e2_round_scaled(lower,n,frac,exponent-1);
    hi=e2_round_scaled(upper,n,frac,exponent-1);
    if(lo.significand!=hi.significand||lo.sign_exponent!=hi.sign_exponent)return 0;
    *out=lo;return 1;
}
enum exp_mode {EXP_VALUE,EXP_MINUS_ONE,EXP_TANH,EXP_SINH,EXP_COSH};
/* For nonzero dyadic argument, exact floor(x/ln2) cannot land on an
 * integer. Certify its floor first, then form r=x-k*ln2 using the
 * original exact x, not a rounded exp2 argument. */
static int exp_enclosure(uint64_t sig,int e,int neg,unsigned frac,enum exp_mode mode,cm_ext80 *out){
    uint32_t x[L2_MAX_LIMBS]={0},invlo[L2_MAX_LIMBS]={0},invhi[L2_MAX_LIMBS]={0};
    uint32_t qlo[L2_MAX_LIMBS],qhi[L2_MAX_LIMBS];
    uint32_t llo[L2_MAX_LIMBS]={0},lhi[L2_MAX_LIMBS]={0};
    uint32_t rlo[L2_MAX_LIMBS],rhi[L2_MAX_LIMBS];
    unsigned k=frac/32u,n=k+1u,i,j,m,off=(unsigned)((int)frac+e-63);int exponent;
    for(i=0;i<64u;++i)if((sig>>i)&1u){j=off+i;x[j/32u]|=UINT32_C(1)<<(j%32u);}
    memcpy(invlo,e2_log2e_floor+32u-k,n*sizeof(*invlo));memcpy(invhi,invlo,n*sizeof(*invhi));l2_inc(invhi,n);
    e2_mul_shift(qlo,x,invlo,k,0);e2_mul_shift(qhi,x,invhi,k,1);
    if(qlo[k]!=qhi[k])return 0;
    exponent=neg?-(int)qlo[k]-1:(int)qlo[k];
    if(mode==EXP_TANH&&(neg||exponent<0||exponent>=93))return 0;
    if((mode==EXP_SINH||mode==EXP_COSH)&&(neg||exponent<0))return 0;
    /* Unlike exp(t), half exp(t) can still be finite at e=16384.
     * At e>=16385, exp(t)/2 >= 2^16384. Even subtracting 1/(2 exp(t))
     * stays above the RNE overflow midpoint 2^16384-2^16319. */
    if(exponent>=(mode==EXP_SINH||mode==EXP_COSH?16385:16384)){
        *out=infinity80(0);return 1;
    }
    if(exponent< -16446){*out=mode==EXP_MINUS_ONE?create(I80,BIAS80,1):create(0,0,0);return 1;}
    m=(unsigned)(neg?-exponent:exponent);
    memcpy(llo,e2_ln2_floor+32u-k,k*sizeof(*llo));memcpy(lhi,llo,n*sizeof(*lhi));l2_inc(lhi,n);
    if(!ex_mul_small(llo,n,m)||!ex_mul_small(lhi,n,m))return 0;
    if(neg){
        if(!ex_sub(rlo,llo,x,n)||!ex_sub(rhi,lhi,x,n))return 0;
    }else{
        if(!ex_sub(rlo,x,lhi,n)||!ex_sub(rhi,x,llo,n))return 0;
    }
    if(rhi[k]||rlo[k])return 0; /* prove 0 <= residual < 1 before series */
    if(mode==EXP_TANH)return tanh_residual(rlo,rhi,exponent,frac,out);
    if(mode==EXP_SINH||mode==EXP_COSH)return hyperbolic_residual(rlo,rhi,exponent,frac,mode==EXP_COSH,out);
    return mode==EXP_MINUS_ONE?expm1_residual(rlo,rhi,exponent,frac,out):e2_residual_enclosure(rlo,rhi,exponent,frac,out);
}
static int exp_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    uint64_t sig;int e,neg;unsigned i;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)){*out=v;return 1;}
    neg=negative80(v);
    if(is_inf80(v)){*out=neg?create(0,0,0):v;return 1;}
    if(!v.significand){*out=create(I80,BIAS80,0);return 1;}
    sig=v.significand;e=effective_exp(v);
    while(!(sig&I80)){sig<<=1;--e;}
    /* For |x|<2^-65: exp(|x|)-1 < 2|x|; 1-exp(-|x|)<|x|.
     * Both are within the corresponding half-ULP of 1. */
    if(e<=-66){*out=create(I80,BIAS80,0);st->exceptions|=CM_EXT80_INEXACT;return 1;}
    if(e>=15){
        *out=neg?create(0,0,0):infinity80(0);
        st->exceptions|=(neg?CM_EXT80_UNDERFLOW:CM_EXT80_OVERFLOW)|CM_EXT80_INEXACT;
        st->error=CM_EXT80_ERROR_RANGE;return 1;
    }
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)if(exp_enclosure(sig,e,neg,p[i],EXP_VALUE,out)){
        st->exceptions|=CM_EXT80_INEXACT;
        if(is_inf80(*out)){st->exceptions|=CM_EXT80_OVERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        else if(!exponent80(*out)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    return 0;
}
int cm_ext80_exp(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return exp_impl(v,out,&st);
}

static int expm1_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    uint64_t sig;int e,neg;unsigned i;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)||!v.significand){*out=v;return 1;}
    neg=negative80(v);
    if(is_inf80(v)){*out=neg?create(I80,BIAS80,1):v;return 1;}
    sig=v.significand;e=effective_exp(v);
    while(!(sig&I80)){sig<<=1;--e;}
    /* |x| < 2^-65: |exp(x)-1-x| < |x|^2. This is strictly
     * below the nearer half-ULP (including a binade boundary) for
     * binary80 and subnormals. Preserve the signed input. */
    if(e<=-66){
        *out=v;st->exceptions|=CM_EXT80_INEXACT;
        if(!exponent80(v)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    /* exp(-64) < 2^-65, so -1 is the RNE result, not underflow. */
    if(neg&&e>=6){*out=create(I80,BIAS80,1);st->exceptions|=CM_EXT80_INEXACT;return 1;}
    if(!neg&&e>=15){
        *out=infinity80(0);st->exceptions|=CM_EXT80_OVERFLOW|CM_EXT80_INEXACT;
        st->error=CM_EXT80_ERROR_RANGE;return 1;
    }
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)if(exp_enclosure(sig,e,neg,p[i],EXP_MINUS_ONE,out)){
        st->exceptions|=CM_EXT80_INEXACT;
        if(is_inf80(*out)){st->exceptions|=CM_EXT80_OVERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        else if(!exponent80(*out)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    return 0;
}
int cm_ext80_expm1(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return expm1_impl(v,out,&st);
}

static int tanh_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    uint64_t sig;int e,neg;unsigned i;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)||!v.significand){*out=v;return 1;}
    neg=negative80(v);
    if(is_inf80(v)){*out=create(I80,BIAS80,neg);return 1;}
    sig=v.significand;e=effective_exp(v);
    while(!(sig&I80)){sig<<=1;--e;}
    /* For t=|x|>0, 0<t-tanh(t)=integral_0^t tanh(u)^2 du<t^3/3.
     * If t<2^-32 then t^2/3<2^-65, so error is smaller than
     * half the lower-neighbor spacing, even at a binade boundary.
     * Tininess is measured after rounding; signed zero is exact. */
    if(e<=-33){
        *out=v;st->exceptions|=CM_EXT80_INEXACT;
        if(!exponent80(v)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    /* For t>=32, 1-tanh(t)<2 exp(-64)<2^-65 (e>5/2).
     * Rounds to signed 1, finite saturation remains inexact. */
    if(e>=5){*out=create(I80,BIAS80,neg);st->exceptions|=CM_EXT80_INEXACT;return 1;}
    /* exp(2t) receives the original exact significand and exponent+1.
     * Nonzero dyadic t has transcendental exp(2t), hence tanh(t)
     * cannot be any rational (including a finite binary80 value). */
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)if(exp_enclosure(sig,e+1,0,p[i],EXP_TANH,out)){
        if(neg)out->sign_exponent|=UINT16_C(0x8000);
        st->exceptions|=CM_EXT80_INEXACT;return 1;
    }
    return 0;
}
int cm_ext80_tanh(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return tanh_impl(v,out,&st);
}

static int hyperbolic_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st,int cosine){
    static const unsigned p[]={160u,256u,512u,1024u};
    uint64_t sig;int e,neg;unsigned i;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)){*out=v;return 1;}
    neg=!cosine&&negative80(v);
    if(is_inf80(v)){*out=infinity80(neg);return 1;}
    if(!v.significand){*out=cosine?create(I80,BIAS80,0):v;return 1;}
    sig=v.significand;e=effective_exp(v);while(!(sig&I80)){sig<<=1;--e;}
    /* t<2^-32: cosh(t)-1<t^2<2^-64, the upper half-ULP of 1.
     * sinh(t)-t<t^3/3 (positive Taylor tail for t<1), which is
     * smaller than t*2^-65, hence rounds back to the input.
     * Both are inexact for nonzero dyadic t; use tininess after rounding. */
    if(e<=-33){
        *out=cosine?create(I80,BIAS80,0):v;st->exceptions|=CM_EXT80_INEXACT;
        if(!cosine&&!exponent80(v)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    if(e>=15){*out=infinity80(neg);st->exceptions|=CM_EXT80_OVERFLOW|CM_EXT80_INEXACT;st->error=CM_EXT80_ERROR_RANGE;return 1;}
    /* If either hyperbolic result were rational, the transcendental
     * exp(t) for nonzero dyadic t would satisfy a rational quadratic. */
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)if(exp_enclosure(sig,e,0,p[i],cosine?EXP_COSH:EXP_SINH,out)){
        if(neg)out->sign_exponent|=UINT16_C(0x8000);
        st->exceptions|=CM_EXT80_INEXACT;
        if(is_inf80(*out)){st->exceptions|=CM_EXT80_OVERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        else if(!exponent80(*out)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    return 0;
}
int cm_ext80_sinh(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return hyperbolic_impl(v,out,&st,0);
}
int cm_ext80_cosh(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return hyperbolic_impl(v,out,&st,1);
}

/* Natural logarithm: use the UNROUNDED magnitude interval for log2(x)
 * and multiply its endpoints by certified outward bounds on ln(2).
 * This avoids double rounding at the binary80 precision, including near
 * x=1 where the E + fractional term nearly cancels. All finite nonzero
 * ln results on canonical binary80 inputs are normal. */
static const uint32_t e2_log10_2_floor[32]={
    UINT32_C(0xe47c4655), UINT32_C(0xef7518bb), UINT32_C(0x9e7a647d), UINT32_C(0xb51b3dc0),
    UINT32_C(0xca0d5c10), UINT32_C(0x058419e2), UINT32_C(0xcf58a9ec), UINT32_C(0x0246bf52),
    UINT32_C(0x8ac96cee), UINT32_C(0x75c8894d), UINT32_C(0xef38817a), UINT32_C(0xe9361397),
    UINT32_C(0x62030172), UINT32_C(0x4e78e8c8), UINT32_C(0x012aae5e), UINT32_C(0x2fc1bef7),
    UINT32_C(0x92a96966), UINT32_C(0x2c5a93fa), UINT32_C(0xd8c5c90f), UINT32_C(0x48a39a4a),
    UINT32_C(0x9a38de89), UINT32_C(0x4f2e5e39), UINT32_C(0xc8cfd5e8), UINT32_C(0x943516c0),
    UINT32_C(0x5be631e5), UINT32_C(0xc52f3793), UINT32_C(0xa1e8f9a4), UINT32_C(0x13569862),
    UINT32_C(0x05be48bc), UINT32_C(0x47c4acd6), UINT32_C(0x7de7fbcc), UINT32_C(0x4d104d42)
};
static int scaled_log_magnitude(const uint32_t *l2lo,const uint32_t *l2hi,int exponent,
                                 unsigned frac,const uint32_t *constant,cm_ext80 *out){
    uint32_t lnlo[L2_MAX_FRACTION/32u+1u]={0},lnhi[L2_MAX_FRACTION/32u+1u]={0};
    uint32_t lo[L2_MAX_FRACTION/32u+1u],hi[L2_MAX_FRACTION/32u+1u];
    unsigned k=frac/32u,n=k+1u;cm_ext80 a,b;
    memcpy(lnlo,constant+32u-k,k*sizeof(*lnlo));
    memcpy(lnhi,lnlo,n*sizeof(*lnlo));l2_inc(lnhi,n);
    e2_mul_shift(lo,l2lo,lnlo,k,0);e2_mul_shift(hi,l2hi,lnhi,k,1);
    a=l2_round(lo,n,frac,exponent<0);b=l2_round(hi,n,frac,exponent<0);
    if(a.significand!=b.significand||a.sign_exponent!=b.sign_exponent)return 0;
    *out=a;return 1;
}
static int scaled_log_enclosure(uint64_t sig,int exponent,unsigned frac,const uint32_t *constant,cm_ext80 *out){
    uint32_t l2lo[L2_MAX_FRACTION/32u+1u],l2hi[L2_MAX_FRACTION/32u+1u];
    if(!l2_bounds(sig,exponent,frac,l2lo,l2hi))return 0;
    return scaled_log_magnitude(l2lo,l2hi,exponent,frac,constant,out);
}
/* Exact positive dyadic powers of 10 are 10^k, k=0..27.
 * The odd part 5^28 exceeds 64 significand bits. Detect without
 * rounding or depending on the representation of host long double. */
static int decimal_log_exact(uint64_t sig,int exponent,cm_ext80 *out){
    uint64_t odd=1;unsigned k;
    if(exponent<0||exponent>89)return 0;
    for(k=0;k<=27u;++k){
        uint64_t normalized=odd;int top=63;
        while(!(normalized&I80)){normalized<<=1;--top;}
        if(sig==normalized&&exponent==(int)k+top){*out=cm_ext80_from_i64(k);return 1;}
        if(k<27u)odd*=5u;
    }
    return 0;
}
static int scaled_log_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st,int decimal){
    static const unsigned precisions[]={160u,256u,512u,1024u};
    uint64_t sig;int exponent;unsigned i;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)){*out=v;return 1;}
    if(!v.significand){*out=infinity80(1);st->exceptions=CM_EXT80_DIVBYZERO;st->error=CM_EXT80_ERROR_RANGE;return 1;}
    if(negative80(v)){*out=invalid_nan80();st->exceptions=CM_EXT80_INVALID;st->error=CM_EXT80_ERROR_DOMAIN;return 1;}
    if(is_inf80(v)){*out=v;return 1;}
    if(v.significand==I80&&exponent80(v)==BIAS80){*out=create(0,0,0);return 1;}
    sig=v.significand;exponent=effective_exp(v);
    while(!(sig&I80)){sig<<=1;--exponent;}
    if(decimal&&decimal_log_exact(sig,exponent,out))return 1;
    /* Nonzero ln(dyadic) is not algebraic. An exact rational log10 of
     * a positive dyadic requires an integral exponent (prime valuations
     * at 2 and 5), and all representable powers were handled above. */
    for(i=0;i<sizeof(precisions)/sizeof(precisions[0]);++i)
        if(scaled_log_enclosure(sig,exponent,precisions[i],decimal?e2_log10_2_floor:e2_ln2_floor,out)){
            st->exceptions|=CM_EXT80_INEXACT;return 1;
        }
    return 0;
}
int cm_ext80_log(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return scaled_log_impl(v,out,&st,0);
}
int cm_ext80_log10(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return scaled_log_impl(v,out,&st,1);
}

/* For non-tiny binary80 x > -1 form the exact numerator N of 1+x.
 * Its bit length is bounded by 16384 (large positive input) or 129
 * (negative binary exponent after the tiny-input shortcut).
 * Keep all bits, including those below binary80 precision. */
#define L1P_WORDS 513u
static int l1p_numerator(uint64_t sig,int e,int neg,uint32_t *num,int *top,int *scale){
    uint32_t x[L1P_WORDS]={0};unsigned i,j,shift,unit;uint64_t carry=0;
    memset(num,0,L1P_WORDS*sizeof(*num));
    shift=e>=63?(unsigned)(e-63):0u;unit=e>=63?0u:(unsigned)(63-e);*scale=(int)unit;
    for(i=0;i<64u;++i)if((sig>>i)&1u){j=i+shift;x[j/32u]|=UINT32_C(1)<<(j%32u);}
    num[unit/32u]=UINT32_C(1)<<(unit%32u);
    if(neg){if(!ex_sub(num,num,x,L1P_WORDS))return 0;}
    else{
        for(i=0;i<L1P_WORDS;++i){uint64_t z=(uint64_t)num[i]+x[i]+carry;num[i]=(uint32_t)z;carry=z>>32;}
        if(carry)return 0;
    }
    i=L1P_WORDS;while(i&&!num[i-1])--i;if(!i)return 0;
    *top=(int)((i-1u)*32u+highest_bit(num[i-1]));return 1;
}
static int l1p_log2_bounds(const uint32_t *num,int top,int scale,unsigned frac,
                              uint32_t *l2lo,uint32_t *l2hi){
    uint32_t lower[L2_MAX_LIMBS]={0},upper[L2_MAX_LIMBS]={0};
    unsigned k=(2u*frac+64u)/32u,n=k+1u,i,j,fixed=32u*k;int dropped=top-(int)fixed,e=top-scale;
    for(i=0;i<=fixed;++i){
        int src=(int)i+dropped;
        if(src>=0&&l2_getbit(num,(unsigned)src)){j=i;lower[j/32u]|=UINT32_C(1)<<(j%32u);}
    }
    memcpy(upper,lower,n*sizeof(*lower));
    for(i=0;i<(unsigned)(dropped>0?dropped:0);++i)if(l2_getbit(num,i)){l2_inc(upper,n);break;}
    return l2_interval_bounds(lower,upper,e,frac,l2lo,l2hi);
}
static int l1p_enclosure(const uint32_t *num,int top,int scale,unsigned frac,cm_ext80 *out){
    uint32_t l2lo[L2_MAX_FRACTION/32u+1u],l2hi[L2_MAX_FRACTION/32u+1u];
    if(!l1p_log2_bounds(num,top,scale,frac,l2lo,l2hi))return 0;
    return scaled_log_magnitude(l2lo,l2hi,top-scale,frac,e2_ln2_floor,out);
}
static int log1p_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    uint32_t num[L1P_WORDS];uint64_t sig;int e,neg,top,scale;unsigned i;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)||!v.significand){*out=v;return 1;}
    neg=negative80(v);
    if(is_inf80(v)&&!neg){*out=v;return 1;}
    sig=v.significand;e=effective_exp(v);
    while(!(sig&I80)){sig<<=1;--e;}
    if(neg&&e>=0){
        if(e==0&&sig==I80){*out=infinity80(1);st->exceptions=CM_EXT80_DIVBYZERO;st->error=CM_EXT80_ERROR_RANGE;}
        else{*out=invalid_nan80();st->exceptions=CM_EXT80_INVALID;st->error=CM_EXT80_ERROR_DOMAIN;}
        return 1;
    }
    /* |ln(1+x)-x| <= x^2/(2*(1-|x|)); for |x|<2^-65
     * this is inside the nearest-even rounding interval of x,
     * also for subnormal x. Preserve signed tiny values. */
    if(e<=-66){
        *out=v;st->exceptions=CM_EXT80_INEXACT;
        if(!exponent80(v)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    if(!l1p_numerator(sig,e,neg,num,&top,&scale))return 0;
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)if(l1p_enclosure(num,top,scale,p[i],out)){
        st->exceptions|=CM_EXT80_INEXACT;return 1;
    }
    return 0;
}
int cm_ext80_log1p(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return log1p_impl(v,out,&st);
}

/* atanh(x) = (ln(1+|x|)-ln(1-|x|))/2, signed. Form both
 * dyadic numerators exactly. Sum unrounded, outward |log2| intervals,
 * multiply by ln(2) bounds and apply the final factor 1/2 in the only
 * binary80 rounding step. No cancellation or double rounding. */
static int atanh_enclosure(const uint32_t *plus,int pt,int ps,const uint32_t *minus,int mt,int ms,
                           unsigned frac,int neg,cm_ext80 *out){
    uint32_t lo[L2_MAX_FRACTION/32u+1u],hi[L2_MAX_FRACTION/32u+1u];
    uint32_t low[L2_MAX_FRACTION/32u+1u],high[L2_MAX_FRACTION/32u+1u];
    uint32_t c0[L2_MAX_FRACTION/32u+1u]={0},c1[L2_MAX_FRACTION/32u+1u];
    unsigned k=frac/32u,n=k+1u,i;uint64_t cl=0,ch=0;cm_ext80 a,b;
    if(!l1p_log2_bounds(plus,pt,ps,frac,lo,hi)||!l1p_log2_bounds(minus,mt,ms,frac,low,high))return 0;
    for(i=0;i<n;++i){
        uint64_t x=(uint64_t)lo[i]+low[i]+cl,y=(uint64_t)hi[i]+high[i]+ch;
        lo[i]=(uint32_t)x;hi[i]=(uint32_t)y;cl=x>>32;ch=y>>32;
    }
    if(cl||ch)return 0;
    memcpy(c0,e2_ln2_floor+32u-k,k*sizeof(*c0));memcpy(c1,c0,n*sizeof(*c1));l2_inc(c1,n);
    e2_mul_shift(low,lo,c0,k,0);e2_mul_shift(high,hi,c1,k,1);
    a=l2_round(low,n,frac+1u,neg);b=l2_round(high,n,frac+1u,neg);
    if(a.significand!=b.significand||a.sign_exponent!=b.sign_exponent)return 0;
    *out=a;return 1;
}
static int atanh_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    uint32_t plus[L1P_WORDS],minus[L1P_WORDS];uint64_t sig;int e,neg,pt,ps,mt,ms;unsigned i;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)||!v.significand){*out=v;return 1;}
    neg=negative80(v);sig=v.significand;e=effective_exp(v);
    while(!(sig&I80)){sig<<=1;--e;}
    if(is_inf80(v)||e>=0){
        if(!is_inf80(v)&&e==0&&sig==I80){*out=infinity80(neg);st->exceptions=CM_EXT80_DIVBYZERO;st->error=CM_EXT80_ERROR_RANGE;}
        else{*out=invalid_nan80();st->exceptions=CM_EXT80_INVALID;st->error=CM_EXT80_ERROR_DOMAIN;}
        return 1;
    }
    /* |atanh(x)-x| <= |x|^3/(3*(1-x*x)); for |x|<2^-33
     * round to x, including subnormal operands. */
    if(e<=-34){
        *out=v;st->exceptions=CM_EXT80_INEXACT;
        if(!exponent80(v)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    if(!l1p_numerator(sig,e,0,plus,&pt,&ps)||!l1p_numerator(sig,e,1,minus,&mt,&ms))return 0;
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)if(atanh_enclosure(plus,pt,ps,minus,mt,ms,p[i],neg,out)){
        st->exceptions|=CM_EXT80_INEXACT;return 1;
    }
    return 0;
}
int cm_ext80_atanh(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return atanh_impl(v,out,&st);
}

/* Bounded certified RNE atan: exact dyadic reduction and outward
 * alternating series on [0,1/2]. For intermediate x reduce about 1:
 * atan(x)=pi/4+atan((x-1)/(x+1)). For x>=2 use pi/2-atan(1/x).
 * Machin pi/4 constant floor at 1024 bits; independent rational
 * pi/4=atan(1/2)+atan(1/3) verification is in the generator proof. */
static const uint32_t atan_pi4_floor[32]={
    UINT32_C(0x1c55d39a), UINT32_C(0x98da4836), UINT32_C(0xa163bf05), UINT32_C(0xc2007cb8),
    UINT32_C(0xece45b3d), UINT32_C(0x49286651), UINT32_C(0x7c4b1fe6), UINT32_C(0xae9f2411),
    UINT32_C(0x5a899fa5), UINT32_C(0xee386bfb), UINT32_C(0xf406b7ed), UINT32_C(0x0bff5cb6),
    UINT32_C(0xa637ed6b), UINT32_C(0xf44c42e9), UINT32_C(0x625e7ec6), UINT32_C(0xe485b576),
    UINT32_C(0x6d51c245), UINT32_C(0x4fe1356d), UINT32_C(0xf25f1437), UINT32_C(0x302b0a6d),
    UINT32_C(0xcd3a431b), UINT32_C(0xef9519b3), UINT32_C(0x8e3404dd), UINT32_C(0x514a0879),
    UINT32_C(0x3b139b22), UINT32_C(0x020bbea6), UINT32_C(0x8a67cc74), UINT32_C(0x29024e08),
    UINT32_C(0x80dc1cd1), UINT32_C(0xc4c6628b), UINT32_C(0x2168c234), UINT32_C(0xc90fdaa2),
};

static int atan_small_bounds(const uint32_t *ylo,const uint32_t *yhi,unsigned frac,
                             uint32_t *lo,uint32_t *hi){
    uint32_t squarelo[L2_MAX_LIMBS],squarehi[L2_MAX_LIMBS],plo[L2_MAX_LIMBS],phi[L2_MAX_LIMBS];
    uint32_t tlo[L2_MAX_LIMBS],thi[L2_MAX_LIMBS];
    unsigned k=frac/32u,n=k+1u,i;
    e2_mul_shift(squarelo,ylo,ylo,k,0);e2_mul_shift(squarehi,yhi,yhi,k,1);
    memcpy(lo,ylo,n*sizeof(*lo));memcpy(hi,yhi,n*sizeof(*hi));
    memcpy(plo,ylo,n*sizeof(*plo));memcpy(phi,yhi,n*sizeof(*phi));
    for(i=1;i<=frac+2u;++i){
        e2_mul_shift(plo,plo,squarelo,k,0);e2_mul_shift(phi,phi,squarehi,k,1);
        memcpy(tlo,plo,n*sizeof(*tlo));memcpy(thi,phi,n*sizeof(*thi));
        e2_div_small(tlo,n,2u*i+1u,0);e2_div_small(thi,n,2u*i+1u,1);
        if(i&1u){
            if(!ex_sub(lo,lo,thi,n))memset(lo,0,n*sizeof(*lo));
            if(!ex_sub(hi,hi,tlo,n))return 0;
        }else{e2_add(lo,tlo,n);e2_add(hi,thi,n);}
        /* Alternating omitted tail is <= current term. With outward
         * upper term <= one fixed-point unit, widen in the tail direction. */
        if(e2_at_most_one_unit(thi,n)){
            if(i&1u)l2_inc(hi,n);
            else if(!e2_at_most_one_unit(lo,n)||lo[0]==1u)l2_dec(lo,n);
            break;
        }
    }
    return i<=frac+2u&&ex_compare(lo,hi,n)<=0;
}
static void atan_dyadic(uint32_t *out,uint64_t sig,int e,unsigned frac){
    unsigned j,i;
    for(i=0;i<64u;++i)if((sig>>i)&1u){
        j=(unsigned)((int)frac+e-63+(int)i);
        out[j/32u]|=UINT32_C(1)<<(j%32u);
    }
}
static int atan_enclosure(uint64_t sig,int e,int negative,unsigned frac,cm_ext80 *out){
    uint32_t x[L2_MAX_LIMBS]={0},one[L2_MAX_LIMBS]={0};
    uint32_t ylo[L2_MAX_LIMBS]={0},yhi[L2_MAX_LIMBS]={0},num[L2_MAX_LIMBS],den[L2_MAX_LIMBS];
    uint32_t lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS],c0[L2_MAX_LIMBS]={0},c1[L2_MAX_LIMBS]={0};
    uint32_t a[L2_MAX_LIMBS],b[L2_MAX_LIMBS];
    unsigned k=frac/32u,n=k+1u,mode=0;cm_ext80 z0,z1;
    one[k]=1u;
    if(e>=1){
        mode=3; /* pi/2 minus reciprocal angle. Infinity has exact zero reciprocal. */
        if(e<=BIAS80){
            atan_dyadic(x,sig,0,frac);
            if(!ex_fraction(num,one,x,frac,0)||!ex_fraction(den,one,x,frac,1))return 0;
            ex_shift_right(ylo,num,n,(unsigned)e,0);ex_shift_right(yhi,den,n,(unsigned)e,1);
        }
    }else{
        atan_dyadic(x,sig,e,frac);
        if(e<=-2){memcpy(ylo,x,n*sizeof(*ylo));memcpy(yhi,x,n*sizeof(*yhi));}
        else{
            /* x in [1/2,2). The reduced argument magnitude <=1/3. */
            mode=e<0?1u:2u;
            if(!(mode==1?ex_sub(num,one,x,n):ex_sub(num,x,one,n)))return 0;
            memcpy(den,one,n*sizeof(*den));e2_add(den,x,n);
            if(!ex_fraction(ylo,num,den,frac,0)||!ex_fraction(yhi,num,den,frac,1))return 0;
        }
    }
    if(!atan_small_bounds(ylo,yhi,frac,lo,hi))return 0;
    if(mode){
        memcpy(c0,atan_pi4_floor+32u-k,k*sizeof(*c0));memcpy(c1,c0,n*sizeof(*c1));l2_inc(c1,n);
        if(mode==3){e2_add(c0,c0,n);e2_add(c1,c1,n);}
        if(mode==2){memcpy(a,c0,n*sizeof(*a));memcpy(b,c1,n*sizeof(*b));e2_add(a,lo,n);e2_add(b,hi,n);}
        else{if(!ex_sub(a,c0,hi,n)||!ex_sub(b,c1,lo,n))return 0;}
    }else{memcpy(a,lo,n*sizeof(*a));memcpy(b,hi,n*sizeof(*b));}
    z0=l2_round(a,n,frac,negative);z1=l2_round(b,n,frac,negative);
    if(z0.significand!=z1.significand||z0.sign_exponent!=z1.sign_exponent)return 0;
    *out=z0;return 1;
}
static int atan_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    uint64_t sig;int e,neg;unsigned i;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)||!v.significand){*out=v;return 1;}
    neg=negative80(v);sig=v.significand;e=effective_exp(v);
    while(!(sig&I80)){sig<<=1;--e;}
    if(is_inf80(v))e=BIAS80+1;
    /* |atan(x)-x|<|x|^3/3; for |x|<2^-33 round to x. */
    if(e<=-34){
        *out=v;st->exceptions=CM_EXT80_INEXACT;
        if(!exponent80(v)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)if(atan_enclosure(sig,e,neg,p[i],out)){
        st->exceptions|=CM_EXT80_INEXACT;return 1;
    }
    return 0;
}
int cm_ext80_atan(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return atan_impl(v,out,&st);
}

/* Bounded RNE atan2, preserving the original exact dyadic ratio.
 * Tiny direct angles are enclosed in a normalized scale so subnormal
 * rounding does not lose the ratio. atan(t)<t for t>0 is strict, which
 * resolves exact halfway ratios even when the decrement is below a unit. */
static cm_ext80 atan2_round_open(const uint32_t *a,unsigned n,unsigned frac,
                                  int exponent,int side){
    uint32_t endpoint[L2_MAX_LIMBS];unsigned i=n,j;int top,e,shift;
    while(i&&!a[i-1])--i;
    if(!i)return create(0,0,0);
    top=(int)((i-1u)*32u+highest_bit(a[i-1]));e=top-(int)frac+exponent;
    shift=e>=1-BIAS80?top-63:(int)frac-exponent-16445;
    if(shift>0&&shift-1<=top&&l2_getbit(a,(unsigned)shift-1u)){
        for(j=0;j<(unsigned)shift-1u;++j)if(l2_getbit(a,j))break;
        if(j==(unsigned)shift-1u){
            /* Fixed-point unit is far smaller than binary80 ulp here. */
            memcpy(endpoint,a,n*sizeof(*endpoint));
            if(side>0)l2_inc(endpoint,n);else l2_dec(endpoint,n);
            return e2_round_scaled(endpoint,n,frac,exponent);
        }
    }
    return e2_round_scaled(a,n,frac,exponent);
}
static int atan2_pi_bounds(unsigned factor,unsigned frac,uint32_t *lo,uint32_t *hi){
    unsigned k=frac/32u,n=k+1u;
    memset(lo,0,n*sizeof(*lo));memcpy(lo,atan_pi4_floor+32u-k,k*sizeof(*lo));
    memcpy(hi,lo,n*sizeof(*hi));l2_inc(hi,n);
    return ex_mul_small(lo,n,factor)&&ex_mul_small(hi,n,factor);
}
static int atan2_tiny_bounds(const uint32_t *qlo,const uint32_t *qhi,int delta,
                              unsigned frac,uint32_t *lo,uint32_t *hi){
    uint32_t slo[L2_MAX_LIMBS],shi[L2_MAX_LIMBS],a[L2_MAX_LIMBS],b[L2_MAX_LIMBS];
    uint32_t plo[L2_MAX_LIMBS],phi[L2_MAX_LIMBS],tlo[L2_MAX_LIMBS],thi[L2_MAX_LIMBS];
    unsigned k=frac/32u,n=k+1u,i;
    e2_mul_shift(a,qlo,qlo,k,0);e2_mul_shift(b,qhi,qhi,k,1);
    ex_shift_right(slo,a,n,(unsigned)(-2*delta),0);
    ex_shift_right(shi,b,n,(unsigned)(-2*delta),1);
    memcpy(lo,qlo,n*sizeof(*lo));memcpy(hi,qhi,n*sizeof(*hi));
    memcpy(plo,qlo,n*sizeof(*plo));memcpy(phi,qhi,n*sizeof(*phi));
    for(i=1;i<=frac+2u;++i){
        e2_mul_shift(plo,plo,slo,k,0);e2_mul_shift(phi,phi,shi,k,1);
        memcpy(tlo,plo,n*sizeof(*tlo));memcpy(thi,phi,n*sizeof(*thi));
        e2_div_small(tlo,n,2u*i+1u,0);e2_div_small(thi,n,2u*i+1u,1);
        if(i&1u){
            if(!ex_sub(lo,lo,thi,n)||!ex_sub(hi,hi,tlo,n))return 0;
        }else{e2_add(lo,tlo,n);e2_add(hi,thi,n);}
        if(e2_at_most_one_unit(thi,n)){
            if(i&1u)l2_inc(hi,n);else l2_dec(lo,n);
            if(ex_compare(hi,qhi,n)>0)memcpy(hi,qhi,n*sizeof(*hi));
            break;
        }
    }
    return i<=frac+2u&&ex_compare(lo,hi,n)<=0;
}
static int atan2_ratio_enclosure(uint64_t ns,uint64_t ds,int delta,int mode,
                                 unsigned frac,cm_ext80 *out){
    uint32_t num[L2_MAX_LIMBS]={0},den[L2_MAX_LIMBS]={0},one[L2_MAX_LIMBS]={0};
    uint32_t qlo[L2_MAX_LIMBS],qhi[L2_MAX_LIMBS],tlo[L2_MAX_LIMBS],thi[L2_MAX_LIMBS];
    uint32_t a[L2_MAX_LIMBS],b[L2_MAX_LIMBS],lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS];
    uint32_t c0[L2_MAX_LIMBS],c1[L2_MAX_LIMBS],half[L2_MAX_LIMBS]={0};
    unsigned k=frac/32u,n=k+1u;cm_ext80 z0,z1;
    one[k]=1u;half[k-1u]=UINT32_C(0x80000000);
    atan_dyadic(num,ns,0,frac);atan_dyadic(den,ds,0,frac);
    if(ns>ds){e2_add(den,den,n);++delta;}
    if(!ex_fraction(qlo,num,den,frac,0)||!ex_fraction(qhi,num,den,frac,1))return 0;
    if(mode==0&&delta<=-34){
        if(!atan2_tiny_bounds(qlo,qhi,delta,frac,lo,hi))return 0;
        z0=atan2_round_open(lo,n,frac,delta,1);
        z1=atan2_round_open(hi,n,frac,delta,-1);
    }else{
        ex_shift_right(tlo,qlo,n,(unsigned)-delta,0);
        ex_shift_right(thi,qhi,n,(unsigned)-delta,1);
        if(ex_compare(thi,half,n)<=0){
            if(!atan_small_bounds(tlo,thi,frac,lo,hi))return 0;
        }else{
            /* (1-t)/(1+t) is decreasing, t <= 1. */
            if(!ex_sub(num,one,thi,n))return 0;
            memcpy(den,one,n*sizeof(*den));e2_add(den,thi,n);
            if(!ex_fraction(a,num,den,frac,0))return 0;
            if(!ex_sub(num,one,tlo,n))return 0;
            memcpy(den,one,n*sizeof(*den));e2_add(den,tlo,n);
            if(!ex_fraction(b,num,den,frac,1))return 0;
            if(!atan_small_bounds(a,b,frac,tlo,thi))return 0;
            if(!atan2_pi_bounds(1u,frac,c0,c1))return 0;
            if(!ex_sub(lo,c0,thi,n)||!ex_sub(hi,c1,tlo,n))return 0;
        }
        if(mode){
            if(!atan2_pi_bounds(mode==3?4u:2u,frac,c0,c1))return 0;
            if(mode==2){
                memcpy(a,c0,n*sizeof(*a));memcpy(b,c1,n*sizeof(*b));
                e2_add(a,lo,n);e2_add(b,hi,n);
            }else if(!ex_sub(a,c0,hi,n)||!ex_sub(b,c1,lo,n))return 0;
        }else{memcpy(a,lo,n*sizeof(*a));memcpy(b,hi,n*sizeof(*b));}
        z0=l2_round(a,n,frac,0);z1=l2_round(b,n,frac,0);
    }
    if(z0.significand!=z1.significand||z0.sign_exponent!=z1.sign_exponent)return 0;
    *out=z0;return 1;
}
static int atan2_impl(cm_ext80 y,cm_ext80 x,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    uint64_t sy,sx;int ey,ex,swapped,mode,yn,xn;unsigned i,factor=0;
    uint32_t lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS];cm_ext80 z0,z1;
    if(!out||!cm_ext80_valid(y)||!cm_ext80_valid(x))return 0;
    if(is_nan80(y)){*out=y;return 1;}
    if(is_nan80(x)){*out=x;return 1;}
    yn=negative80(y);xn=negative80(x);
    if(!y.significand){if(!xn){*out=y;return 1;}factor=4;}
    else if(!x.significand)factor=2;
    else if(is_inf80(y))factor=is_inf80(x)?(xn?3u:1u):2u;
    else if(is_inf80(x)){if(!xn){*out=create(0,0,yn);return 1;}factor=4;}
    if(factor){
        for(i=0;i<sizeof(p)/sizeof(p[0]);++i){
            if(!atan2_pi_bounds(factor,p[i],lo,hi))return 0;
            z0=l2_round(lo,p[i]/32u+1u,p[i],yn);
            z1=l2_round(hi,p[i]/32u+1u,p[i],yn);
            if(z0.significand==z1.significand&&z0.sign_exponent==z1.sign_exponent){
                *out=z0;st->exceptions|=CM_EXT80_INEXACT;return 1;
            }
        }
        return 0;
    }
    sy=y.significand;sx=x.significand;ey=effective_exp(y);ex=effective_exp(x);
    while(!(sy&I80)){sy<<=1;--ey;}
    while(!(sx&I80)){sx<<=1;--ex;}
    swapped=ey>ex||(ey==ex&&sy>sx);
    mode=xn?(swapped?2:3):(swapped?1:0);
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i){
        if(atan2_ratio_enclosure(swapped?sx:sy,swapped?sy:sx,swapped?ex-ey:ey-ex,mode,p[i],&z0)){
            *out=create(z0.significand,exponent80(z0),yn);
            st->exceptions|=CM_EXT80_INEXACT;
            if(!exponent80(z0)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
            return 1;
        }
    }
    return 0;
}
int cm_ext80_atan2(cm_ext80 y,cm_ext80 x,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return atan2_impl(y,x,out,&st);
}

/* Directed fixed-point square root via the integer restoring algorithm.
 * Treat the input as an integer a and the radicand as a*2^frac. */
static int inverse_sqrt_bound(uint32_t *out,const uint32_t *a,unsigned frac,int up){
    uint32_t rem[L2_MAX_LIMBS]={0},trial[L2_MAX_LIMBS];unsigned k=frac/32u,n=k+1u,i,pos,pair,j;
    if(frac>L2_MAX_FRACTION||(frac%32u))return 0;
    memset(out,0,L2_MAX_LIMBS*sizeof(*out));
    for(i=frac+1u;i;){
        --i;pos=2u*i;pair=0;
        for(j=0;j<2u;++j)if(pos+j>=frac&&pos+j-frac<32u*n)
            pair|=l2_getbit(a,pos+j-frac)<<j;
        e2_add(rem,rem,n);e2_add(rem,rem,n);rem[0]|=pair;
        memcpy(trial,out,n*sizeof(*trial));e2_add(trial,trial,n);e2_add(trial,trial,n);trial[0]|=1u;
        e2_add(out,out,n);
        if(ex_compare(rem,trial,n)>=0){(void)ex_sub(rem,rem,trial,n);out[0]|=1u;}
    }
    if(up){for(i=0;i<n;++i)if(rem[i]){l2_inc(out,n);break;}}
    return 1;
}
static void inverse_dyadic_bounds(uint32_t *lo,uint32_t *hi,uint64_t sig,int e,unsigned frac){
    unsigned n=frac/32u+1u,i;int pos,sticky=0;
    memset(lo,0,n*sizeof(*lo));
    for(i=0;i<64u;++i)if((sig>>i)&1u){
        pos=(int)frac+e-63+(int)i;
        if(pos>=0)lo[(unsigned)pos/32u]|=UINT32_C(1)<<((unsigned)pos%32u);
        else sticky=1;
    }
    memcpy(hi,lo,n*sizeof(*hi));if(sticky)l2_inc(hi,n);
}
/* Positive ratio in [0,1], using the same certified pi/4 bounds as atan2.
 * Neither a rounded division nor a rounded binary80 square root is used. */
static int inverse_acute_bounds(const uint32_t *tlo,const uint32_t *thi,unsigned frac,
                                 uint32_t *lo,uint32_t *hi){
    uint32_t half[L2_MAX_LIMBS]={0},one[L2_MAX_LIMBS]={0};
    uint32_t a[L2_MAX_LIMBS],b[L2_MAX_LIMBS],num[L2_MAX_LIMBS],den[L2_MAX_LIMBS];
    uint32_t al[L2_MAX_LIMBS],ah[L2_MAX_LIMBS],c0[L2_MAX_LIMBS],c1[L2_MAX_LIMBS];
    unsigned k=frac/32u,n=k+1u;
    one[k]=1u;half[k-1u]=UINT32_C(0x80000000);
    if(ex_compare(thi,half,n)<=0)return atan_small_bounds(tlo,thi,frac,lo,hi);
    if(!ex_sub(num,one,thi,n))return 0;
    memcpy(den,one,n*sizeof(*den));e2_add(den,thi,n);
    if(!ex_fraction(a,num,den,frac,0))return 0;
    if(!ex_sub(num,one,tlo,n))return 0;
    memcpy(den,one,n*sizeof(*den));e2_add(den,tlo,n);
    if(!ex_fraction(b,num,den,frac,1))return 0;
    if(!atan_small_bounds(a,b,frac,al,ah)||!atan2_pi_bounds(1u,frac,c0,c1))return 0;
    return ex_sub(lo,c0,ah,n)&&ex_sub(hi,c1,al,n);
}
static int inverse_trig_enclosure(uint64_t sig,int e,int neg,int acos_mode,unsigned frac,cm_ext80 *out){
    uint32_t xlo[L2_MAX_LIMBS],xhi[L2_MAX_LIMBS],slo[L2_MAX_LIMBS],shi[L2_MAX_LIMBS];
    uint32_t a[L2_MAX_LIMBS],b[L2_MAX_LIMBS],rlo[L2_MAX_LIMBS],rhi[L2_MAX_LIMBS];
    uint32_t tlo[L2_MAX_LIMBS],thi[L2_MAX_LIMBS],one[L2_MAX_LIMBS]={0};
    uint32_t c0[L2_MAX_LIMBS],c1[L2_MAX_LIMBS],lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS];
    unsigned k=frac/32u,n=k+1u;int swapped,mode;cm_ext80 z0,z1;
    one[k]=1u;
    inverse_dyadic_bounds(xlo,xhi,sig,e,frac);
    e2_mul_shift(slo,xlo,xlo,k,0);e2_mul_shift(shi,xhi,xhi,k,1);
    if(!ex_sub(a,one,shi,n)||!ex_sub(b,one,slo,n))return 0;
    if(!inverse_sqrt_bound(rlo,a,frac,0)||!inverse_sqrt_bound(rhi,b,frac,1))return 0;
    if(ex_compare(xhi,rlo,n)<=0)swapped=0;
    else if(ex_compare(rhi,xlo,n)<=0)swapped=1;
    else return 0; /* refine in the vicinity of 1/sqrt(2) */
    if(!ex_fraction(tlo,swapped?rlo:xlo,swapped?xhi:rhi,frac,0)||
       !ex_fraction(thi,swapped?rhi:xhi,swapped?xlo:rlo,frac,1))return 0;
    if(!inverse_acute_bounds(tlo,thi,frac,lo,hi))return 0;
    /* mode 0 = acute; 1 = pi/2-acute; 2 = pi/2+acute; 3 = pi-acute */
    mode=acos_mode?(neg?(swapped?3:2):(swapped?0:1)):(swapped?1:0);
    if(mode){
        if(!atan2_pi_bounds(mode==3?4u:2u,frac,c0,c1))return 0;
        if(mode==2){memcpy(a,c0,n*sizeof(*a));memcpy(b,c1,n*sizeof(*b));e2_add(a,lo,n);e2_add(b,hi,n);}
        else if(!ex_sub(a,c0,hi,n)||!ex_sub(b,c1,lo,n))return 0;
    }else{memcpy(a,lo,n*sizeof(*a));memcpy(b,hi,n*sizeof(*b));}
    z0=l2_round(a,n,frac,!acos_mode&&neg);z1=l2_round(b,n,frac,!acos_mode&&neg);
    if(z0.significand!=z1.significand||z0.sign_exponent!=z1.sign_exponent)return 0;
    *out=z0;return 1;
}
static int inverse_trig_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st,int acos_mode){
    static const unsigned p[]={160u,256u,512u,1024u};
    uint64_t sig;int e,neg;unsigned factor=0,i;
    uint32_t lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS];cm_ext80 z0,z1;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)){*out=v;return 1;}
    neg=negative80(v);
    if(!v.significand){if(!acos_mode){*out=v;return 1;}factor=2;}
    else if(is_inf80(v)||exponent80(v)>BIAS80||
            (exponent80(v)==BIAS80&&v.significand>I80)){
        *out=invalid_nan80();st->exceptions=CM_EXT80_INVALID;st->error=CM_EXT80_ERROR_DOMAIN;return 1;
    }else if(exponent80(v)==BIAS80){
        if(acos_mode&&!neg){*out=create(0,0,0);return 1;}
        factor=acos_mode?4u:2u;
    }
    if(factor){
        for(i=0;i<sizeof(p)/sizeof(p[0]);++i){
            if(!atan2_pi_bounds(factor,p[i],lo,hi))return 0;
            z0=l2_round(lo,p[i]/32u+1u,p[i],!acos_mode&&neg);
            z1=l2_round(hi,p[i]/32u+1u,p[i],!acos_mode&&neg);
            if(z0.significand==z1.significand&&z0.sign_exponent==z1.sign_exponent){
                *out=z0;st->exceptions=CM_EXT80_INEXACT;return 1;
            }
        }
        return 0;
    }
    sig=v.significand;e=effective_exp(v);while(!(sig&I80)){sig<<=1;--e;}
    /* asin(x)-x <= x^3/(3*(1-x*x)) for 0<x<2^-33; below half ulp. */
    if(!acos_mode&&e<=-34){
        *out=v;st->exceptions=CM_EXT80_INEXACT;
        if(!exponent80(v)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)if(inverse_trig_enclosure(sig,e,neg,acos_mode,p[i],out)){
        st->exceptions=CM_EXT80_INEXACT;return 1;
    }
    return 0;
}
int cm_ext80_asin(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return inverse_trig_impl(v,out,&st,0);
}
int cm_ext80_acos(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return inverse_trig_impl(v,out,&st,1);
}

/* Portable sin/cos: reduce the full finite binary80 input with a certified
 * 18432-bit floor of 2/pi (Payne-Hanek style). The product bounds differ
 * by the original significand, so even max-exponent reduction retains
 * > 2048 fractional guard bits. Refuse an uncertain integer/quadrant.
 * Series on |r| <= pi/4 have outward integer bounds and alternating tails.
 * Commit only matching RNE endpoints, never approximate via host libm. */
#define TRIG_RECIP_BITS 18432u
#define TRIG_RECIP_WORDS (TRIG_RECIP_BITS/32u)
#define TRIG_PRODUCT_WORDS (TRIG_RECIP_WORDS+4u)
static const uint32_t trig_recip[TRIG_RECIP_WORDS]={
#include "extended80_trig_table.h"
};
static unsigned trig_bit(const uint32_t *a,unsigned bit){
    return bit<TRIG_PRODUCT_WORDS*32u?l2_getbit(a,bit):0u;
}
static void trig_products(uint64_t sig,uint32_t *lo,uint32_t *hi){
    unsigned i,j;uint32_t s[2]={(uint32_t)sig,(uint32_t)(sig>>32)};
    memset(lo,0,TRIG_PRODUCT_WORDS*sizeof(*lo));
    for(j=0;j<2u;++j){
        uint64_t carry=0;
        for(i=0;i<TRIG_RECIP_WORDS;++i){
            uint64_t v=(uint64_t)trig_recip[i]*s[j]+lo[i+j]+carry;
            lo[i+j]=(uint32_t)v;carry=v>>32;
        }
        lo[i+j]=(uint32_t)carry;
    }
    memcpy(hi,lo,TRIG_PRODUCT_WORDS*sizeof(*hi));
    /* hi = sig*(floor(2^K * 2/pi)+1). */
    {
        uint64_t c=(uint64_t)hi[0]+s[0];
        hi[0]=(uint32_t)c;c=(c>>32)+(uint64_t)hi[1]+s[1];
        hi[1]=(uint32_t)c;c>>=32;
        for(i=2u;c&&i<TRIG_PRODUCT_WORDS;++i){
            c+=hi[i];hi[i]=(uint32_t)c;c>>=32;
        }
    }
}
static void trig_fraction(const uint32_t *a,unsigned point,unsigned frac,
                          uint32_t *out,int upward){
    unsigned i,n=frac/32u+1u;
    memset(out,0,n*sizeof(*out));
    /* point >= 2112 for all supported input exponents. */
    for(i=0;i<frac;++i)
        if(trig_bit(a,point-frac+i))out[i/32u]|=UINT32_C(1)<<(i%32u);
    if(upward)
        for(i=0;i<point-frac&&i<TRIG_PRODUCT_WORDS*32u;++i)
            if(trig_bit(a,i)){l2_inc(out,n);break;}
}
static int trig_reduce(const uint32_t *lo,const uint32_t *hi,unsigned point,
                       unsigned frac,uint32_t *anglelo,uint32_t *anglehi,
                       unsigned *quadrant,int *negative){
    unsigned i,k=frac/32u,n=k+1u,half;
    uint32_t a[L2_MAX_LIMBS],b[L2_MAX_LIMBS],c[L2_MAX_LIMBS],d[L2_MAX_LIMBS];
    uint32_t one[L2_MAX_LIMBS]={0};
    /* The full integer part (not just its low two bits) must agree. */
    for(i=point;i<TRIG_PRODUCT_WORDS*32u;++i)
        if(trig_bit(lo,i)!=trig_bit(hi,i))return 0;
    half=trig_bit(lo,point-1u);
    if(half!=trig_bit(hi,point-1u))return 0;
    *quadrant=(trig_bit(lo,point)+2u*trig_bit(lo,point+1u)+half)&3u;
    *negative=(int)half;
    trig_fraction(lo,point,frac,a,0);trig_fraction(hi,point,frac,b,1);
    if(half){
        one[k]=1u;
        if(!ex_sub(c,one,b,n)||!ex_sub(d,one,a,n))return 0;
        memcpy(a,c,n*sizeof(*a));memcpy(b,d,n*sizeof(*b));
    }
    if(!atan2_pi_bounds(2u,frac,c,d))return 0;
    e2_mul_shift(anglelo,a,c,k,0);e2_mul_shift(anglehi,b,d,k,1);
    return ex_compare(anglelo,anglehi,n)<=0;
}
static void trig_sub_clamp(uint32_t *a,const uint32_t *b,unsigned n){
    if(ex_compare(a,b,n)<0)memset(a,0,n*sizeof(*a));
    else (void)ex_sub(a,a,b,n);
}
static int trig_series(const uint32_t *a,const uint32_t *b,unsigned frac,
                       int cosine,uint32_t *lo,uint32_t *hi){
    unsigned k=frac/32u,n=k+1u,j;
    uint32_t sl[L2_MAX_LIMBS],sh[L2_MAX_LIMBS],tl[L2_MAX_LIMBS],th[L2_MAX_LIMBS];
    uint32_t one[L2_MAX_LIMBS]={0};
    one[k]=1u;
    e2_mul_shift(sl,a,a,k,0);e2_mul_shift(sh,b,b,k,1);
    memcpy(lo,cosine?one:a,n*sizeof(*lo));memcpy(hi,cosine?one:b,n*sizeof(*hi));
    memcpy(tl,lo,n*sizeof(*tl));memcpy(th,hi,n*sizeof(*th));
    for(j=1;j<=frac+2u;++j){
        unsigned div=(2u*j)*(cosine?2u*j-1u:2u*j+1u);
        e2_mul_shift(tl,tl,sl,k,0);e2_mul_shift(th,th,sh,k,1);
        e2_div_small(tl,n,div,0);e2_div_small(th,n,div,1);
        if(j&1u){
            trig_sub_clamp(lo,th,n);
            if(!ex_sub(hi,hi,tl,n))return 0;
        }else{e2_add(lo,tl,n);e2_add(hi,th,n);}
        if(e2_at_most_one_unit(th,n)){
            if(j&1u)l2_inc(hi,n);
            else{
                uint32_t unit[L2_MAX_LIMBS]={1};
                trig_sub_clamp(lo,unit,n);
            }
            if(ex_compare(hi,one,n)>0)memcpy(hi,one,n*sizeof(*hi));
            return ex_compare(lo,hi,n)<=0;
        }
    }
    return 0;
}
/* Tangent uses the two unrounded reduced intervals. Normalize the upper
 * quotient to <=1 using a common binary exponent, then outward-divide
 * both endpoints. No rounded sine or cosine intermediate is used. */
static int trig_ratio(const uint32_t *a,const uint32_t *b,unsigned frac,
                      int reciprocal,cm_ext80 *z0,cm_ext80 *z1){
    uint32_t sl[L2_MAX_LIMBS],sh[L2_MAX_LIMBS],cl[L2_MAX_LIMBS],ch[L2_MAX_LIMBS];
    uint32_t lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS];
    uint32_t *nl,*nh,*dl,*dh;
    unsigned k=frac/32u,n=k+1u,i;int e=0;
    if(!trig_series(a,b,frac,0,sl,sh)||!trig_series(a,b,frac,1,cl,ch))return 0;
    nl=reciprocal?cl:sl;nh=reciprocal?ch:sh;
    dl=reciprocal?sl:cl;dh=reciprocal?sh:ch;
    for(i=0;i<n;++i)if(dl[i])break;
    if(i==n)return 0;
    while(ex_compare(nh,dl,n)>0){
        /* A wide enclosure cannot be certified at this precision.
         * Bound integer limbs before doubling (also for ex_fraction). */
        if(dh[k]>=2u||e>=(int)frac+1)return 0;
        e2_add(dl,dl,n);e2_add(dh,dh,n);++e;
    }
    if(!ex_fraction(lo,nl,dh,frac,0)||!ex_fraction(hi,nh,dl,frac,1))return 0;
    *z0=e2_round_scaled(lo,n,frac,e);*z1=e2_round_scaled(hi,n,frac,e);
    return 1;
}
static int trig_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st,int mode){
    int cosine=mode==1;
    static const unsigned precisions[]={160u,256u,512u,1024u};
    uint32_t pl[TRIG_PRODUCT_WORDS],ph[TRIG_PRODUCT_WORDS];
    uint32_t a[L2_MAX_LIMBS],b[L2_MAX_LIMBS],lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS];
    unsigned p,i,q,n,point;int exp,rnegative,negative,series_cos;
    cm_ext80 z0,z1;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)){*out=v;return 1;}
    if(is_inf80(v)){
        *out=invalid_nan80();st->exceptions=CM_EXT80_INVALID;st->error=CM_EXT80_ERROR_DOMAIN;return 1;
    }
    if(!v.significand){*out=cosine?create(I80,BIAS80,0):v;return 1;}
    exp=effective_exp(v);
    /* Small inputs: sin/tan round to input, cos to 1. These inequalities
     * cover the smaller predecessor spacing of exact powers of two. */
    if(exp<=-34){
        *out=cosine?create(I80,BIAS80,0):v;st->exceptions=CM_EXT80_INEXACT;
        if(!cosine&&!exponent80(v)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    point=(unsigned)((int)TRIG_RECIP_BITS+63-exp);
    trig_products(v.significand,pl,ph);
    for(i=0;i<sizeof(precisions)/sizeof(precisions[0]);++i){
        p=precisions[i];n=p/32u+1u;
        if(!trig_reduce(pl,ph,point,p,a,b,&q,&rnegative))return 0;
        if(mode==2){
            negative=rnegative^(int)(q&1u)^negative80(v);
            if(!trig_ratio(a,b,p,(int)(q&1u),&z0,&z1))continue;
            if(negative){z0.sign_exponent|=S80;z1.sign_exponent|=S80;}
        }else{
        if(cosine){
            series_cos=(q&1u)==0;
            negative=q==2u||(q==1u&&!rnegative)||(q==3u&&rnegative);
        }else{
            series_cos=(q&1u)!=0;
            negative=(q==3u||(q==0u&&rnegative)||(q==2u&&!rnegative))^negative80(v);
        }
        if(!trig_series(a,b,p,series_cos,lo,hi))continue;
        z0=l2_round(lo,n,p,negative);z1=l2_round(hi,n,p,negative);
        }
        /* A nonzero rational argument cannot yield exactly zero. Do not
         * infer a tiny nonzero result from a collapsed zero enclosure. */
        if(z0.significand&&z0.significand==z1.significand&&z0.sign_exponent==z1.sign_exponent){
            *out=z0;st->exceptions=CM_EXT80_INEXACT;return 1;
        }
    }
    return 0;
}
int cm_ext80_sin(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return trig_impl(v,out,&st,0);
}
int cm_ext80_cos(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return trig_impl(v,out,&st,1);
}
int cm_ext80_tan(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return trig_impl(v,out,&st,2);
}

/* Portable bounded RNE pow. Decompose exactly representable dyadics into
 * odd integer and power of two. Resolve exact rational roots, exact
 * dyadic results and halfway cases without a transcendental approximation.
 * Other positive magnitudes use outward log2 * exact y and exp2 intervals.
 * No rounded log2, host floating point, or rounded multiply intermediate. */
static int pow_integer_kind(cm_ext80 y){
    int e=effective_exp(y);
    unsigned shift;
    if(!y.significand)return 2; /* even */
    if(is_inf80(y)||is_nan80(y)||e<0)return 0;
    if(e>63)return 2;
    shift=(unsigned)(63-e);
    if(shift&&(y.significand&((UINT64_C(1)<<shift)-1u)))return 0;
    return (y.significand>>shift)&1u?1:2;
}
static uint64_t pow_exact_sqrt(uint64_t m){
    uint64_t r=0,c;int i;
    for(i=31;i>=0;--i){
        c=r|(UINT64_C(1)<<i);
        if(c<=m/c)r=c;
    }
    return r*r==m?r:0;
}
static void pow_range(int small,int negative,cm_ext80 *out,cm_ext80_status *st){
    *out=small?create(0,0,negative):infinity80(negative);
    st->exceptions=(small?CM_EXT80_UNDERFLOW:CM_EXT80_OVERFLOW)|CM_EXT80_INEXACT;
    st->error=CM_EXT80_ERROR_RANGE;
}
static void pow_status_range(cm_ext80_status *st){
    if(st->exceptions&(CM_EXT80_UNDERFLOW|CM_EXT80_OVERFLOW))st->error=CM_EXT80_ERROR_RANGE;
}
/* Exact dyadic path, including a complete 128-bit odd integer. For
 * non-dyadic real or very large odd powers, continue to the interval path. */
static int pow_dyadic(cm_ext80 x,cm_ext80 y,int negative,cm_ext80 *out,cm_ext80_status *st){
    uint64_t m=x.significand,n=y.significand;
    int a=effective_exp(x)-63,b=effective_exp(y)-63;
    int k,E;unsigned int i,count;
    wide80 v={0,1},lo,hi;
    while(!(m&1u)){m>>=1;++a;}
    while(!(n&1u)){n>>=1;++b;}
    if(b<0){
        k=-b;
        if(k>=15){if(a||m!=1u)return 0;}
        else{
            int d=1<<k;
            if(a%d)return 0;
            a/=d;
        }
        if(m!=1u){
            if(k>=6)return 0;
            while(k--){m=pow_exact_sqrt(m);if(!m)return 0;}
        }
        b=0;
    }
    /* If the root is a power of two, compute its *exact* final exponent.
     * Bound before shifting a potentially enormous integer exponent. */
    if(m==1u){
        if(!a){*out=create(I80,BIAS80,negative);return 1;}
        if(b>=15||n>(UINT64_C(32768)>>b)){
            pow_range((a<0)^negative80(y),negative,out,st);return 1;
        }
        n<<=(unsigned)b;
        if(n>UINT64_C(32768)/(unsigned)(a<0?-a:a)){
            pow_range((a<0)^negative80(y),negative,out,st);return 1;
        }
        E=a*(int)n;if(negative80(y))E=-E;
        if(E>BIAS80||E< -16445){pow_range(E<0,negative,out,st);return 1;}
        if(E>=1-BIAS80)*out=create(I80,(unsigned)(E+BIAS80),negative);
        else *out=create(UINT64_C(1)<<(unsigned)(E+16445),0,negative);
        return 1;
    }
    if(negative80(y)||b>=7||n>(UINT64_C(127)>>b))return 0;
    count=(unsigned)(n<<(unsigned)b);
    for(i=0;i<count;++i){
        lo=wide_mul(v.lo,m);hi=wide_mul(v.hi,m);
        if(hi.hi||UINT64_MAX-hi.lo<lo.hi)return 0;
        v.hi=lo.hi+hi.lo;v.lo=lo.lo;
    }
    E=a*(int)count+127;
    while(!(v.hi&I80)){v=shift_left_one(v);--E;}
    *out=normalize_round(v,E,negative,&st->exceptions);
    pow_status_range(st);return 1;
}
static int pow_enclosure(uint64_t xs,int xe,uint64_t ys,int ye,int small,int negative,
                         unsigned frac,cm_ext80 *out,cm_ext80_status *st){
    uint32_t lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS],qlo[L2_MAX_LIMBS],qhi[L2_MAX_LIMBS];
    uint32_t y[L2_MAX_LIMBS]={0},a[L2_MAX_LIMBS]={0},b[L2_MAX_LIMBS]={0};
    uint32_t lnlo[L2_MAX_LIMBS]={0},lnhi[L2_MAX_LIMBS]={0},one[L2_MAX_LIMBS]={0};
    unsigned k=frac/32u,n=k+1u,limit=small?16446u:16384u;int i,e;
    cm_ext80 result;
    if(!l2_bounds(xs,xe,frac,lo,hi))return 0;
    atan_dyadic(y,ys,0,frac);
    e2_mul_shift(qlo,lo,y,k,0);e2_mul_shift(qhi,hi,y,k,1);
    if(ye<0){
        ex_shift_right(lo,qlo,n,(unsigned)-ye,0);
        ex_shift_right(hi,qhi,n,(unsigned)-ye,1);
    }else{
        memcpy(lo,qlo,n*sizeof(*lo));memcpy(hi,qhi,n*sizeof(*hi));
        for(i=0;i<ye;++i){
            if(lo[k]>=limit){pow_range(small,negative,out,st);return 1;}
            if(hi[k]>=limit)return 0;
            e2_add(lo,lo,n);e2_add(hi,hi,n);
        }
    }
    if(lo[k]>=limit){pow_range(small,negative,out,st);return 1;}
    if(hi[k]>=limit||lo[k]!=hi[k])return 0;
    e=small?-(int)lo[k]-1:(int)lo[k];
    lo[k]=hi[k]=0;one[k]=1u;
    if(small){
        if(!ex_sub(a,one,hi,n)||!ex_sub(b,one,lo,n))return 0;
    }else{memcpy(a,lo,n*sizeof(*a));memcpy(b,hi,n*sizeof(*b));}
    memcpy(lnlo,e2_ln2_floor+32u-k,k*sizeof(*lnlo));memcpy(lnhi,lnlo,n*sizeof(*lnhi));l2_inc(lnhi,n);
    e2_mul_shift(lo,a,lnlo,k,0);e2_mul_shift(hi,b,lnhi,k,1);
    if(!e2_residual_enclosure(lo,hi,e,frac,&result))return 0;
    result.sign_exponent|=negative?S80:0u;*out=result;
    st->exceptions=CM_EXT80_INEXACT;
    if(is_inf80(result))st->exceptions|=CM_EXT80_OVERFLOW;
    else if(!exponent80(result))st->exceptions|=CM_EXT80_UNDERFLOW;
    pow_status_range(st);return 1;
}
static int pow_impl(cm_ext80 x,cm_ext80 y,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    cm_ext80 one=create(I80,BIAS80,0),ax=x;
    uint64_t xs,ys;int kind,order,xneg,yn,negative,small,xe,ye;unsigned i;
    if(!out||!cm_ext80_valid(x)||!cm_ext80_valid(y))return 0;
    xneg=negative80(x);yn=negative80(y);
    ax.sign_exponent&=E80;
    if(!y.significand||(!xneg&&x.sign_exponent==BIAS80&&x.significand==I80)){
        *out=one;return 1;
    }
    if(is_nan80(x)||is_nan80(y)){*out=is_nan80(x)?x:y;return 1;}
    if(!cm_ext80_compare(ax,one,&order))return 0;
    if(is_inf80(y)){
        *out=order==0?one:((order<0)^yn)?create(0,0,0):infinity80(0);
        return 1;
    }
    kind=pow_integer_kind(y);negative=xneg&&kind==1;
    if(!x.significand){
        *out=yn?infinity80(negative):create(0,0,negative);
        if(yn){st->exceptions=CM_EXT80_DIVBYZERO;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    if(is_inf80(x)){*out=yn?create(0,0,negative):infinity80(negative);return 1;}
    if(xneg&&!kind){*out=invalid_nan80();st->exceptions=CM_EXT80_INVALID;st->error=CM_EXT80_ERROR_DOMAIN;return 1;}
    if(order==0){*out=create(I80,BIAS80,negative);return 1;}
    if(pow_dyadic(ax,y,negative,out,st))return 1;
    xs=ax.significand;ys=y.significand;xe=effective_exp(ax);ye=effective_exp(y);
    while(!(xs&I80)){xs<<=1;--xe;}while(!(ys&I80)){ys<<=1;--ye;}
    small=(order<0)^yn;
    /* Nearest nonunit binary80 magnitude has |log2(x)| > 2^-64.
     * Every finite binary80 magnitude has |log2(x)| < 2^15. */
    if(ye>=80){pow_range(small,negative,out,st);return 1;}
    if(ye<=-81){*out=create(I80,BIAS80,negative);st->exceptions=CM_EXT80_INEXACT;return 1;}
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)
        if(pow_enclosure(xs,xe,ys,ye,small,negative,p[i],out,st))return 1;
    return 0;
}
int cm_ext80_pow(cm_ext80 x,cm_ext80 y,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return pow_impl(x,y,out,&st);
}


/* Certified RNE erf, without host floating-point arithmetic. For 0 < x < 7,
 * erf(x)=(2/sqrt(pi))*x*sum_j (-1)^j x^(2j)/(j!*(2j+1)).
 * Separate positive/negative sums avoid signed cancellation. The decreasing
 * alternating tail is bounded after j>=64; each multiply/divide is outward.
 * Four integer limbs are sufficient for the shared central ERFC interval:
 * sum |terms| <= exp(64) < 2^93, including headroom for the recurrence.
 * Work in x's normalized scale, including subnormal inputs. Use a certified
 * floor of 2/sqrt(pi), independently verified by the integer test generator.
 * For x>=7, 0<erfc(x)<exp(-49)/(7 sqrt(pi))<2^-70; RNE gives exactly 1.
 * A finite result is accepted only when both endpoints round identically
 * and inexactness is independently separated from the encoded output.
 * All precision exhaustion and arithmetic overflow fail closed. */
static const uint32_t erf_two_sqrt_pi_floor[33]={
    UINT32_C(0xb9fed807), UINT32_C(0x31a7d235), UINT32_C(0x3d29a65a), UINT32_C(0xa0ea9681),
    UINT32_C(0x7503638e), UINT32_C(0x58591177), UINT32_C(0x6de5e4e5), UINT32_C(0xd73fd648),
    UINT32_C(0xb5b4e62d), UINT32_C(0xa4f46505), UINT32_C(0x7c2d6547), UINT32_C(0x2a45e5f2),
    UINT32_C(0xf6ff6af9), UINT32_C(0x3845e8fe), UINT32_C(0x489b8cbd), UINT32_C(0xa4ac3b98),
    UINT32_C(0xfffd84a2), UINT32_C(0xe9eedf0e), UINT32_C(0x91c394f0), UINT32_C(0x7a3e9ddc),
    UINT32_C(0xd98f35d7), UINT32_C(0x81806c12), UINT32_C(0xb24e1e22), UINT32_C(0x80eb39f0),
    UINT32_C(0x99cc4161), UINT32_C(0x7342b061), UINT32_C(0x587cea2e), UINT32_C(0x281341d7),
    UINT32_C(0xd7fd8688), UINT32_C(0xe3a914fe), UINT32_C(0x29b6d11a), UINT32_C(0x20dd7504),
    UINT32_C(0x00000001),
};
static int erf_add(uint32_t *a,const uint32_t *b,unsigned n){
    unsigned i;uint64_t carry=0;
    for(i=0;i<n;++i){uint64_t v=(uint64_t)a[i]+b[i]+carry;a[i]=(uint32_t)v;carry=v>>32;}
    return carry==0;
}
static int erf_mul(uint32_t *out,const uint32_t *a,const uint32_t *b,
                   unsigned k,unsigned n,int up){
    uint32_t p[2u*L2_MAX_LIMBS];unsigned i,j;int sticky=0;
    memset(p,0,2u*n*sizeof(*p));
    for(i=0;i<n;++i){
        uint64_t carry=0;
        for(j=0;j<n;++j){
            uint64_t v=(uint64_t)a[i]*b[j]+p[i+j]+carry;
            p[i+j]=(uint32_t)v;carry=v>>32;
        }
        p[i+n]=(uint32_t)carry;
    }
    for(i=k+n;i<2u*n;++i)if(p[i])return 0;
    for(i=0;i<k;++i)if(p[i])sticky=1;
    memcpy(out,p+k,n*sizeof(*out));
    if(up&&sticky){
        for(i=0;i<n;++i)if(++out[i])return 1;
        return 0;
    }
    return 1;
}
static int erf_bounds(uint64_t sig,int e,unsigned frac,uint32_t *lower,uint32_t *upper){
    uint32_t m[L2_MAX_LIMBS]={0},x[L2_MAX_LIMBS]={0};
    uint32_t xl[L2_MAX_LIMBS],xh[L2_MAX_LIMBS],sqlo[L2_MAX_LIMBS],sqhi[L2_MAX_LIMBS];
    uint32_t pl[L2_MAX_LIMBS]={0},ph[L2_MAX_LIMBS]={0};
    uint32_t poslo[L2_MAX_LIMBS]={0},poshi[L2_MAX_LIMBS]={0};
    uint32_t neglo[L2_MAX_LIMBS]={0},neghi[L2_MAX_LIMBS]={0};
    uint32_t tl[L2_MAX_LIMBS],th[L2_MAX_LIMBS],lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS];
    uint32_t cl[L2_MAX_LIMBS]={0},ch[L2_MAX_LIMBS]={0};
    unsigned k=frac/32u,n=k+4u,j;
    atan_dyadic(m,sig,0,frac);
    if(e>=0){
        atan_dyadic(x,sig,e,frac);
        if(!erf_mul(sqlo,x,x,k,n,0)||!erf_mul(sqhi,x,x,k,n,1))return 0;
    }else{
        if(!erf_mul(xl,m,m,k,n,0)||!erf_mul(xh,m,m,k,n,1))return 0;
        ex_shift_right(sqlo,xl,n,2u*(unsigned)(-e),0);
        ex_shift_right(sqhi,xh,n,2u*(unsigned)(-e),1);
    }
    pl[k]=ph[k]=poslo[k]=poshi[k]=1u;
    for(j=1;j<=frac+192u;++j){
        if(!erf_mul(pl,pl,sqlo,k,n,0)||!erf_mul(ph,ph,sqhi,k,n,1))return 0;
        e2_div_small(pl,n,j,0);e2_div_small(ph,n,j,1);
        memcpy(tl,pl,n*sizeof(*tl));memcpy(th,ph,n*sizeof(*th));
        e2_div_small(tl,n,2u*j+1u,0);e2_div_small(th,n,2u*j+1u,1);
        if(j&1u){if(!erf_add(neglo,tl,n)||!erf_add(neghi,th,n))return 0;}
        else{if(!erf_add(poslo,tl,n)||!erf_add(poshi,th,n))return 0;}
        if(j>=64u&&e2_at_most_one_unit(th,n))break;
    }
    if(j>frac+192u||!ex_sub(lo,poslo,neghi,n)||!ex_sub(hi,poshi,neglo,n))return 0;
    if(j&1u)l2_inc(hi,n);
    else if(e2_at_most_one_unit(lo,n)&&!lo[0])return 0;
    else l2_dec(lo,n);
    memcpy(cl,erf_two_sqrt_pi_floor+32u-k,(k+1u)*sizeof(*cl));
    memcpy(ch,cl,n*sizeof(*ch));l2_inc(ch,n);
    if(!erf_mul(lo,lo,m,k,n,0)||!erf_mul(hi,hi,m,k,n,1)||
       !erf_mul(lo,lo,cl,k,n,0)||!erf_mul(hi,hi,ch,k,n,1))return 0;
    if(ex_compare(lo,hi,n)>0)return 0;
    memcpy(lower,lo,n*sizeof(*lo));memcpy(upper,hi,n*sizeof(*hi));
    return 1;
}
/* Prove an interval's rounded value is not the exact value. The result's
 * scaled dyadic must lie strictly outside the certified mathematical bounds. */
static int erf_separated(const uint32_t *lo,const uint32_t *hi,unsigned n,
                         unsigned frac,int scale,cm_ext80 z){
    uint32_t target[L2_MAX_LIMBS]={0};
    int shift=(int)frac+effective_exp(z)-63-scale,bit;unsigned i;
    for(i=0;i<64u;++i)if((z.significand>>i)&1u){
        bit=shift+(int)i;
        if(bit<0||bit>=(int)(32u*n))return 0;
        target[(unsigned)bit/32u]|=UINT32_C(1)<<((unsigned)bit%32u);
    }
    return ex_compare(lo,target,n)>0||ex_compare(hi,target,n)<0;
}
static int erf_enclosure(uint64_t sig,int e,unsigned frac,cm_ext80 *out){
    uint32_t lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS];
    unsigned n=frac/32u+4u;cm_ext80 z0,z1;
    if(!erf_bounds(sig,e,frac,lo,hi))return 0;
    z0=e2_round_scaled(lo,n,frac,e);z1=e2_round_scaled(hi,n,frac,e);
    if(z0.significand!=z1.significand||z0.sign_exponent!=z1.sign_exponent)return 0;
    /* |erf(x)|<1 strictly at every finite x. */
    if(!(z0.sign_exponent==BIAS80&&z0.significand==I80)&&
       !erf_separated(lo,hi,n,frac,e,z0))return 0;
    *out=z0;return 1;
}
static int erf_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    unsigned i;int e,neg;uint64_t sig;cm_ext80 z;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)||!v.significand){*out=v;return 1;}
    neg=negative80(v);
    if(is_inf80(v)){*out=create(I80,BIAS80,neg);return 1;}
    sig=v.significand;e=effective_exp(v);while(!(sig&I80)){sig<<=1;--e;}
    if(e>=3||(e==2&&sig>=UINT64_C(0xe000000000000000))){
        *out=create(I80,BIAS80,neg);st->exceptions=CM_EXT80_INEXACT;return 1;
    }
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i)if(erf_enclosure(sig,e,p[i],&z)){
        z.sign_exponent|=neg?S80:0u;*out=z;st->exceptions=CM_EXT80_INEXACT;
        if(!exponent80(z)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
        return 1;
    }
    return 0;
}
int cm_ext80_erf(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return erf_impl(v,out,&st);
}


/* Central erfc uses the *unrounded* erf interval.  For positive x, subtract
 * from 1 with reversed endpoints; for negative x, add to 1.  The bound
 * computation is shared but not a subtraction from a rounded erf result. */
static int erfc_central(uint64_t sig,int e,int neg,unsigned frac,cm_ext80 *out){
    uint32_t lo[L2_MAX_LIMBS],hi[L2_MAX_LIMBS],a[L2_MAX_LIMBS],b[L2_MAX_LIMBS];
    uint32_t one[L2_MAX_LIMBS]={0};unsigned k=frac/32u,n=k+4u;cm_ext80 z0,z1;
    if(!erf_bounds(sig,e,frac,lo,hi))return 0;
    if(e<0){
        ex_shift_right(a,lo,n,(unsigned)-e,0);ex_shift_right(b,hi,n,(unsigned)-e,1);
    }else{
        memcpy(a,lo,n*sizeof(*a));memcpy(b,hi,n*sizeof(*b));
        if(!ex_mul_small(a,n,1u<<(unsigned)e)||!ex_mul_small(b,n,1u<<(unsigned)e))return 0;
    }
    one[k]=1u;
    if(neg){
        memcpy(lo,one,n*sizeof(*lo));memcpy(hi,one,n*sizeof(*hi));
        if(!erf_add(lo,a,n)||!erf_add(hi,b,n))return 0;
    }else if(!ex_sub(lo,one,b,n)||!ex_sub(hi,one,a,n))return 0;
    z0=l2_round(lo,n,frac,0);z1=l2_round(hi,n,frac,0);
    if(z0.significand!=z1.significand||z0.sign_exponent!=z1.sign_exponent||!z0.significand)return 0;
    /* erfc(x) differs strictly from 1 for x!=0 and from 2 at finite x. */
    if(!(z0.significand==I80&&(z0.sign_exponent==BIAS80||z0.sign_exponent==BIAS80+1u))&&
       !erf_separated(lo,hi,n,frac,0,z0))return 0;
    *out=z0;return 1;
}
/* For x>=8, repeated integration by parts in the Gaussian tail yields
 * erfc(x)=exp(-x*x)/(sqrt(pi)*x) * T,
 * T=1-1/(2*x*x)+3/(2*x*x)^2-15/(2*x*x)^3+...
 * Omitted remainder has the sign of the next term and magnitude no larger
 * than it, by the positive integral remainder. Stop before terms increase,
 * or earlier when the current term is one fixed-point unit. The bound is
 * kept relative to exp(-x*x), avoiding cancellation and subnormal double
 * rounding. No rounded binary80 square, exp or erf is used. */
static int erfc_tail(uint64_t sig,int e,unsigned frac,cm_ext80 *out){
    uint32_t x[L2_MAX_LIMBS]={0},sq[L2_MAX_LIMBS],one[L2_MAX_LIMBS]={0},twosq[L2_MAX_LIMBS];
    uint32_t qlo[L2_MAX_LIMBS],qhi[L2_MAX_LIMBS],l0[L2_MAX_LIMBS]={0},l1[L2_MAX_LIMBS]={0};
    uint32_t rlo[L2_MAX_LIMBS],rhi[L2_MAX_LIMBS],elo[L2_MAX_LIMBS],ehi[L2_MAX_LIMBS];
    uint32_t il[L2_MAX_LIMBS],ih[L2_MAX_LIMBS],tl[L2_MAX_LIMBS]={0},th[L2_MAX_LIMBS]={0};
    uint32_t lo[L2_MAX_LIMBS]={0},hi[L2_MAX_LIMBS]={0},cl[L2_MAX_LIMBS]={0},ch[L2_MAX_LIMBS]={0};
    unsigned k=frac/32u,n=k+1u,j,cap,m;int exponent;cm_ext80 z0,z1;
    one[k]=1;atan_dyadic(x,sig,e,frac);
    /* x is a dyadic with at most 64 significant bits, x^2 is exact at
       frac>=160 for this exponent range. Verify the directed endpoints. */
    e2_mul_shift(sq,x,x,k,0);e2_mul_shift(qhi,x,x,k,1);
    if(ex_compare(sq,qhi,n)!=0)return 0;
    memcpy(l0,e2_log2e_floor+32u-k,n*sizeof(*l0));memcpy(l1,l0,n*sizeof(*l1));l2_inc(l1,n);
    e2_mul_shift(qlo,sq,l0,k,0);e2_mul_shift(qhi,sq,l1,k,1);
    if(qlo[k]!=qhi[k])return 0;
    m=qlo[k]+1u;exponent=-(int)m;
    if(exponent< -16446){*out=create(0,0,0);return 1;}
    memset(l0,0,n*sizeof(*l0));memcpy(l0,e2_ln2_floor+32u-k,k*sizeof(*l0));memcpy(l1,l0,n*sizeof(*l1));l2_inc(l1,n);
    if(!ex_mul_small(l0,n,m)||!ex_mul_small(l1,n,m)||!ex_sub(rlo,l0,sq,n)||!ex_sub(rhi,l1,sq,n)||rlo[k]||rhi[k])return 0;
    if(!e2_residual_bounds(rlo,rhi,frac,elo,ehi))return 0;
    memcpy(twosq,sq,n*sizeof(*sq));
    if(!ex_mul_small(twosq,n,2u)||!ex_fraction(il,one,twosq,frac,0)||!ex_fraction(ih,one,twosq,frac,1))return 0;
    if(sq[k]<64u)return 0;
    cap=sq[k]-1u;if(cap>frac+2u)cap=frac+2u;
    lo[k]=hi[k]=tl[k]=th[k]=1u;
    for(j=1;j<=cap;++j){
        e2_mul_shift(tl,tl,il,k,0);e2_mul_shift(th,th,ih,k,1);
        if(!ex_mul_small(tl,n,2u*j-1u)||!ex_mul_small(th,n,2u*j-1u))return 0;
        if(j&1u){if(!ex_sub(lo,lo,th,n)||!ex_sub(hi,hi,tl,n))return 0;}
        else{e2_add(lo,tl,n);e2_add(hi,th,n);}
        if(j==cap||e2_at_most_one_unit(th,n))break;
    }
    /* Next term <= current for j<=floor(x*x)-1. Widen in tail direction. */
    if(j&1u)e2_add(hi,th,n);
    else if(!ex_sub(lo,lo,th,n))return 0;
    memcpy(cl,erf_two_sqrt_pi_floor+32u-k,n*sizeof(*cl));memcpy(ch,cl,n*sizeof(*ch));l2_inc(ch,n);
    e2_div_small(cl,n,2,0);e2_div_small(ch,n,2,1);
    if(!ex_fraction(il,one,x,frac,0)||!ex_fraction(ih,one,x,frac,1))return 0;
    e2_mul_shift(lo,lo,cl,k,0);e2_mul_shift(hi,hi,ch,k,1);
    e2_mul_shift(lo,lo,il,k,0);e2_mul_shift(hi,hi,ih,k,1);
    e2_mul_shift(lo,lo,elo,k,0);e2_mul_shift(hi,hi,ehi,k,1);
    if(ex_compare(lo,hi,n)>0)return 0;
    z0=e2_round_scaled(lo,n,frac,exponent);z1=e2_round_scaled(hi,n,frac,exponent);
    if(z0.significand!=z1.significand||z0.sign_exponent!=z1.sign_exponent)return 0;
    if(z0.significand&&!erf_separated(lo,hi,n,frac,exponent,z0))return 0;
    *out=z0;return 1;
}
static int erfc_impl(cm_ext80 v,cm_ext80 *out,cm_ext80_status *st){
    static const unsigned p[]={160u,256u,512u,1024u};
    unsigned i;int e,neg;uint64_t sig;cm_ext80 z;
    if(!out||!cm_ext80_valid(v))return 0;
    if(is_nan80(v)){*out=v;return 1;}
    if(!v.significand){*out=create(I80,BIAS80,0);return 1;}
    neg=negative80(v);
    if(is_inf80(v)){*out=neg?create(I80,BIAS80+1u,0):create(0,0,0);return 1;}
    sig=v.significand;e=effective_exp(v);while(!(sig&I80)){sig<<=1;--e;}
    /* |erf(x)| <= (2/sqrt(pi))*|x| < 2^-65 for e<=-67. */
    if(e<=-67){*out=create(I80,BIAS80,0);st->exceptions=CM_EXT80_INEXACT;return 1;}
    if(neg&&(e>=3||(e==2&&sig>=UINT64_C(0xe000000000000000)))){
        *out=create(I80,BIAS80+1u,0);st->exceptions=CM_EXT80_INEXACT;return 1;
    }
    if(!neg&&e>=7){*out=create(0,0,0);st->exceptions=CM_EXT80_UNDERFLOW|CM_EXT80_INEXACT;st->error=CM_EXT80_ERROR_RANGE;return 1;}
    for(i=0;i<sizeof(p)/sizeof(p[0]);++i){
        if(e>=3?erfc_tail(sig,e,p[i],&z):erfc_central(sig,e,neg,p[i],&z)){
            *out=z;st->exceptions=CM_EXT80_INEXACT;
            if(!exponent80(z)){st->exceptions|=CM_EXT80_UNDERFLOW;st->error=CM_EXT80_ERROR_RANGE;}
            return 1;
        }
    }
    return 0;
}
int cm_ext80_erfc(cm_ext80 v,cm_ext80 *out){
    cm_ext80_status st={0,CM_EXT80_ERROR_NONE};return erfc_impl(v,out,&st);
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
    case CM_EXT80_LOG2:ok=log2_impl(a,&z,&st);break;
    case CM_EXT80_EXP2:ok=exp2_impl(a,&z,&st);break;
    case CM_EXT80_LOG:ok=scaled_log_impl(a,&z,&st,0);break;
    case CM_EXT80_LOG10:ok=scaled_log_impl(a,&z,&st,1);break;
    case CM_EXT80_EXP:ok=exp_impl(a,&z,&st);break;
    case CM_EXT80_LOG1P:ok=log1p_impl(a,&z,&st);break;
    case CM_EXT80_EXPM1:ok=expm1_impl(a,&z,&st);break;
    case CM_EXT80_TANH:ok=tanh_impl(a,&z,&st);break;
    case CM_EXT80_SINH:ok=hyperbolic_impl(a,&z,&st,0);break;
    case CM_EXT80_COSH:ok=hyperbolic_impl(a,&z,&st,1);break;
    case CM_EXT80_ATANH:ok=atanh_impl(a,&z,&st);break;
    case CM_EXT80_ATAN:ok=atan_impl(a,&z,&st);break;
    case CM_EXT80_ATAN2:ok=atan2_impl(a,b,&z,&st);break;
    case CM_EXT80_ASIN:ok=inverse_trig_impl(a,&z,&st,0);break;
    case CM_EXT80_ACOS:ok=inverse_trig_impl(a,&z,&st,1);break;
    case CM_EXT80_SIN:ok=trig_impl(a,&z,&st,0);break;
    case CM_EXT80_COS:ok=trig_impl(a,&z,&st,1);break;
    case CM_EXT80_TAN:ok=trig_impl(a,&z,&st,2);break;
    case CM_EXT80_POW:ok=pow_impl(a,b,&z,&st);break;
    case CM_EXT80_ERF:ok=erf_impl(a,&z,&st);break;
    case CM_EXT80_ERFC:ok=erfc_impl(a,&z,&st);break;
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
    if((st.exceptions&CM_EXT80_OVERFLOW)&&(op==CM_EXT80_SCALE||op==CM_EXT80_EXP2_INTEGER||op==CM_EXT80_EXP2||op==CM_EXT80_NEXTAFTER||op==CM_EXT80_FDIM||op==CM_EXT80_HYPOT))
        st.error=CM_EXT80_ERROR_RANGE;
    if((st.exceptions&CM_EXT80_UNDERFLOW)&&
       (((op==CM_EXT80_SCALE||op==CM_EXT80_EXP2_INTEGER||op==CM_EXT80_EXP2)&&!z.significand)||(op==CM_EXT80_NEXTAFTER&&a.significand)||op==CM_EXT80_HYPOT))
        st.error=CM_EXT80_ERROR_RANGE;
    *out=z;*status=st;return 1;
}
