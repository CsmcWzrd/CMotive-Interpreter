#!/usr/bin/env python3
"""Independent exact-rational atan2 oracle, including open rounding
endpoints for subnormal half-way ratios. BSL-1.0."""
import random,sys
from pathlib import Path
from generate_extended80_atan import I,MAX,BIAS,P,S,PI4,PI2,interval,ceildiv,fmt
def norm(a):
 s,e=a;e&=0x7fff
 shift=64-s.bit_length();return s<<shift,(e-BIAS if e else 1-BIAS)-shift
def round_scaled(value,exponent=0,side=0):
 if not value:return 0,0
 top=value.bit_length()-1;e=top-P+exponent
 shift=top-63 if e>=-16382 else P-exponent-16445
 if shift>0:
  q,r=divmod(value,1<<shift);h=1<<(shift-1)
  if r>h or (r==h and (side>0 or (side==0 and q&1))):q+=1
 else:q=value<<-shift
 if e<-16382:
  assert q<=I
  return (q,1 if q==I else 0)
 if q>MAX:q>>=1;e+=1
 return q,e+BIAS
def constant(factor,sign):
 lo=PI4[0]*factor;hi=PI4[1]*factor;z=round_scaled(lo);assert z==round_scaled(hi)
 return (z[0],z[1]|sign),16,0
def oracle(y,x):
 sy,ey=y;sx,ex=x;yn=ey&0x8000;xn=ex&0x8000;ey&=0x7fff;ex&=0x7fff
 for s,e in [(sy,ey),(sx,ex)]:assert bool(s&I)==bool(e) and (e!=0x7fff or s==I or s&(I>>1))
 if ey==0x7fff and sy!=I:return y,0,0
 if ex==0x7fff and sx!=I:return x,0,0
 if not sy:return constant(4,yn) if xn else (y,0,0)
 if not sx:return constant(2,yn)
 if ey==0x7fff:return constant((3 if xn else 1) if ex==0x7fff else 2,yn)
 if ex==0x7fff:return constant(4,yn) if xn else ((0,yn),0,0)
 ns,ne=norm(y);ds,de=norm(x)
 swapped=(ne,ns)>(de,ds)
 if swapped:ns,ds=ds,ns;ne,de=de,ne
 delta=ne-de
 if ns>ds:ds*=2;delta+=1
 assert delta<=0 and ns<=ds and ns*2>=ds
 if not xn and not swapped and delta<=-34:
  # Scaled outward alternating series on the exact rational ratio.
  # For extremely small ratios, the open cubic bound is sufficient.
  lo=ns*S//ds;hi=ceildiv(ns*S,ds)
  if -2*delta>P+10:
   lo-=1
  else:
   n2=ns*ns;d2=(ds*ds)<<(-2*delta);pl=lo;ph=hi
   for j in range(1,P+2):
    pl=pl*n2//d2;ph=ceildiv(ph*n2,d2)
    a=pl//(2*j+1);b=ceildiv(ph,2*j+1)
    if j&1:lo-=b;hi-=a
    else:lo+=a;hi+=b
    if b<=1:
     if j&1:hi+=1
     else:lo-=1
     # The exact rational upper q, even when on a midpoint, is strict.
     hi=min(hi,ceildiv(ns*S,ds));break
   else:raise AssertionError("tiny atan2 tail")
  lower=round_scaled(lo,delta,1);upper=round_scaled(hi,delta,-1)
 else:
  if -delta>=P+2:lo,hi=0,1
  else:lo,hi=interval(ns,ds<<(-delta))
  if xn:
   if swapped:lo,hi=PI2[0]+lo,PI2[1]+hi
   else:lo,hi=2*PI2[0]-hi,2*PI2[1]-lo
  elif swapped:lo,hi=PI2[0]-hi,PI2[1]-lo
  lower=round_scaled(lo);upper=round_scaled(hi)
 assert lower==upper,(y,x,lower,upper)
 sig,se=lower;f,e=(24,2) if se==0 else (16,0)
 return (sig,se|yn),f,e
def power(n,sign=0):
 assert -16445<=n<=16383
 return (1<<(n+16445),sign) if n<-16382 else (I,(BIAS+n)|sign)
def values():
 special=[(0,0),(0,0x8000),(I,BIAS),(I,BIAS|0x8000),(I,0x7fff),(I,0xffff),(I|(I>>1)|17,0x7fff),(I|(I>>1)|29,0xffff),(1,0),(1,0x8000),(I-1,0),(MAX,0x7ffe)]
 for y in special:
  for x in special:yield y,x
 for n in range(1,32):
  for sy in (0,0x8000):
   for sx in (0,0x8000):
    for e in [1,2,3,4,5]:yield (n,sy),(I,(BIAS+e)|sx)
 for diff in [-32828,-32765,-20000,-16447,-16446,-16445,-16444,-16383,-16382,-16381,-1025,-1024,-769,-768,-767,-161,-160,-159,-67,-66,-65,-35,-34,-33,-3,-2,-1,0]:
  # Pick representable normalized exponents while preserving exact difference.
  ye=max(-16445,min(0,16383+diff));xe=ye-diff
  if xe>16383 or xe<-16445:continue
  for a in [power(ye),power(ye) if ye<-16382 else (MAX,BIAS+ye)]:
   for b in [power(xe),power(xe) if xe<-16382 else (MAX,BIAS+xe)]:
    for sy in (0,0x8000):
     for sx in (0,0x8000):
      y=(a[0],a[1]|sy);x=(b[0],b[1]|sx);yield y,x;yield x,y
 rng=random.Random(0x802a721)
 for _ in range(2700):
  ey=rng.randrange(-16382,16384)
  ex=rng.choice([rng.randrange(-16382,16384),max(-16382,min(16383,ey+rng.randrange(-70,71)))])
  a=(rng.randrange(I,MAX+1),(BIAS+ey)|(0x8000 if rng.randrange(2) else 0));b=(rng.randrange(I,MAX+1),(BIAS+ex)|(0x8000 if rng.randrange(2) else 0));yield a,b
def render():
 rows=['/* Independent exact-rational atan2 quadrant and underflow interval vectors. */']
 for y,x in values():
  z,f,e=oracle(y,x);rows.append('{%s,%s,%s,%d,%d},'%(fmt(y),fmt(x),fmt(z),f,e))
 return '\n'.join(rows)+'\n'
if __name__=='__main__':
 p=Path(__file__).resolve().parent/'fixtures/extended80_atan2_vectors.h';body=render()
 if '--check' in sys.argv:assert p.read_text()==body
 else:p.write_text(body)
 print('Verified' if '--check' in sys.argv else 'Generated',len(body.splitlines())-1,'independent atan2 vectors')
