#!/usr/bin/env python3
"""Independent exact-rational asin/acos oracle. Integer square roots and
half-unit-pivot atan intervals. BSL-1.0."""
import random,sys,math
from pathlib import Path
from generate_extended80_atan import I,MAX,BIAS,P,S,PI2,interval,ceildiv,fmt
from generate_extended80_atan2 import round_scaled
INVALID=(I|(I>>1),0x7fff)
def signed(z,sign):return z[0],z[1]|sign
def round_interval(lo,hi,sign=0):
 z=round_scaled(lo);assert z==round_scaled(hi),(lo,hi)
 return signed(z,sign)
def oracle(v):
 sig,se=v;e=se&0x7fff;sign=se&0x8000
 assert bool(sig&I)==bool(e) and (e!=0x7fff or sig==I or sig&(I>>1))
 if e==0x7fff and sig!=I:return v,0,0,v,0,0
 if not sig:return v,0,0,round_interval(*PI2),16,0
 if e>BIAS or (e==BIAS and sig>I):return INVALID,1,1,INVALID,1,1
 if e==BIAS:
  return round_interval(*PI2,sign),16,0,round_interval(2*PI2[0],2*PI2[1]) if sign else (0,0),16 if sign else 0,0
 n=sig;de=(e or 1)-BIAS-63;top=de+sig.bit_length()-1
 # sqrt(1-x*x) interval is derived from the exact rational square.
 # For x less than a fixed-point unit, acos angle differs by <2 units.
 if top<=-P-4:
  slo,shi=0,1
 else:
  d=1<<-de;xlo=n*S//d;xhi=ceildiv(n*S,d)
  R=S*S*(d*d-n*n);D=d*d
  v0=math.isqrt(R//D);v1=v0+(v0*v0*D!=R)
  assert v0*v0*D<=R<=v1*v1*D
  # Direct atan(x/root) oracle (internally uses reciprocal if >1).
  slo=interval(xlo,v1)[0]
  shi=interval(xhi,v0)[1]
 if top<=-34:
  az=v;af,ae=(24,2) if not e else (16,0)
 else:
  az=round_interval(slo,shi,sign);af,ae=16,0
 # acos(+x)=pi/2-asin(|x|), acos(-x)=pi/2+asin(|x|)
 if sign:clo,chi=PI2[0]+slo,PI2[1]+shi
 else:clo,chi=PI2[0]-shi,PI2[1]-slo
 return az,af,ae,round_interval(clo,chi),16,0
def values():
 for s in (0,0x8000):
  for a,e in [(0,0),(1,0),(I-1,0),(I,1),(I,BIAS-34),(MAX,BIAS-34),(I,BIAS-33),(I,BIAS-2),(I,BIAS-1),(MAX,BIAS-1),(I,BIAS),(I+1,BIAS),(MAX,BIAS),(I,0x7fff),(I|(I>>1)|17,0x7fff)]:yield a,e|s
  # Nearest to the switching boundary x=1/sqrt(2), and near the domain ends.
  for d in range(-128,129):yield 0xb504f333f9de6484+d,(BIAS-1)|s
  for d in range(257):yield MAX-d,(BIAS-1)|s;yield I+d,BIAS|s
  for e in [-16445,-16383,-16382,-1025,-769,-768,-767,-161,-160,-159,-67,-66,-65,-35,-34,-33,-3,-2,-1]:
   for a in [I,I+1,MAX-1,MAX]:
    if e>=-16382:yield a,(BIAS+e)|s
    else:yield 1<<(e+16445),s
 rng=random.Random(0x80a51ac)
 for _ in range(2500):
  e=rng.choice([rng.randrange(-16382,16384),rng.randrange(-35,1),rng.randrange(-5,1)])
  yield rng.randrange(I,MAX+1),(BIAS+e)|(0x8000 if rng.randrange(2) else 0)
def render():
 rows=['/* Independent exact-rational asin/acos pairs. */']
 for a in values():
  b,bf,be,c,cf,ce=oracle(a);rows.append('{%s,%s,%d,%d,%s,%d,%d},'%(fmt(a),fmt(b),bf,be,fmt(c),cf,ce))
 return '\n'.join(rows)+'\n'
if __name__=='__main__':
 p=Path(__file__).resolve().parent/'fixtures/extended80_inverse_trig_vectors.h';body=render()
 if '--check' in sys.argv:assert p.read_text()==body
 else:p.write_text(body)
 print('Verified' if '--check' in sys.argv else 'Generated',len(body.splitlines())-1,'independent asin/acos pairs')
