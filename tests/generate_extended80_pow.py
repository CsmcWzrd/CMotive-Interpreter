#!/usr/bin/env python3
"""Independent integer oracle: exact rational dyadic roots/powers, otherwise
atanh series for log2 followed by exact rational endpoint exponential series.
BSL-1.0; no host floating-point arithmetic.
"""
import math,random,pathlib,sys
P=512;S=1<<P;I=1<<63;MAX=(1<<64)-1;B=16383
ONE=(I,B);ZERO=(0,0);INF=(I,0x7fff);NAN=(I|(I>>1),0x7fff)
def ceil(a,b):return -(-a//b)
def neg(v):return v[0],v[1]^0x8000
def isnan(v):return v[1]&0x7fff==0x7fff and v[0]!=I
def isinf(v):return v[1]&0x7fff==0x7fff and v[0]==I
def components(v):return v[0],((v[1]&0x7fff) or 1)-B-63
def odd(v):
 m,a=components(v);z=(m&-m).bit_length()-1;return m>>z,a+z
def round_int(n,shift):
 if shift<=0:return n<<-shift,False
 q,r=divmod(n,1<<shift)
 if r>(1<<(shift-1)) or r==(1<<(shift-1)) and q&1:q+=1
 return q,bool(r)
def round_dyadic(m,a,sg=0):
 if not m:return (0,sg),0,0
 e=m.bit_length()-1+a
 if e>=1-B:
  q,ix=round_int(m,m.bit_length()-64)
  if q>MAX:q>>=1;e+=1
  if e>B:return (I,0x7fff|sg),20,2
  return (q,(e+B)|sg),16 if ix else 0,0
 q,ix=round_int(m,-16445-a)
 if q>=I:
  assert q==I
  return (I,1|sg),16 if ix else 0,0
 return (q,sg),24 if ix else 0,2 if ix else 0
def exact_root_power(x,y,sg):
 m,a=odd(x);n,b=odd(y)
 if b<0:
  d=1<<-b
  if a%d:return None
  a//=d
  if m!=1:
   if -b>=6:return None
   for _ in range(-b):
    r=math.isqrt(m)
    if r*r!=m:return None
    m=r
  b=0
 n<<=b
 if y[1]&0x8000:
  if m!=1:return None
  a=-a
 if m==1:
  e=a*n
  if e>B:return (I,0x7fff|sg),20,2
  if e<-16445:return (0,sg),24,2
  return round_dyadic(1,e,sg)
 if n<=512:return round_dyadic(m**n,a*n,sg)
 return None
def atanh2(n,d):
 if not n:return 0,0
 assert 0<n*3<=d
 lo=hi=0;pl=n*S//d;ph=ceil(n*S,d)
 for j in range(P+2):
  a=pl//(2*j+1);b=ceil(ph,2*j+1);lo+=a;hi+=b
  if b<=1:return 2*lo,2*(hi+2)
  pl=pl*n*n//(d*d);ph=ceil(ph*n*n,d*d)
 raise AssertionError('log tail')
L=atanh2(1,3)
def log2(v):
 m,a=components(v);e=m.bit_length()-1+a
 sig=m<<(64-m.bit_length())
 lo,hi=atanh2(sig-I,sig+I)
 return e*S+lo*S//L[1],e*S+ceil(hi*S,L[0])
def scale_bounds(a,b,m,e,negative):
 if negative:a,b=-b,-a
 a*=m;b*=m
 return (a<<e,b<<e) if e>=0 else (a//(1<<-e),ceil(b,1<<-e))
def exp_endpoint(a):
 assert 0<=a<S
 lo=hi=tl=th=S
 for j in range(1,P+2):
  tl=tl*a//(S*j);th=ceil(th*a,S*j)
  lo+=tl;hi+=th
  if th<=1:return lo,hi+2
 raise AssertionError('exp tail')
def oracle(x,y):
 xn=bool(x[1]&0x8000);yn=bool(y[1]&0x8000)
 ax=x[0],x[1]&0x7fff
 if not y[0] or x==ONE:return ONE,0,0
 if isnan(x) or isnan(y):return (x if isnan(x) else y),0,0
 order=(ax[1],ax[0])>(B,I);equal=ax==ONE
 if isinf(y):
  return (ONE if equal else INF if order^yn else ZERO),0,0
 ym,ye=components(y)
 integral=ye>=0 or ym%(1<<-ye)==0
 odd_y=integral and (ye==0 and ym&1 or ye<0 and (ym>>-ye)&1)
 sg=0x8000 if xn and odd_y else 0
 if not x[0]:return ((I,0x7fff|sg),2,2) if yn else ((0,sg),0,0)
 if isinf(x):return ((0,sg) if yn else (I,0x7fff|sg)),0,0
 if xn and not integral:return NAN,1,1
 if equal:return (I,B|sg),0,0
 r=exact_root_power(ax,y,sg)
 if r is not None:return r
 lo,hi=log2(ax);lo,hi=scale_bounds(lo,hi,ym,ye,yn)
 if lo>=16384*S:return (I,0x7fff|sg),20,2
 if hi<=-16446*S:return (0,sg),24,2
 e=lo//S
 # For tiny arguments around integral boundaries, exp2 may use distinct
 # ranges for lower and upper endpoints. Round each independently.
 def endpoint(z,up):
  E,r=divmod(z,S)
  x=ceil(r*L[1],S) if up else r*L[0]//S
  b=exp_endpoint(x)[1 if up else 0]
  return round_dyadic(b,E-P,sg)[0]
 a,b=endpoint(lo,False),endpoint(hi,True)
 assert a==b,('oracle not certified',x,y,lo,hi,a,b)
 if (a[1]&0x7fff)==0x7fff:return a,20,2
 if not a[1]&0x7fff:return a,24,2
 return a,16,0
def dyadic(n,a=0):
 sg=0x8000 if n<0 else 0;v,flags,er=round_dyadic(abs(n),a,sg)
 assert flags==er==0;return v
def values():
 v=set()
 def add(x,y):v.add((x,y))
 specials=[ZERO,neg(ZERO),ONE,neg(ONE),INF,neg(INF),NAN,neg((I|(I>>1)|17,0x7fff)),(1,0),neg((1,0)),dyadic(2),dyadic(-2),dyadic(1,-1),dyadic(-1,-1),(MAX,0x7ffe)]
 for x in specials:
  for y in specials:add(x,y)
 ys=[dyadic(n,a) for n,a in [(1,-2),(1,-1),(3,-1),(-3,-1),(-1,-2),(-1,-1),(3,0),(-3,0),(5,0),(-5,0),(2,0),(-2,0),(39,0),(40,0),(41,0),(42,0),(63,0),(64,0),(65,0),(127,0),(128,0),(-128,0),(16383,0),(16384,0),(-16445,0),(-16446,0)]]
 xs=[dyadic(n,a) for n,a in [(3,0),(9,0),(81,0),(625,0),(16,0),(1,8),(1,-8),(25,-4),(49,-2),(7,0),(3,-1),(-3,0),(-9,0),(-2,0),(1,16383),(1,-16445),(1,-16382),(1,-8223),(1,8192)]]
 for x in xs:
  for y in ys:add(x,y)
 for s,e in [(I+1,B),(MAX,B-1),(I+2,B),(MAX-1,B-1),(MAX,0x7ffe),(1,0),(I,1),(MAX,B),(I,B+1)]:
  for j in (-82,-81,-80,-79,-65,-64,-1,0,1,14,15,62,63,64,78,79,80,81,16383):
   for sg in (0,0x8000):add((s,e),(I,j+B|sg))
 # Exact overflow/underflow midpoint neighborhoods and predecessor spacing.
 for x in (dyadic(2),dyadic(1,-1),(I+1,B),(MAX,B-1),dyadic(3),dyadic(-3),dyadic(9),dyadic(81)):
  for n in (16384,-16446,-16445):
   y=dyadic(n)
   for d in (-2,-1,0,1,2):
    if I<=y[0]+d<=MAX:add(x,(y[0]+d,y[1]))
 for n in (3,5,7,9,17,31,63,127,255):
  for exponent in range(1,67):
   add(dyadic(n),dyadic(exponent))
   add(dyadic(-n),dyadic(exponent))
   add(dyadic(n),dyadic(-exponent))
 rng=random.Random(129)
 for _ in range(1800):
  x=(rng.randrange(I,MAX+1),B+rng.choice([rng.randrange(-100,101),rng.randrange(-16382,16384)]))
  y=(rng.randrange(I,MAX+1),(B+rng.randrange(-90,81))|rng.choice([0,0x8000]))
  add(x,y)
 for _ in range(300):
  x=dyadic(rng.randrange(2,1000)*rng.choice([1,-1]),rng.randrange(-14,15));y=dyadic(rng.randrange(-130,131))
  add(x,y)
 return sorted(v)
def fmt(v):return f'{{UINT64_C(0x{v[0]:016x}),0x{v[1]:04x}}}'
def main():
 p=pathlib.Path(__file__).resolve().parent/'fixtures/extended80_pow_vectors.h'
 rows=[]
 for x,y in values():
  r,f,e=oracle(x,y)
  rows.append('{'+fmt(x)+','+fmt(y)+','+fmt(r)+f',{f},{e}'+'},')
 data='/* Certified pow vectors generated by generate_extended80_pow.py. */\n'+'\n'.join(rows)+'\n'
 if '--check' in sys.argv:assert p.read_text()==data
 else:p.write_text(data)
 print(f'PASS: {len(rows)} independent certified pow pairs')
if __name__=='__main__':main()
