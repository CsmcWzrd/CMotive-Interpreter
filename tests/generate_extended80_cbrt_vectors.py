#!/usr/bin/env python3
"""Generate deterministic binary80 cube-root vectors using Python big ints."""
import random,sys
rng=random.Random(0xC80)
I=1<<63
def oracle(s,field):
    sign=field&0x8000;exp=field&0x7fff
    e=exp-16383 if exp else -16382
    shift=64-s.bit_length()
    s <<= shift;e-=shift
    q,r=divmod(e,3)
    n=s<<(126+r)
    lo,hi=0,1<<64
    while hi-lo>1:
        mid=(hi+lo)//2
        if mid**3<=n:lo=mid
        else:hi=mid
    exact=lo**3==n
    # Compare midpoint cubed independently; Python uses arbitrary precision.
    if n*8>(2*lo+1)**3:lo+=1
    if lo==1<<64:lo=I;q+=1
    return lo,sign|(q+16383),0 if exact else 16
def inputs():
    for e in (0,1,2,3,0x3ffd,0x3ffe,0x3fff,0x4000,0x4001,0x4002,0x7ffc,0x7ffd,0x7ffe):
        for s in ([1,2,3,1<<62,I-1] if not e else [I,I+1,I+2,I+(I>>1),(1<<64)-2,(1<<64)-1]):
            for sign in (0,0x8000):yield s,e|sign
    for _ in range(2048):
        e=rng.randrange(0x7fff);s=rng.randrange(1,I) if not e else rng.randrange(I,1<<64)
        yield s,e|(rng.randrange(2)<<15)
out=sys.stdout
out.write('/* Generated with generate_extended80_cbrt_vectors.py; exact integer oracle. */\n')
for s,e in inputs():
    r,re,f=oracle(s,e)
    out.write(f'{{{{UINT64_C(0x{s:016x}),0x{e:04x}}},{{UINT64_C(0x{r:016x}),0x{re:04x}}},{f}}},\n')
