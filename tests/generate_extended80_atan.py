#!/usr/bin/env python3
"""Independent exact-rational atan oracle with outward fixed-point series.
Uses half-unit pivot and reciprocal, with pi/4 = atan(1/2)+atan(1/3),
independent of the C unit pivot and Machin-generated constant.
BSL-1.0."""
from pathlib import Path
import sys,random
from generate_extended80_log2 import I,MAX,BIAS,fmt
from generate_extended80_tanh import values as tanh_values
# Higher precision than C's initial and later refinement bounds.
P=768
S=1<<P
def ceildiv(a,b):return (a+b-1)//b
def series(num,den):
    assert 0<=num*2<=den
    # Direct exact rational powers, rounded independently for each term.
    # Switch to bounded integer fixed-point power only for impractically large
    # dyadic denominators; the latter still uses direct rational recurrence of
    # numerator/denominator and explicitly enclosed omitted term.
    if not num:return 0,0
    alo=num*S//den;ahi=ceildiv(num*S,den)
    lo=alo;hi=ahi
    # For exact rational t, the interval powers can be stepped by exact rational
    # t^2 (integer division by den^2), not C's truncated fixed-point square.
    n2=num*num;d2=den*den
    pl,ph=alo,ahi
    for j in range(1,P+2):
        pl=pl*n2//d2;ph=ceildiv(ph*n2,d2)
        a=pl//(2*j+1);b=ceildiv(ph,2*j+1)
        if j&1:lo-=b;hi-=a
        else:lo+=a;hi+=b
        if b<=1:
            if j&1:hi+=1
            else:lo-=1
            return max(0,lo),hi
    raise AssertionError("atan alternating tail not bounded")
A=series(1,2);B=series(1,3)
PI4=(A[0]+B[0],A[1]+B[1]);PI2=(2*PI4[0],2*PI4[1])
def machinfloor():
    a=series(1,5);b=series(1,239)
    lo=4*a[0]-b[1];hi=4*a[1]-b[0]
    assert lo<=PI4[1] and hi>=PI4[0]
    return lo,hi
def round80(pos):
    assert pos>0
    b=pos.bit_length()-1;exp=b-P
    shift=b-63
    if shift>0:
        q,rem=divmod(pos,1<<shift);half=1<<(shift-1)
        if rem>half or (rem==half and q&1):q+=1
    else:q=pos<<-shift
    if q>MAX:q>>=1;exp+=1
    assert I<=q<=MAX and -16382<=exp<=16383
    return q,BIAS+exp
def interval(num,den):
    assert num>=0 and den>0
    if 2*num<=den:return series(num,den)
    if num<=den:
        lo,hi=series(2*num-den,2*den+num)
        return A[0]+lo,A[1]+hi
    lo,hi=interval(den,num)
    return PI2[0]-hi,PI2[1]-lo
def oracle(a):
    sig,se=a;e=se&0x7fff;sign=se&0x8000
    assert bool(sig&I)==bool(e) and (e!=0x7fff or sig==I or sig&(I>>1))
    if e==0x7fff and sig!=I:return a,0,0
    if not sig:return a,0,0
    if e==0x7fff:lo,hi=PI2
    else:
        shift=64-sig.bit_length();sig<<=shift;e=(e-BIAS if e else 1-BIAS)-shift
        if e<=-34:return a,24 if not se&0x7fff else 16,2 if not se&0x7fff else 0
        # For large values, avoid enormous intermediate integer squares
        # when reciprocal is below one fixed unit. Enclosure remains outward.
        if e>=P+2:lo,hi=PI2[0]-1,PI2[1]
        else:lo,hi=interval(sig<<max(0,e-63),1<<max(0,63-e))
    z=round80(lo);assert z==round80(hi),(a,lo,hi)
    return (z[0],z[1]|sign),16,0
def values():
    yield from tanh_values()
    rng=random.Random(0x80a7a1)
    for exp in [-35,-34,-33,-32,-3,-2,-1,0,1,2,63,64,65,66,159,160,255,256,511,512,767,768,1023,1024,16383]:
        for q in [I,I+1,I+2,MAX-2,MAX-1,MAX]:
            for sign in (0,0x8000):yield q,(BIAS+exp)|sign
    for _ in range(1000):
        e=rng.choice([rng.randrange(-34,4),rng.randrange(-16382,16384),rng.randrange(30,80)])
        yield rng.randrange(I,MAX+1),(BIAS+e)|(0x8000 if rng.randrange(2) else 0)
def render():
    rows=['/* Independent exact-rational atan interval vectors. */']
    for a in values():
        z,f,e=oracle(a);rows.append('{%s,%s,%d,%d},'%(fmt(a),fmt(z),f,e))
    return '\n'.join(rows)+'\n'
if __name__=='__main__':
    p=Path(__file__).resolve().parent/'fixtures/extended80_atan_vectors.h';body=render()
    if '--check' in sys.argv:assert p.read_text()==body
    else:p.write_text(body)
    print('Verified' if '--check' in sys.argv else 'Generated',len(body.splitlines())-1,'independent atan vectors')
