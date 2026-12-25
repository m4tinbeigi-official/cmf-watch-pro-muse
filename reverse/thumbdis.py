import struct,re,sys,collections
from capstone import *
from capstone.arm import *
p="../emulator-work/fixtures/app.bin"
d=open(p,'rb').read(); B=0x10000000
md=Cs(CS_ARCH_ARM,CS_MODE_THUMB+CS_MODE_MCLASS); md.detail=True
def dis(start,end):
    for i in md.disasm(d[start-B:end-B],start):
        print(f"{i.address:#010x} {i.bytes.hex():<10} {i.mnemonic:<10} {i.op_str}")
# linear sweep whole text-ish for BL targets + ldr literal refs; decode every 2 bytes is noisy.
# Instead: scan for BL encoding (F000-F7FF / F800-FFFF pairs) and validate via capstone at that addr
bl_targets=collections.defaultdict(list)
ldr_refs=collections.defaultdict(list)  # literal file offset -> insn addrs
for off in range(0x200,0x155000,2):
    h=struct.unpack_from("<H",d,off)[0]
    if 0x4800<=h<=0x4fff:  # ldr rt,[pc,#imm8*4]
        rt=(h>>8)&7; imm=(h&0xff)*4; pc=B+off+4; lit=((pc&~3)+imm)
        if B<=lit<B+len(d): ldr_refs[lit-B].append(B+off)
    if 0xf000<=h<=0xf7ff and off+4<=len(d):
        h2=struct.unpack_from("<H",d,off+2)[0]
        if 0xf800<=h2<=0xffff:  # BL
            ins=list(md.disasm(d[off:off+4],B+off))
            if ins and ins[0].mnemonic=='bl':
                try:
                    t=int(ins[0].op_str.lstrip('#'),0); bl_targets[t].append(B+off)
                except: pass
def u32(o): return struct.unpack_from("<I",d,o)[0]
def xref_literal_value(val):
    hits=[o for o in range(0,len(d)-3,4) if u32(o)==val]
    out=[]
    for h in hits: out.append((h,ldr_refs.get(h,[])))
    return out
def xref_string(s):
    idx=d.find(s.encode()+b'\0')
    if idx<0: idx=d.find(s.encode())
    print(f"string {s!r} file {idx:#x} addr {B+idx:#x} literal xrefs: {[(hex(h),[hex(x) for x in r]) for h,r in xref_literal_value(B+idx)]}")
    return idx
if __name__=="__main__":
    cmd=sys.argv[1]
    if cmd=="dis": dis(int(sys.argv[2],0),int(sys.argv[3],0))
    elif cmd=="callers":
        t=int(sys.argv[2],0); print(t,hex(t),[hex(x) for x in bl_targets.get(t,[])], "count",len(bl_targets.get(t,[])))
    elif cmd=="litval":
        v=int(sys.argv[2],0); print(hex(v),[(hex(h),[hex(x) for x in r]) for h,r in xref_literal_value(v)])
    elif cmd=="str": xref_string(sys.argv[2])
    elif cmd=="stats":
        print("bl targets",len(bl_targets),"bl insns",sum(len(v) for v in bl_targets.values()))
        print("ldr lit refs",sum(len(v) for v in ldr_refs.values()))
        # function-start candidates: bl targets that are odd? targets even addr
        print("top called",[(hex(k),len(v)) for k,v in sorted(bl_targets.items(),key=lambda kv:-len(kv[1]))[:20]])
