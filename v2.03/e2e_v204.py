import sys, json
sys.path[:0]=['/home/claude/xt30mod','/home/claude/ngunhunju/xt30-firmware','/home/claude/ngunhunju/xt30-firmware/generator/engine']
from pathlib import Path
from build_v201 import unpack_fastboot
import xt30_load_recipe as L, xt30_load_recipe_sd as S, verify_v203 as V, build_v204 as B
from unicorn import UcError, UC_HOOK_MEM_UNMAPPED
RD=Path('/home/claude/x/xt20/fujimod-cap22c-xt20-2.11/card/FUJIMOD/RECIPES')
boot=open('out205/ffboot.bin','rb').read(); init=open('out205/ffinit.bin','rb').read()
img,_,_=unpack_fastboot(boot,init); img=bytes(img)
custom={"name":"My Recipe","film_simulation":"Acros Red","dynamic_range":"dr200","white_balance":"kelvin","wb_kelvin":3200,
        "white_balance_red":-4,"white_balance_blue":5,"highlight":0.5,"shadow":-1.5,"color":0,"sharpness":1,"high_iso_nr":-2,
        "grain_roughness":"strong","grain_size":"small","color_chrome_effect":"weak","color_chrome_fx_blue":"off","smooth_skin":"off"}
files=['LEICAX.JSN','CLASSCHR.JSN','RETRONEG.JSN','CASHMERE.JSN']
card={f"RECIPES\\{n:02d}.JSN": (RD/f).read_bytes() for n,f in zip((3,9,10,20),files)}
card["RECIPES\\15.JSN"]=json.dumps(custom).encode()
after,_=B.run_loader(img, init, card)
t=S.tables(img)
order=[3,9,10,15,20]; srcs={3:json.loads((RD/files[0]).read_text()),9:json.loads((RD/files[1]).read_text()),10:json.loads((RD/files[2]).read_text()),15:custom,20:json.loads((RD/files[3]).read_text())}
recs=[]
for n in order:
    name,rec=S.record_from(srcs[n],t); recs.append({"file":f"{n:02d}.JSN","name":name,"ops":S.record_ops(rec),"rec":rec,"src":srcs[n]})
info={"entries":None}
# menu + dispatch on post-loader image
vals=L.word(after, L.IQ_MENU+20)
import struct
child=[c for k,c in struct.iter_unpack('<II', after[vals:vals+8*25]) if k==L.IQ_CID][0]
cinfo={"child":child,"count":S.CAP}
V.verify_menu(after, {"child":child}, recs)
V.verify_dispatch(after, cinfo, recs)
print('  names:', [r['name'] for r in recs], '| status:', B.utf16_at(after, struct.unpack_from('<8I',after,child)[5] and 0) if False else '')
# REAL SET path for every loaded recipe, decode stored values
def lazy(uc,a,addr,s,v,u):
    try: uc.mem_map(addr&~0xFFF,0x1000)
    except UcError: return False
    return True
for idx,r in enumerate(recs,1):
    e=V.Emu(after); e.u.hook_add(UC_HOOK_MEM_UNMAPPED,lazy); e.u.mem_write(0x017E430C,bytes([4]))
    e.call(L.SET, L.PROP, idx, count=50_000_000)
    rd=lambda p: V._signed(e.call(L.READ_PROPERTY,p,0))
    def eng(p):
        st=rd(p); rows=[x for x in L.conversion_rows(after,p) if x[0]==st]; return rows[0][3] if rows else None
    wbrow=[x for x in L.conversion_rows(after,L.P_WB) if x[0]==rd(L.P_WB)][0]
    got=dict(film=eng(L.P_FILM),dr=eng(L.P_DR),wb=eng(L.P_WB),hl=eng(L.P_HIGHLIGHT),sh=eng(L.P_SHADOW),color=eng(L.P_COLOR),
             sharp=eng(L.P_SHARP),nr=eng(L.P_NR),grain=eng(L.P_GRAIN),cce=eng(L.P_CHROME),fxb=rd(L.P_FX_BLUE),skin=rd(L.P_SKIN),
             shr=V._signed(e.call(V.SHIFT_READ_R,wbrow[2])),shb=V._signed(e.call(V.SHIFT_READ_B,wbrow[2])),
             k=eng(L.P_KELVIN) if r['src'].get('white_balance')=='kelvin' else None, sel=rd(L.PROP))
    print('  ',r['name'][:18].ljust(18), got)
