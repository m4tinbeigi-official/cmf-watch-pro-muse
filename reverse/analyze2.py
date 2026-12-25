import struct,re,collections
p="../emulator-work/fixtures/app.bin"
d=open(p,'rb').read(); B=0x10000000
def u32(o): return struct.unpack_from("<I",d,o)[0]
# view id analysis
ids=[]; flags=collections.Counter(); handlers=[]
for i in range(110):
    o=0x37198+i*24; w=u32(o+16); ids.append(w&0xff); flags[(w>>16)&0xffff]+=1; handlers.append(u32(o+4))
print("view ids sorted",sorted(ids))
print("unique",len(set(ids)),"minmax",min(ids),max(ids),"missing 0..160",[x for x in range(161) if x not in ids])
print("flags u16@+18",flags)
print("byte+17 set",set(d[0x37198+i*24+17] for i in range(110)))
print("handler range",hex(min(handlers)),hex(max(handlers)),"all odd",all(h&1 for h in handlers),"unique",len(set(handlers)))
print("name ptr range",hex(min(u32(0x37198+i*24) for i in range(110))),hex(max(u32(0x37198+i*24) for i in range(110))))
print("w/h set",collections.Counter((struct.unpack_from('<HH',d,0x37198+i*24+20)) for i in range(110)))
# preceding region as 24B records from 0x37000
print("\npreceding 0x37000..0x37198 as 24B:")
for i in range(17):
    o=0x37000+i*24; print(i,hex(o),[hex(u32(o+4*j)) for j in range(6)])
print("\nafter table pointers:")
for i in range(32):
    o=0x37be8+i*4; print(i,hex(o),hex(u32(o)))
# region boundaries sample
for o in [0x200,0x340,0x1000,0xcf80,0xe000,0x1fff0,0x20000,0x36c40,0x37000,0x14c500,0x1539b0,0x155700,0x158500,0x18e000,0x196c50,0x19a1c0,0x19b4a0]:
    print(f"@{o:#x} {d[o:o+48].hex()} ascii={''.join(chr(c) if 32<=c<127 else '.' for c in d[o:o+48])}")
for target in [0x1000e000,0x10020000,0x1000cf94,0x10037000,0x1019b6a0,0x1019b880,0x10036c4e]:
    hits=[o for o in range(0,len(d)-3,4) if u32(o)==target]
    print(f"literal {target:#x} {[hex(h) for h in hits[:20]]} count={len(hits)}")
# strings
strs=[]
for m in re.finditer(rb'[\x20-\x7e]{4,}',d):
    strs.append((m.start(),m.group().decode()))
print(f"\nstrings >=4: {len(strs)}")
def show(title,pat,limit=120):
    print(f"\n== {title} /{pat}/ ==")
    n=0
    for o,s in strs:
        if re.search(pat,s,re.I):
            print(f"{o:#x} {B+o:#x} {s[:160]}"); n+=1
            if n>=limit: break
    print(f"shown {n}")
show("lvgl",r'\blv_|lvgl|lv_obj|lv_disp|lv_indev')
show("fs",r'f_open|f_read|f_write|/NOR:|/NAND:|FAT|fatfs|fs_open|disk_|sdfs|udisk|/SD:')
show("display",r'panel|lcd|display|framebuffer|fb_|flush|410|502|CST820|CHSC|touch|input_dev')
show("font",r'font|freetype|glyph|emoji')
show("thread/timer zephyr",r'k_thread|k_timer|k_sem|k_mutex|k_msgq|k_work|zephyr|thread_create|os_thread|pthread|sys_clock|k_uptime|k_sleep|k_msleep')
show("shell/AT",r'\bshell\b|AT\+|at_cmd|uart.*shell|console')
show("view/app/launcher",r'view|launcher|applist|app_list|default_app|ui_view|view_stack|msgbox')
show("factory/test",r'factory|aging|test_|_test|diagnos|engineer')
show("paths",r'\.(c|h|cpp|py|json|bin|act|png|jpg|ttf|font)\b|/home/|/Users/|[A-Za-z]:\\')
show("malloc/heap",r'malloc|k_malloc|heap|mem_pool|lv_mem|psram|sram')
show("ble/host msg",r'ble_|bluetooth|host.*msg|send_msg|recv_msg')
