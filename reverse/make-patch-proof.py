#!/usr/bin/env python3
"""Build the trivial reversible patch-proof images (emulator only).

app-patched.bin            fixtures/app.bin with UART string
                           'default_app: %s' -> 'PATCHED_app: %s'
                           (offset 0x15b69e, same length) and both ACTH
                           checksums rebuilt.
app-patched-nochecksum.bin same string patch, checksums left stale
                           (tests whether anything verifies them).
nor-patched.bin            fixtures/nor.bin with language-pack string
                           'Exercise' -> 'MuseTest' (NOR offset 0x5e3aef,
                           same length; visible as first App List row).

ACTH checksum rule (from cmf-watch-utils emu/preview.py wp1_ui_preview and
the QEMU capacity-trampoline patch): size = u32@24; u32@28 =
0xffffffff - sum32(app[512:512+size]); then u32@32 = 0 and u32@32 =
0xffffffff - sum32(app[:512]). Valid image: header sum32 == 0xffffffff and
(body sum32 + u32@28) & 0xffffffff == 0xffffffff.
"""
import hashlib, struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE.parent / "emulator-work/fixtures"

def sum32(b):
    return sum(struct.unpack("<%dI" % (len(b) // 4), b[: len(b) // 4 * 4])) & 0xFFFFFFFF

def fix_acth(app: bytearray):
    size = struct.unpack_from("<I", app, 24)[0]
    struct.pack_into("<I", app, 28, 0xFFFFFFFF - sum32(app[512:512 + size]))
    struct.pack_into("<I", app, 32, 0)
    struct.pack_into("<I", app, 32, 0xFFFFFFFF - sum32(app[:512]))

def check_acth(app: bytes):
    size = struct.unpack_from("<I", app, 24)[0]
    return (sum32(app[:512]) == 0xFFFFFFFF and
            (sum32(app[512:512 + size]) + struct.unpack_from("<I", app, 28)[0]) & 0xFFFFFFFF == 0xFFFFFFFF)

def patch(data: bytes, offset: int, old: bytes, new: bytes) -> bytearray:
    assert len(old) == len(new)
    assert data[offset:offset + len(old)] == old, (hex(offset), data[offset:offset + len(old)])
    out = bytearray(data); out[offset:offset + len(new)] = new; return out

def report(name, data, orig):
    diff = [i for i in range(len(data)) if data[i] != orig[i]]
    print(f"{name}: {len(data)} B sha256={hashlib.sha256(data).hexdigest()}")
    print(f"  diff vs fixture: {len(diff)} bytes at {[hex(i) for i in diff]}")

app = (FIX / "app.bin").read_bytes()
assert check_acth(app), "fixture app.bin ACTH checksums invalid?!"
patched = patch(app, 0x15B69E, b"default_app: %s", b"PATCHED_app: %s")
(HERE / "app-patched-nochecksum.bin").write_bytes(patched)
report("app-patched-nochecksum.bin", bytes(patched), app)
print("  ACTH valid:", check_acth(bytes(patched)))
fix_acth(patched)
(HERE / "app-patched.bin").write_bytes(patched)
report("app-patched.bin", bytes(patched), app)
print("  ACTH valid:", check_acth(bytes(patched)))

nor = (FIX / "nor.bin").read_bytes()
# 'Exercise' lives in bt_watch.eng inside the res_a SDFS (NOR 0x200000,
# 49 files). The guest verifies SDFS checksums at boot: patching the string
# alone gives UART 'check fail:...!=0xa590824d' + '/NOR:A check fail' and the
# UI never leaves the boot logo. Rebuild all three sum32 checksums:
# file-entry (@entry+28), SDFS body (@hdr+28), SDFS table (@hdr+24, last,
# because the entry checksum is part of the table).
nor_patched = patch(nor, 0x5E3AEF, b"Exercise", b"MuseTest")
(HERE / "nor-patched-nochecksum.bin").write_bytes(nor_patched)
report("nor-patched-nochecksum.bin", bytes(nor_patched), nor)
SDFS = 0x200000
count, end = struct.unpack_from("<II", nor_patched, SDFS + 12)[0], struct.unpack_from("<I", nor_patched, SDFS + 16)[0]
start = (32 + count * 32 + 63) // 64 * 64
for i in range(count):
    at = SDFS + 32 + i * 32
    off, size = struct.unpack_from("<II", nor_patched, at + 12)
    if off <= 0x5E3AEF - SDFS < off + size:
        name = bytes(nor_patched[at:at + 12]).split(b"\0")[0]
        struct.pack_into("<I", nor_patched, at + 28, sum32(nor_patched[SDFS + off:SDFS + off + size]))
        print(f"  SDFS file {name} off={off:#x} size={size:#x} entry checksum refixed")
struct.pack_into("<I", nor_patched, SDFS + 28, sum32(nor_patched[SDFS + start:SDFS + end]))
struct.pack_into("<I", nor_patched, SDFS + 24, sum32(nor_patched[SDFS + 32:SDFS + 32 + 32 * count]))
(HERE / "nor-patched.bin").write_bytes(nor_patched)
report("nor-patched.bin", bytes(nor_patched), nor)
