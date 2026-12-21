import random, sys
sys.argv=[sys.argv[0], '/home/claude/work/v202_full.bin']
import compare as C
image=open(sys.argv[1],'rb').read()
old,new=C.make_cpu(image,False),C.make_cpu(image,True)
def frame(width, rows, skin_frac, seed=3):
    rng=random.Random(seed); stride=width*2; out=bytearray(stride*rows)
    for y in range(rows):
        for x in range(0,width,2):
            face=(x/width-0.5)**2+(y/rows-0.5)**2 < skin_frac/3.14
            if face: base=160; cb,cr=105+rng.randrange(-15,16),152+rng.randrange(-15,16)
            else:
                base=(x+y)%200+30; cb,cr=rng.choice([(128,128),(150,110),(100,115),(132,124),(120,126)])
            out[y*stride+x*2:y*stride+x*2+4]=bytes([max(0,min(255,base+rng.randrange(-10,11))),max(0,min(255,base+rng.randrange(-10,11))),cb,cr])
    return bytes(out), stride
for label,width,rows,frac in (("scene, no face   1536x48",1536,48,0.0),("portrait 25% skin 1536x48",1536,48,0.25),("tall frame 128x2000, 25% skin",128,2000,0.25)):
    buf,stride=frame(width,rows,frac)
    r={}
    for name,cpu,h,v in (("old",old,C.OLD_H,C.OLD_V),("new",new,C.NEW_H,C.NEW_V)):
        a,(n1,m1)=C.run(cpu,h,buf,stride,width,rows,2,count_reads=True)
        b,(n2,m2)=C.run(cpu,v,a,stride,width,rows,2,count_reads=True)
        r[name]=(n1+n2,m1+m2,b)
    assert r['old'][2]==r['new'][2]
    print(f"{label}: instructions {r['old'][0]/1e6:.2f}M -> {r['new'][0]/1e6:.2f}M ({r['old'][0]/r['new'][0]:.2f}x), "
          f"L1 misses {r['old'][1]:,} -> {r['new'][1]:,} ({r['old'][1]/max(1,r['new'][1]):.1f}x)  bit-exact")
