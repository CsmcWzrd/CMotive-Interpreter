#!/usr/bin/env python3
"""Independent rational atanh interval oracle. Normalize (1+|x|)/(1-|x|)
as exact Python integers; bound normalized logarithm using atanh series.
No C extraction or 1+x / 1-x log2 magnitude interval implementation.
BSL-1.0."""
from pathlib import Path
import sys,random
from generate_extended80_log2 import I,MAX,BIAS,LN2,atanh,round80,fmt
from generate_extended80_tanh import values as tanh_values

def oracle(a):
 sig,se=a;e=se&0x7fff;neg=se&0x8000
 assert bool(sig&I)==bool(e) and (e!=0x7fff or sig==I or sig&(I>>1))
 if e==0x7fff and sig!=I:return a,0,0
 if e==0x7fff:return (I|(I>>1),0x7fff),1,1
 if not sig:return a,0,0
 shift=64-sig.bit_length();sig<<=shift;e=(e-BIAS if e else 1-BIAS)-shift
 if e>=0:
  if e==0 and sig==I:return (I,0x7fff|neg),2,2
  return (I|(I>>1),0x7fff),1,1
 if e<=-34:return a,24 if not se&0x7fff else 16,2 if not se&0x7fff else 0
 one=1<<(63-e);num=one+sig;den=one-sig
 k=num.bit_length()-den.bit_length()
 if num<den<<k:k-=1
 assert k>=0;den<<=k
 assert den<=num<2*den
 lo,hi=(0,0) if num==den else atanh(num-den,num+den)
 lo+=k*LN2[0];hi+=k*LN2[1]
 z=round80(lo);assert z==round80(hi),(a,lo,hi)
 return (z[0],z[1]|neg),16,0

def values():
 yield from tanh_values()
 for k in range(1,65):
  sig=(1<<64)-(1<<(64-k));exp=BIAS-1
  if sig<I:continue
  for off in range(-16,17):
   q=sig+off;ee=exp
   if q<I:q*=2;ee-=1
   if q>MAX:q//=2;ee+=1
   for sign in (0,0x8000):yield q,ee|sign
 rng=random.Random(0x80a7a)
 for _ in range(1400):
  e=rng.randrange(-35,1)
  yield rng.randrange(I,MAX+1),(BIAS+e)|(0x8000 if rng.randrange(2) else 0)

def render():
 rows=['/* Independent exact rational ratio atanh interval vectors. */']
 for a in values():
  z,f,e=oracle(a);rows.append('{%s,%s,%d,%d},'%(fmt(a),fmt(z),f,e))
 return '\n'.join(rows)+'\n'
if __name__=='__main__':
 p=Path(__file__).resolve().parent/'fixtures/extended80_atanh_vectors.h';body=render()
 if '--check' in sys.argv:assert p.read_text()==body
 else:p.write_text(body)
 print('Verified' if '--check' in sys.argv else 'Generated',len(body.splitlines())-1,'independent atanh vectors')
