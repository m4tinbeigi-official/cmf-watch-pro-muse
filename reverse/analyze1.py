import struct, hashlib, re, collections, json
p="../emulator-work/fixtures/app.bin"
d=open(p,'rb').read(); BASE=0x10000000
print(f"len={len(d)} {len(d):#x} sha256={hashlib.sha256(d).hexdigest()}")
def u32(o): return struct.unpack_from("<I",d,o)[0]
def s32(o): return struct.unpack_from("<i",d,o)[0]
print("ACTH header nonzero u32:")
for o in range(0,0x200,4):
    v=u32(o)
    if v: print(f" +{o:#05x} {v:#010x} {v} ascii={d[o:o+4]!r}")
size=u32(0x18); print(f"declared body size@0x18={size:#x} end file={0x200+size:#x} addr={BASE+0x200+size:#x} trailing={len(d)-0x200-size}")
def sum32(a,b):
    s=0
    for o in range(a,b,4): s=(s+u32(o))&0xffffffff
    return s
print(f"sum header={sum32(0,512):#010x} sum body={sum32(512,512+size):#010x} +field1c={(sum32(512,512+size)+u32(0x1c))&0xffffffff:#010x} field1c={u32(0x1c):#010x} field20={u32(0x20):#010x}")
print("trailing bytes hex/ascii:", d[0x200+size:0x200+size+64].hex(), d[0x200+size:])
# preview patch check
for off,exp,repl in [(0x49196,"45d1","45e0"),(0x491d0,"2dd1","2de0"),(0x4b90a,"13b1","00bf"),(0x78002,"3fb9","07e0")]:
    print(f"preview patch @{off:#x} addr {BASE+off:#x} bytes={d[off:off+2].hex()} expected_stock={exp} replacement={repl}")
print("\nVectors @0x200:")
names=["SP","Reset","NMI","HardFault","MemManage","BusFault","UsageFault","-","-","-","-","SVCall","DebugMon","-","PendSV","SysTick"]
for i in range(16):
    print(f" [{i}] file {0x200+4*i:#x} {names[i]} {u32(0x200+4*i):#010x}")
print("IRQ vectors nonzero:")
for i in range(16,16+80):
    v=u32(0x200+4*i)
    if v: print(f" irq{i-16} {v:#010x}")
# view table
print("\nVIEW TABLE 0x37198 110x24")
def cstr(addr):
    if not (BASE<=addr<BASE+len(d)): return None
    o=addr-BASE; e=d.find(b'\0',o,o+200)
    if e<0: return None
    try:
        s=d[o:e].decode()
    except: return None
    if s and all(32<=ord(c)<127 for c in s): return s
    return None
for i in range(110):
    o=0x37198+i*24
    words=[u32(o+4*j) for j in range(6)]
    halves=struct.unpack_from("<12H",d,o)
    strs=[cstr(w) for w in words]
    print(f"{i:3d} @{o:#x}/{BASE+o:#x} words="+" ".join(f"{w:#010x}" for w in words)+f" h={halves} strs={strs}")
print("bytes after table:", d[0x37198+110*24:0x37198+110*24+64].hex())
print("bytes before table:", d[0x37198-64:0x37198].hex())
# xrefs to table base / end as literal
for target in [0x10037198,0x10037be8,0x10037198-24]:
    hits=[o for o in range(0,len(d)-3,4) if u32(o)==target]
    print(f"literal {target:#x} at file offsets {[hex(h) for h in hits]}")
# zero/ff runs
for byte,name in [(0,'00'),(0xff,'FF')]:
    runs=[]; i=0
    while i<len(d):
        if d[i]==byte:
            j=i
            while j<len(d) and d[j]==byte: j+=1
            if j-i>=64: runs.append((j-i,i,j))
            i=j
        else: i+=1
    runs.sort(reverse=True)
    print(f"\n{name} runs >=64: {len(runs)} top30 (len,start,end,addr)")
    for l,a,b in runs[:30]: print(f" {l} {a:#x}-{b:#x} addr {BASE+a:#x}")
# trailing run
for byte in [0,0xff]:
    i=len(d)
    while i>0 and d[i-1]==byte: i-=1
    print(f"trailing {byte:#x} run len {len(d)-i} from {i:#x}")
print("last 128 hex",d[-128:].hex())
# pointer histogram regions for words in image
cnt=collections.Counter()
for o in range(0x200,len(d)-3,4):
    v=u32(o)
    if BASE<=v<BASE+len(d): cnt['flash_ptr']+=1
    elif 0x01000000<=v<0x01080000: cnt['sram_ptr']+=1
    elif 0x18000000<=v<0x18800000: cnt['psram_ptr']+=1
    elif 0x1c000000<=v<0x1c800000: cnt['psram_uncached']+=1
    elif 0x14000000<=v<0x16000000: cnt['nor_uncached']+=1
print(cnt)
