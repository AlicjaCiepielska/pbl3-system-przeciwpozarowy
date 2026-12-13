import math
def toa(pl,sf,bw=125e3,cr=1,preamble=8,crc=1,ih=0):
    de=1 if (sf>=11 and bw==125e3) else 0
    ts=2**sf/bw
    n=8+max(math.ceil((8*pl-4*sf+28+16*crc-20*ih)/(4*(sf-2*de)))*(cr+4),0)
    return (preamble+4.25)*ts+n*ts
sens={7:-123,8:-126,9:-129,10:-132,11:-134.5,12:-137}
snrmin={7:-7.5,8:-10,9:-12.5,10:-15,11:-17.5,12:-20}
for pl in (21,17):
  print('PL',pl,{sf:round(toa(pl,sf)*1000,1) for sf in range(7,13)})
# noise floor
print('N125k', -174+10*math.log10(125e3)+6)
T=300
for sf in (7,9,12):
  t=toa(21,sf); G=-math.log(0.9)/2
  per_ch=G/(t/T); print(sf,'dev/ch',round(per_ch),'dev/gw(8ch)',round(8*per_ch), 'min interval 1%',round(t*100,1))
# link budget
def hata(d,f=868,hb=30,hm=1.5):
  a=(1.1*math.log10(f)-0.7)*hm-(1.56*math.log10(f)-0.8)
  return 69.55+26.16*math.log10(f)-13.82*math.log10(hb)-a+(44.9-6.55*math.log10(hb))*math.log10(d)
def hata_inv(L,**k):
  lo,hi=0.01,200
  for _ in range(100):
    m=(lo*hi)**.5
    if hata(m,**k)<L: lo=m
    else: hi=m
  return m
def fspl_inv(L): return 10**((L-91.2)/20)
for sf in (7,12):
  mapl=14+2.15+3-sens[sf]  # EIRP 16.15? use ERP14->EIRP16.15, gw 3dBi
  mapl=16.15+3-sens[sf]
  for name,marg in (('outdoor',10),('indoor-deep',10+20)):
    L=mapl-marg-0  # cable loss 1? keep
    L-=1
    print(sf,name,'MAPL',round(mapl,1),'L',round(L,1),'hata km',round(hata_inv(L),2),'fspl km',round(fspl_inv(L),1))
# indoor log-distance n=3.5, PL(1m)=31.2 at 868
for sf in (7,12):
  L=16.15+0-sens[sf]-10-1
  d=10**((L-31.2)/35); print('indoor',sf,round(d),'m (bez scian dodatkowych)')
# server load
for n in (20,5000,10_000_000):
  r=n/T; print(n,'msg/s',round(r,3),'kb/s @250B',round(r*250*8/1000,1))
