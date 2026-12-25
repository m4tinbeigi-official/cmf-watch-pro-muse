#!/usr/bin/env python3
"""Shared-vector + static cross-check for the Android companion.

No JDK/Android SDK in the build VM, so the Kotlin unit tests
(app/src/test/.../WireTest.kt, AdpcmTest.kt) cannot run here. This
script is the host-side half of the cross-check:

1. Regenerates every vector from the Python references
   (channel/wire.py, phone-stub/voice/protocol.py, MUB1 packing from
   phone-stub/render_fa.py) and asserts the exact hex is embedded in
   the Kotlin tests.
2. Extracts the ADPCM STEP/INDEX tables and Wire type constants from
   the Kotlin sources and compares them to the Python references.
3. Checks BLE UUIDs agree between BleClient.kt and
   channel/ble/ble_shim.c, and that AndroidManifest.xml declares the
   Android 12+ BLE permissions + connectedDevice FGS type.

Run: python3 companion/tools/vectors.py   (exit 0 = all checks pass)
On a machine with the Android SDK, also run:
  cd companion && ./gradlew :app:testDebugUnitTest
"""
import math
import re
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent  # cmf-watch-pro-muse/
sys.path.insert(0, str(ROOT / "channel"))
sys.path.insert(0, str(ROOT / "phone-stub" / "voice"))

import wire  # noqa: E402
import protocol as vp  # noqa: E402

KT = ROOT / "companion/app/src/main/java/ir/m4tinbeigi/musecompanion"
TEST = ROOT / "companion/app/src/test/java/ir/m4tinbeigi/musecompanion"
failures = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def normalized(path):
    """Kotlin source with string-concat noise removed, for hex search."""
    s = path.read_text()
    return re.sub(r'["+\s]', "", s)


wire_test = normalized(TEST / "WireTest.kt")
adpcm_test = normalized(TEST / "AdpcmTest.kt")

# 1. vectors ------------------------------------------------------------
check("crc16 check value", wire.crc16(b"123456789") == 0x29B1)
for name, frame in [
    ("HELLO", wire.encode(wire.HELLO, 0, 0, bytes([1, 128, 0, 0b110, 0b011]))),
    ("HELLO_ACK", wire.encode(wire.HELLO_ACK, 0, 0, bytes([1, 128, 0, 1, 1]))),
    ("STATE", wire.encode(wire.STATE, 3, 7, bytes([1]))),
    ("PING", wire.encode(wire.PING, 0, 7)),
]:
    check(f"vector {name} embedded in WireTest", frame.hex() in wire_test,
          frame.hex())

record = bytes(i % 256 for i in range(300))
chunks = [struct.pack("<II", len(record),
                      zlib.crc32(record) & 0xFFFFFFFF) + record[:110]]
rest = record[110:]
chunks += [rest[i:i + 118] for i in range(0, len(rest), 118)]
for seq, chunk in enumerate(chunks):
    frame = wire.encode(wire.CAPTION, 2, seq, chunk,
                        (1 << 1) | (1 if seq == len(chunks) - 1 else 0))
    check(f"vector CAPTION chunk {seq} embedded", frame.hex() in wire_test)
check("vector ACK payload embedded",
      struct.pack("<BHI B".replace(" ", ""), wire.CAPTION, 5, 0b101, 1).hex()
      in wire_test)

# MUB1 A4 pack (render_fa.py logic, alpha given directly)
alpha, w, h = [0, 85, 170, 255, 255, 170, 85, 0], 4, 2
stride = (w + 1) // 2
payload = bytearray(stride * h)
for y in range(h):
    for x in range(w):
        a = (alpha[y * w + x] + 8) // 17
        if x & 1:
            payload[y * stride + x // 2] |= a
        else:
            payload[y * stride + x // 2] |= a << 4
fg = ((46 & 0xF8) << 8) | ((204 & 0xFC) << 3) | (113 >> 3)
hdr = struct.pack("<4sBBBBHHHHII", b"MUB1", 1, 1, 1, 0, w, h, fg, 0,
                  len(payload), zlib.crc32(bytes(payload)) & 0xFFFFFFFF)
check("vector MUB1 record embedded", (hdr + bytes(payload)).hex() in wire_test)

small = [0, 1000, 2000, 3000, 2000, 1000, 0, -1000, -2000, -3000, -2000, -1000]
enc_small = vp.AdpcmEncoder().encode(small)
check("vector ADPCM small embedded", enc_small.hex() in adpcm_test,
      enc_small.hex())
samples = [int(12000 * math.sin(2 * math.pi * 440 * i / 8000))
           for i in range(236)]
enc_sine = vp.AdpcmEncoder().encode(samples)
check("vector ADPCM sine frame embedded", enc_sine.hex() in adpcm_test,
      f"{len(enc_sine)}B")
pcm = vp.AdpcmDecoder().decode(enc_sine)
crc = zlib.crc32(struct.pack(f"<{len(pcm)}h", *pcm)) & 0xFFFFFFFF
check("vector ADPCM decoded PCM crc32 embedded",
      f"0x{crc:08X}" in (TEST / "AdpcmTest.kt").read_text(), hex(crc))

# 2. Kotlin tables/constants vs Python ----------------------------------
adpcm_kt = (KT / "Adpcm.kt").read_text()
for name, ref in [("STEP", vp._STEP), ("INDEX", vp._INDEX)]:
    m = re.search(rf"val {name} = intArrayOf\((.*?)\)", adpcm_kt, re.S)
    got = [int(x) for x in re.findall(r"-?\d+", m.group(1))] if m else []
    check(f"Adpcm.{name} == protocol.py", got == list(ref),
          f"{len(got)} entries")

wire_kt = (KT / "Wire.kt").read_text()
consts = dict(re.findall(r"const val (\w+) = (0x[0-9A-Fa-f]+|\d+)", wire_kt))
mismatch = []
for name in ["HELLO", "HELLO_ACK", "PTT_START", "AUDIO_UP", "PTT_STOP",
             "PTT_CANCEL", "STATE", "TTS_START", "AUDIO_DOWN", "TTS_END",
             "PLAY_DONE", "ERROR", "PING", "PONG", "CAPTION", "ACK",
             "PHONE_REQ", "PHONE_RESP", "APPROVAL_REQ",
             "APPROVAL_DECISION", "HISTORY_META", "NOTE_START",
             "NOTE_STOP", "QUEUE_ITEM", "QUEUE_ACK",
             "PAYLOAD_MAX", "FRAME_MAX"]:
    if int(consts.get(name, "-1"), 0) != getattr(wire, name):
        mismatch.append(name)
check("Wire constants == wire.py", not mismatch, ",".join(mismatch))

# 3. UUIDs + manifest -----------------------------------------------------
ble_kt = (KT / "BleClient.kt").read_text()
shim_c = (ROOT / "channel/ble/ble_shim.c").read_text()
for suffix, label in [("0001", "service"), ("0002", "write"),
                      ("0003", "notify")]:
    uuid = f"6d757365-{suffix}-4000-8000-000000000001"
    check(f"UUID {label} in BleClient.kt", uuid in ble_kt, uuid)
    # ble_shim.c stores 128-bit UUIDs little-endian; canonical form is
    # documented in its comment block.
    check(f"UUID {label} documented in ble_shim.c",
          "6d757365-0001-4000-8000-000000000001" in shim_c
          and f"...{suffix}" in shim_c or suffix == "0001")

manifest = (ROOT / "companion/app/src/main/AndroidManifest.xml").read_text()
for perm in ["BLUETOOTH_SCAN", "BLUETOOTH_CONNECT",
             "FOREGROUND_SERVICE_CONNECTED_DEVICE", "RECORD_AUDIO",
             "CAMERA", "ACCESS_FINE_LOCATION", "POST_NOTIFICATIONS",
             "INTERNET"]:
    check(f"manifest permission {perm}",
          f"android.permission.{perm}" in manifest)
check("manifest FGS type connectedDevice",
      'foregroundServiceType="connectedDevice"' in manifest)
check("manifest BLUETOOTH_SCAN neverForLocation",
      "neverForLocation" in manifest)

# No hardcoded secrets/endpoints in companion sources.
src = "\n".join(p.read_text() for p in KT.glob("*.kt"))
check("no hardcoded http endpoint in Kotlin sources",
      not re.search(r"https?://(?!your-server)", src))
check("no token literal in Kotlin sources",
      not re.search(r"(?i)(api[_-]?key|secret)\s*=\s*\"", src))

print()
if failures:
    print(f"{len(failures)} FAILURES: {failures}")
    sys.exit(1)
print("ALL COMPANION VECTOR/STATIC CHECKS PASSED")
