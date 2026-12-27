#!/usr/bin/env python3
"""Independent sinh/cosh integer interval oracle. Enclose exp(|x|/2^16)
by Taylor, square sixteen times with normalized interval bounds, and
compute the scaled reciprocal via Python exact integer division.
No C logarithmic range reduction, reciprocal constant or limb division.
BSL-1.0."""
from pathlib import Path
import sys,random
from generate_extended80_exp2 import I,MAX,BIAS,P,S,ceildiv,round_scaled,fmt
from generate_extended80_log2 import LN2,round80
from generate_extended80_tanh import values as tanh_values

def oracle(a):
    sig,se=a;e=se&0x7fff;sign=se&0x8000
    assert bool(sig&I)==bool(e) and (e!=0x7fff or sig==I or sig&(I>>1))
    if e==0x7fff and sig!=I:return (a,0,0),(a,0,0)
    if e==0x7fff:return (a,0,0),((I,0x7fff),0,0)
    if not sig:return (a,0,0),((I,BIAS),0,0)
    shift=64-sig.bit_length();sig<<=shift;e=(e-BIAS if e else 1-BIAS)-shift
    if e<=-100:
        return (a,24 if not se&0x7fff else 16,2 if not se&0x7fff else 0),((I,BIAS),16,0)
    if e>=15:return ((I,0x7fff|sign),20,2),((I,0x7fff),20,2)
    t=sig<<(P+e-63-16);assert 0<t<S//2
    lo=hi=tl=th=S
    for n in range(1,P+2):
        tl=tl*t//(S*n);th=ceildiv(th*t,S*n);lo+=tl;hi+=th
        if th<=1:
            hi+=2;break
    else:raise AssertionError('series did not converge')
    exponent=0
    for _ in range(16):
        lo=lo*lo//S;hi=ceildiv(hi*hi,S);exponent*=2
        while lo>=2*S:
            lo//=2;hi=ceildiv(hi,2);exponent+=1
    assert S<=lo<2*S and lo<=hi
    # Exact reciprocal correction at the common residual scale.
    corrlo=S*S//(hi<<(2*exponent));corrhi=ceildiv(S*S,lo<<(2*exponent))
    def finish(lower,upper,sign):
        assert 0<lower<=upper
        z=round_scaled(lower,exponent-1);assert z==round_scaled(upper,exponent-1),(a,lower,upper)
        f,e=(20,2) if z[1]==0x7fff else ((24,2) if not z[1] else (16,0))
        return (z[0],z[1]|sign),f,e
    return finish(lo-corrhi,hi-corrlo,sign),finish(lo+corrlo,hi+corrhi,0)

def values():
    yield from tanh_values()
    # Neighbors of exp overflow and the later sinh/cosh overflow point,
    # exact ln(2) multiples where residual normalization switches scale.
    for k in [1,2,3,64,159,160,256,512,1024,16382,16383,16384,16385,16386]:
        s,e=round80(2*k*LN2[0]);assert (s,e)==round80(2*k*LN2[1])
        for off in range(-64,65):
            z=s+off;ee=e
            if z<I:z*=2;ee-=1
            if z>MAX:z//=2;ee+=1
            for sign in (0,0x8000):yield z,ee|sign
    rng=random.Random(0x8051c0)
    for _ in range(1600):
        e=rng.choice([rng.randrange(-100,15),-33,-32,-31,13,14,15,rng.randrange(-16382,16384)])
        yield rng.randrange(I,MAX+1),(BIAS+e)|(0x8000 if rng.randrange(2) else 0)

def render():
    rows=['/* Independent exact-integer sinh/cosh interval vectors. */']
    for a in values():
        (s,sf,se),(c,cf,ce)=oracle(a);rows.append('{%s,%s,%s,%d,%d,%d,%d},'%(fmt(a),fmt(s),fmt(c),sf,cf,se,ce))
    return '\n'.join(rows)+'\n'

if __name__=='__main__':
    p=Path(__file__).resolve().parent/'fixtures/extended80_hyperbolic_vectors.h';body=render()
    if '--check' in sys.argv:assert p.read_text()==body
    else:p.write_text(body)
    print('Verified' if '--check' in sys.argv else 'Generated',len(body.splitlines())-1,'independent sinh/cosh pairs')
