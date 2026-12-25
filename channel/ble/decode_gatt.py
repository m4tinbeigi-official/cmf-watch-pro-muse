import struct
d=open('emulator-work/fixtures/app.bin','rb').read(); B=0x10000000
OFF=0x7e740b4  # PSRAM runtime = flash addr + OFF for .data section containing GATT tables/uuid pool
def u32(o): return struct.unpack_from("<I",d,o)[0]
def u16(o): return struct.unpack_from("<H",d,o)[0]
def uuid_at_runtime(p):
    f=p-OFF
    if not (B<=f<B+len(d)-4): return None
    o=f-B; t=d[o]
    if t==0 and d[o+1]==0: return f"{u16(o+2):#06x}"
    if t==2:
        raw=d[o+1:o+17][::-1].hex(); return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"
    return None
def code(v): return v==0 or (0x10000200<=v<0x10149000 and v&1)
recs={}
for o in range(0x140000,len(d)-20,4):
    w=[u32(o+4*i) for i in range(4)]
    u=uuid_at_runtime(w[0])
    if not u: continue
    if not (code(w[1]) and code(w[2])): continue
    handle=u16(o+16); perm=d[o+18]
    if handle>0x100 or perm>0x3f: continue
    recs[o]=(w,u,handle,perm)
print('attr candidates',len(recs))
used=set(); tables=[]
for o in sorted(recs):
    if o in used: continue
    grp=[o]; used.add(o)
    while grp[-1]+20 in recs: grp.append(grp[-1]+20); used.add(grp[-1])
    tables.append(grp)
for grp in tables:
    if len(grp)<2: continue
    print(f"\ntable flash {B+grp[0]:#x} runtime {B+grp[0]+OFF:#x} n>={len(grp)}")
    for g in grp:
        w,u,h,p=recs[g]
        extra=''
        if u in ('0x2800','0x2801'): extra=f" svc={uuid_at_runtime(w[3])}"
        if u=='0x2803':
            # chrc struct in BSS/other section: try decode via OFF too
            cf=w[3]-OFF
            if B<=cf<B+len(d)-8:
                extra=f" chrc_uuid={uuid_at_runtime(u32(cf-B))} props={d[cf-B+6]:#x}"
            else: extra=f" chrc@{w[3]:#x} (no initial image via OFF)"
        print(f" {B+g:#x} uuid={u} read={w[1]:#x} write={w[2]:#x} ud={w[3]:#x} handle={h} perm={p:#x}{extra}")
print("\nsvc struct candidates (attrs ptr -> table/attr, count, next=0):")
for o in range(0x140000,len(d)-12,4):
    a=u32(o)
    if (a-OFF-B) in recs and 1<=u16(o+4)<=40 and u32(o+8)==0:
        print(f" flash {B+o:#x} runtime {B+o+OFF:#x} attrs={a:#x} (flash {a-OFF:#x}) count={u16(o+4)} prev={[hex(u32(o-8)),hex(u32(o-4))]}")
