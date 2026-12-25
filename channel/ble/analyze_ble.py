#!/usr/bin/env python3
"""Static BLE/GATT analysis of WP1 stock app.bin (read-only fixture).
Usage: reverse/.venv/bin/python channel/ble/analyze_ble.py <cmd> [args]
Commands: strings <regex> | uuidscan | attrscan | dis <start> <end> |
          callers <addr> | litval <val> | strxref <substr> | dump <addr> <len>
Guest addr = file offset + 0x10000000.
"""
import re, struct, sys, collections
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_MCLASS

P = "../../emulator-work/fixtures/app.bin"
d = open(P, 'rb').read(); B = 0x10000000
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB + CS_MODE_MCLASS); md.detail = True

def u32(o): return struct.unpack_from("<I", d, o)[0]
def u16(o): return struct.unpack_from("<H", d, o)[0]
def cstr(addr, maxlen=120):
    if not (B <= addr < B + len(d)): return None
    o = addr - B; e = d.find(b'\0', o, o + maxlen)
    if e < 0: return None
    try: s = d[o:e].decode()
    except Exception: return None
    return s if s and all(32 <= ord(c) < 127 or c in '\t\n' for c in s) else None

# ---- xref machinery (pattern BL scan + ldr-literal, as thumbdis.py) ----
_bl = None; _ldr = None
def build_xrefs():
    global _bl, _ldr
    if _bl is not None: return
    _bl = collections.defaultdict(list); _ldr = collections.defaultdict(list)
    for off in range(0x200, 0x155000, 2):
        h = u16(off)
        if 0x4800 <= h <= 0x4fff:
            imm = (h & 0xff) * 4; pc = B + off + 4
            lit = ((pc & ~3) + imm)
            if B <= lit < B + len(d): _ldr[lit - B].append(B + off)
        if 0xf000 <= h <= 0xf7ff and off + 4 <= len(d):
            h2 = u16(off + 2)
            if 0xf800 <= h2 <= 0xffff:
                ins = list(md.disasm(d[off:off+4], B + off))
                if ins and ins[0].mnemonic == 'bl':
                    try: _bl[int(ins[0].op_str.lstrip('#'), 0)].append(B + off)
                    except Exception: pass

def lit_xrefs(val):
    """file offsets holding word==val, with ldr-literal sites loading them"""
    build_xrefs()
    return [(o, _ldr.get(o, [])) for o in range(0, len(d) - 3, 4) if u32(o) == val]

def dis(start, end):
    for i in md.disasm(d[start-B:end-B], start):
        print(f"{i.address:#010x} {i.bytes.hex():<10} {i.mnemonic:<10} {i.op_str}")

def strings_cmd(pat):
    rx = re.compile(pat, re.I)
    for m in re.finditer(rb'[\x20-\x7e\t]{4,}\x00', d):
        s = m.group()[:-1].decode()
        if rx.search(s):
            print(f"{B+m.start():#010x} file {m.start():#x} {s!r}")

KNOWN16 = {
 0x1800:'GAP',0x1801:'GATT',0x180a:'DIS',0x180f:'Battery',0x180d:'HeartRate',
 0x1816:'CSC',0x1814:'RSC',0x1802:'ImmediateAlert',0x1803:'LinkLoss',
 0x1804:'TxPower',0x1812:'HID',0x1805:'CurrentTime',0x181a:'EnvSense',
 0x2800:'PrimarySvcDecl',0x2801:'SecondarySvcDecl',0x2802:'IncludeDecl',
 0x2803:'CharDecl',0x2900:'CharExtProps',0x2901:'CharUserDesc',0x2902:'CCC',
 0x2903:'SCC',0x2904:'CharPresFmt',0x2905:'CharAggFmt',0x2906:'ValidRange',
 0x2907:'ExtReportRef',0x2908:'ReportRef',0x2a00:'DeviceName',0x2a01:'Appearance',
 0x2a02:'PeripheralPrivacy',0x2a03:'ReconnAddr',0x2a04:'PeripheralPrefConnParams',
 0x2a05:'ServiceChanged',0x2a06:'AlertLevel',0x2a07:'TxPowerLevel',
 0x2a19:'BatteryLevel',0x2a23:'SystemID',0x2a24:'ModelNumber',0x2a25:'SerialNumber',
 0x2a26:'FirmwareRev',0x2a27:'HardwareRev',0x2a28:'SoftwareRev',0x2a29:'Manufacturer',
 0x2a2a:'RegCertData',0x2a50:'PnPID',0x2a37:'HRMeasurement',0x2a38:'BodySensorLoc',
 0x2a39:'HRControlPoint',0x2a4d:'Report',0x2a4e:'ProtocolMode',0x2a4b:'ReportMap',
 0x2a4c:'HIDInfo',0x2a4a:'HIDControlPoint',0x2a08:'DateTime',0x2a0f:'LocalTimeInfo',
 0x2a11:'TimeWithDST',0x2a12:'TimeAccuracy',0x2a13:'TimeSource',0x2a14:'RefTimeInfo',
 0x2a16:'TimeUpdateCP',0x2a17:'TimeUpdateState',0x2b29:'ClientSupportedFeatures',
 0x2b2a:'DatabaseHash',0x2b3a:'ServerSupportedFeatures',0x2aea:'??',
 0xfee7:'vendor-fee7',0xfe00:'vendor-fe00',0xff00:'vendor-ff00',
}
# Apple ANCS/AMS 128-bit (canonical); stored LE-reversed in bt_uuid_128
APPLE = {
 'ANCS svc':'7905f431-b5ce-4e99-a40f-4b1e122d00d0',
 'ANCS NotificationSource':'9fbf120d-6301-42d9-8c58-25e699a21dbd',
 'ANCS ControlPoint':'69d1d8f3-45e1-49a8-9821-9bbdfdaad9d9',
 'ANCS DataSource':'22eac6e9-24d6-4bb5-be44-b36ace7c7bfb',
 'AMS svc':'89d3502b-0f36-433a-8ef4-c502ad55f8dc',
 'AMS RemoteCommand':'9b3c81d8-57b1-4a8a-b8df-0e56f7ca51c2',
 'AMS EntityUpdate':'2f7cabce-808d-411f-9a0c-bb92ba96c102',
 'AMS EntityAttribute':'c6b2f38c-23ab-46d8-a6ab-a3a870bbd5d7',
}
def uuid128_bytes(canonical):
    return bytes.fromhex(canonical.replace('-', ''))[::-1]

def uuidscan():
    # 1. Bluetooth base-UUID tail (LE stored): fb349b5f8000008000100000 + xx xx 0000
    tail = bytes.fromhex('fb349b5f8000008000100000')
    print("== base-UUID (16-bit expanded) occurrences ==")
    i = 0
    while True:
        i = d.find(tail, i)
        if i < 0: break
        val = u16(i + 12) if i + 14 <= len(d) else None
        print(f" file {i:#x} addr {B+i:#x} uuid16={val:#06x} {KNOWN16.get(val,'')} ctx={d[max(0,i-4):i+16].hex()}")
        i += 1
    print("== Apple ANCS/AMS 128-bit ==")
    for name, u in APPLE.items():
        for label, pat in [('LE', uuid128_bytes(u)), ('BE', bytes.fromhex(u.replace('-','')))]:
            i = 0
            while True:
                i = d.find(pat, i)
                if i < 0: break
                print(f" {name} {label} file {i:#x} addr {B+i:#x} ctx-before={d[max(0,i-8):i].hex()}")
                i += 1
    # 2. Zephyr bt_uuid_16 structs: {u8 type=0, pad?, u16 val} variants.
    #    struct bt_uuid {u8 type}; bt_uuid_16 {bt_uuid; u16 val} -> bytes 00 xx valLE
    #    (compiler pads to 2-byte align: 00 00 valLE). Count in rodata-ish region.
    print("== candidate bt_uuid_16 structs (00 00 valLE) for known UUIDs, file>=0x140000 ==")
    for val, name in sorted(KNOWN16.items()):
        pat = b'\x00\x00' + struct.pack('<H', val)
        hits = []
        i = 0x140000
        while True:
            i = d.find(pat, i)
            if i < 0: break
            if i % 2 == 0: hits.append(i)
            i += 1
        if hits:
            print(f" {val:#06x} {name}: {[hex(B+h) for h in hits]}")
    # 3. bt_uuid_128 structs: type=2 byte then 16B. Find referenced ones via attrscan instead.

def is_code_ptr(v): return B + 0x200 <= v < B + 0x155000 and (v & 1)
def is_rodata_ptr(v): return B + 0x140000 <= v < B + len(d)

def parse_uuid_struct(addr):
    """addr -> ('16',val) / ('32',val) / ('128',canonical) / None. Zephyr layout guess."""
    if not (B <= addr < B + len(d) - 20): return None
    o = addr - B; t = d[o]
    if t == 0 and d[o+1] == 0:
        return ('16', u16(o + 2))
    if t == 1:
        return ('32', u32(o + 4) if o + 8 <= len(d) else None)
    if t == 2:
        raw = d[o+1:o+17]
        canon = raw[::-1].hex()
        return ('128', f"{canon[:8]}-{canon[8:12]}-{canon[12:16]}-{canon[16:20]}-{canon[20:]}")
    return None

def attrscan():
    """Find bt_gatt_attr-like records: {uuid*, read, write, user_data, handle u16, perm u8, pad}
    stride 20 (Zephyr classic). Score runs of consecutive plausible records."""
    print("== attr-record candidates (stride 20) ==")
    recs = {}
    for o in range(0x100000, len(d) - 20, 4):
        uuid_p, rd, wr, ud = u32(o), u32(o+4), u32(o+8), u32(o+12)
        if not is_rodata_ptr(uuid_p): continue
        u = parse_uuid_struct(uuid_p)
        if not u: continue
        if not (rd == 0 or is_code_ptr(rd)): continue
        if not (wr == 0 or is_code_ptr(wr)): continue
        if rd == 0 and wr == 0 and u[0] == '16' and u[1] not in (0x2800, 0x2801, 0x2802, 0x2803, 0x2902):
            pass  # still possible (CCC handled, decls)
        recs[o] = (uuid_p, u, rd, wr, ud, u16(o+16), d[o+18])
    # group consecutive stride-20
    used = set(); groups = []
    for o in sorted(recs):
        if o in used: continue
        grp = [o]; used.add(o)
        while grp[-1] + 20 in recs:
            grp.append(grp[-1] + 20); used.add(grp[-1])
        if len(grp) >= 2: groups.append(grp)
    for grp in groups:
        print(f"\n-- table @{B+grp[0]:#x} file {grp[0]:#x} n={len(grp)} end {B+grp[-1]+20:#x}")
        for o in grp:
            uuid_p, u, rd, wr, ud, handle, perm = recs[o]
            extra = ''
            if u[0] == '16' and u[1] in (0x2800, 0x2801) and is_rodata_ptr(ud):
                extra = f" svc_uuid={parse_uuid_struct(ud)}"
            if u[0] == '16' and u[1] == 0x2803 and B <= ud < B + len(d) - 8:
                ch_uuid_p = u32(ud - B)
                extra = f" chrc={{uuid@{ch_uuid_p:#x} {parse_uuid_struct(ch_uuid_p)}, val_handle={u16(ud-B+4)}, props={d[ud-B+6]:#04x}}}"
            if u[0] == '16' and u[1] == 0x2902:
                extra = f" ccc_user_data={ud:#x}"
            s = cstr(ud) if is_rodata_ptr(ud) else None
            if s: extra += f" ud_str={s!r}"
            print(f"  {B+o:#x} uuid@{uuid_p:#x} {u} {KNOWN16.get(u[1],'') if u[0]=='16' else ''} "
                  f"read={rd:#x} write={wr:#x} ud={ud:#x} handle={handle} perm={perm:#04x}{extra}")
    print(f"\ntotal candidate records {len(recs)}, groups>=2: {len(groups)}")

if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'strings': strings_cmd(sys.argv[2])
    elif cmd == 'uuidscan': uuidscan()
    elif cmd == 'attrscan': attrscan()
    elif cmd == 'dis': dis(int(sys.argv[2], 0), int(sys.argv[3], 0))
    elif cmd == 'callers':
        build_xrefs(); t = int(sys.argv[2], 0)
        print(hex(t), [hex(x) for x in _bl.get(t, [])], 'count', len(_bl.get(t, [])))
        print(' as literal:', [(hex(B+o), [hex(x) for x in r]) for o, r in lit_xrefs(t | 1)])
    elif cmd == 'litval':
        v = int(sys.argv[2], 0)
        print(hex(v), [(hex(B+o), [hex(x) for x in r]) for o, r in lit_xrefs(v)])
    elif cmd == 'strxref':
        build_xrefs()
        pat = sys.argv[2].encode(); i = 0
        while True:
            i = d.find(pat, i)
            if i < 0: break
            print(f"{sys.argv[2]!r} file {i:#x} addr {B+i:#x} str={cstr(B+i)!r} "
                  f"litxrefs={[(hex(B+o), [hex(x) for x in r]) for o, r in lit_xrefs(B+i)]}")
            i += 1
    elif cmd == 'lits':
        a=int(sys.argv[2],0); n=int(sys.argv[3],0)
        for i in md.disasm(d[a-B:a-B+n], a):
            if i.mnemonic=='ldr' and '[pc' in i.op_str:
                imm=int(i.op_str.split('#')[1].rstrip(']'),0)
                lit=((i.address+4)&~3)+imm; v=u32(lit-B)
                print(f"{i.address:#x} lit@{lit:#x} = {v:#010x} {cstr(v)!r}")
    elif cmd == 'dump':
        a = int(sys.argv[2], 0); n = int(sys.argv[3], 0); o = a - B
        for j in range(0, n, 16):
            chunk = d[o+j:o+j+16]
            print(f"{a+j:#010x} {chunk.hex(' '):<48} {''.join(chr(c) if 32<=c<127 else '.' for c in chunk)}")
            print('   words:', ' '.join(f"{u32(o+j+k):#010x}" for k in range(0, min(16, n-j), 4)))
