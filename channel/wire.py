#!/usr/bin/env python3
"""Host-channel wire framing + emulator mailbox transport.

Frame (<=128 B, identical to the planned BLE GATT host messages):
  type u8, flags u8, turn u16, seq u16, payload_len u16,
  payload[<=118], crc16-ccitt u16 LE over header+payload.

Transport in the emulator: PSRAM mailbox at guest 0x187e0000 (host
view; guest loader uses uncached alias 0x1c7e0000), accessed through
the QEMU gdb stub (rsp.py).  Two 32-slot rings of 132 B slots
{u32 len, frame[128]}; producer writes slot(s) then bumps its write
counter in the header, consumer bumps its read counter.  On hardware
only this transport shim changes (BLE GATT); frames stay identical.
"""
import struct
import time

from rsp import RSP

PAYLOAD_MAX = 118
FRAME_MAX = 128

HELLO, HELLO_ACK = 0x01, 0x02
PTT_START, AUDIO_UP, PTT_STOP, PTT_CANCEL = 0x10, 0x11, 0x12, 0x13
STATE, TTS_START, AUDIO_DOWN, TTS_END, PLAY_DONE = 0x20, 0x23, 0x24, 0x25, 0x26
ERROR, PING, PONG = 0x30, 0x31, 0x32
CAPTION, ACK = 0x40, 0x41
# phone-provided capabilities (watch asks, phone does it):
# PHONE_REQ payload: kind u8 (1=camera, 2=location), req_id u16
# PHONE_RESP payload: kind u8, req_id u16, status u8, metadata...
PHONE_REQ, PHONE_RESP = 0x50, 0x51
# parity additions (0x60+ range, see channel/PARITY-NOTES.md):
# APPROVAL_REQ p->w: id u16, kind u8; card bitmap follows as CAPTION
#   stream with purpose=1 in flags bits1-2. APPROVAL_DECISION w->p:
#   id u16, decision u8 (1 approve, 0 deny).
# HISTORY_META p->w: count u8; bitmap follows as CAPTION purpose=2.
# NOTE_START/NOTE_STOP w->p; transcript = CAPTION purpose=3.
# QUEUE_ITEM w->p: qseq u16, kind u8 (1 camera,2 location,3 note),
#   arg u16. QUEUE_ACK p->w: qseq u16. Store-and-forward, in order.
APPROVAL_REQ, APPROVAL_DECISION = 0x60, 0x61
HISTORY_META, NOTE_START, NOTE_STOP = 0x63, 0x64, 0x65
QUEUE_ITEM, QUEUE_ACK = 0x66, 0x67
PURPOSE_CAPTION, PURPOSE_APPROVAL = 0, 1
PURPOSE_HISTORY, PURPOSE_TRANSCRIPT = 2, 3
FLAG_LAST = 0x01

NAMES = {0x01: "HELLO", 0x02: "HELLO_ACK", 0x10: "PTT_START",
         0x11: "AUDIO_UP", 0x12: "PTT_STOP", 0x13: "PTT_CANCEL",
         0x20: "STATE", 0x23: "TTS_START", 0x24: "AUDIO_DOWN",
         0x25: "TTS_END", 0x26: "PLAY_DONE", 0x30: "ERROR",
         0x31: "PING", 0x32: "PONG", 0x40: "CAPTION", 0x41: "ACK", 0x50: "PHONE_REQ",
         0x51: "PHONE_RESP", 0x60: "APPROVAL_REQ",
         0x61: "APPROVAL_DECISION", 0x63: "HISTORY_META",
         0x64: "NOTE_START", 0x65: "NOTE_STOP",
         0x66: "QUEUE_ITEM", 0x67: "QUEUE_ACK"}


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def encode(ftype, turn, seq, payload=b"", flags=0):
    assert len(payload) <= PAYLOAD_MAX
    head = struct.pack("<BBHHH", ftype, flags, turn & 0xFFFF, seq & 0xFFFF,
                       len(payload))
    body = head + payload
    return body + struct.pack("<H", crc16(body))


def decode(frame):
    """-> (type, flags, turn, seq, payload) or raise ValueError."""
    if len(frame) < 10:
        raise ValueError("short frame")
    ftype, flags, turn, seq, plen = struct.unpack_from("<BBHHH", frame)
    if len(frame) != 10 + plen or plen > PAYLOAD_MAX:
        raise ValueError(f"bad length plen={plen} frame={len(frame)}")
    crc_stored, = struct.unpack_from("<H", frame, 8 + plen)
    if crc16(frame[:8 + plen]) != crc_stored:
        raise ValueError("crc16 mismatch")
    return ftype, flags, turn, seq, frame[8:8 + plen]


MB = 0x187E0000
MB_MAGIC = 0x3148434D  # 'MCH1'
SLOTS = 32
SLOT_SIZE = 132
W2H_OFF = 0x1000
H2W_OFF = 0x3000
# header word offsets
H_MAGIC, H_VER, H_GUEST_EPOCH, H_HOST_EPOCH = 0, 4, 8, 12
H_W2H_WRITE, H_W2H_READ, H_H2W_WRITE, H_H2W_READ = 16, 20, 24, 28
H_GUEST_READY, H_HOST_READY = 32, 36


class Mailbox:
    """Phone-stub side of the PSRAM mailbox (via QEMU gdb stub)."""

    def __init__(self, port=12400, log=print):
        self.rsp = RSP(port)
        self.log = log
        self.guest_epoch = None
        self.h2w_write = 0   # our producer counter (mirrors header)
        self.w2h_read = 0    # our consumer counter (mirrors header)
        self.stats = {"rsp_reads": 0, "rsp_writes": 0,
                      "bytes_read": 0, "bytes_written": 0}

    def close(self):
        self.rsp.close()

    def _read(self, addr, n):
        self.stats["rsp_reads"] += 1
        self.stats["bytes_read"] += n
        return self.rsp.read(addr, n)

    def _write(self, addr, data):
        self.stats["rsp_writes"] += 1
        self.stats["bytes_written"] += len(data)
        self.rsp.write(addr, data)

    def header(self):
        raw = self._read(MB, 40)
        words = struct.unpack("<10I", raw)
        return {
            "magic": words[0], "ver": words[1] & 0xFFFF,
            "guest_epoch": words[2], "host_epoch": words[3],
            "w2h_write": words[4], "w2h_read": words[5],
            "h2w_write": words[6], "h2w_read": words[7],
            "guest_ready": words[8], "host_ready": words[9],
        }

    def wait_guest(self, timeout=30.0, expect_new=False):
        """Wait for loader mailbox init; resync counters on epoch change.
        Returns True if this is a new guest epoch (app relaunch).
        expect_new: keep waiting until epoch differs from the current
        one (stale ready mailbox from a previous app run)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            h = self.header()
            if expect_new and h["guest_epoch"] == self.guest_epoch \
                    and h["w2h_write"] == self.w2h_read:
                # Relaunch may reuse the loader image without bumping
                # epoch (verified); a fresh app HELLO queued in w2h
                # (w2h_write advancing past our read counter) is the
                # other resync signal.
                time.sleep(0.25)
                continue
            if h["magic"] == MB_MAGIC and h["guest_ready"]:
                new_epoch = h["guest_epoch"] != self.guest_epoch \
                    or expect_new
                if new_epoch:
                    self.guest_epoch = h["guest_epoch"]
                    self.h2w_write = h["h2w_write"]
                    self.w2h_read = h["w2h_read"]
                    # claim host side
                    self._write(MB + H_HOST_EPOCH,
                                struct.pack("<I", (h["host_epoch"] + 1) & 0xFFFFFFFF))
                    self._write(MB + H_HOST_READY, struct.pack("<I", 1))
                    self.log(f"mailbox: guest_epoch={self.guest_epoch} "
                             f"counters h2w={self.h2w_write} w2h_read={self.w2h_read}")
                return new_epoch
            time.sleep(0.25)
        raise TimeoutError("guest mailbox never became ready")

    def send_frames(self, frames, timeout=30.0):
        """Write frames into h2w ring, batching contiguous slots."""
        deadline = time.time() + timeout
        i = 0
        while i < len(frames):
            h = self.header()
            if h["guest_epoch"] != self.guest_epoch:
                raise IOError("guest epoch changed mid-send (app relaunched?)")
            free = SLOTS - (self.h2w_write - h["h2w_read"])
            if free <= 0:
                if time.time() > deadline:
                    raise TimeoutError("h2w ring full, guest not draining")
                time.sleep(0.1)
                continue
            batch = frames[i:i + free]
            # write slots, splitting at ring wrap; contiguous runs in
            # single RSP writes (chunked to 1024 B inside rsp.write);
            # whole batch in one stop/continue transaction
            self.rsp.begin()
            try:
                j = 0
                while j < len(batch):
                    slot = (self.h2w_write + j) & (SLOTS - 1)
                    run = min(len(batch) - j, SLOTS - slot)
                    blob = b"".join(
                        struct.pack("<I", len(f)) + f.ljust(FRAME_MAX, b"\0")
                        for f in batch[j:j + run])
                    self._write(MB + H2W_OFF + slot * SLOT_SIZE, blob)
                    j += run
                self.h2w_write += len(batch)
                self._write(MB + H_H2W_WRITE,
                            struct.pack("<I", self.h2w_write))
            finally:
                self.rsp.end()
            i += len(batch)

    def send_frame(self, frame, timeout=30.0):
        self.send_frames([frame], timeout)

    def recv_frames(self, timeout=0.0):
        """Drain available w2h frames. Waits up to timeout for >=1."""
        deadline = time.time() + timeout
        while True:
            h = self.header()
            avail = h["w2h_write"] - self.w2h_read
            if avail > 0:
                frames = []
                done = 0
                self.rsp.begin()
                try:
                    while done < avail:
                        slot = (self.w2h_read + done) & (SLOTS - 1)
                        run = min(avail - done, SLOTS - slot)
                        blob = self._read(MB + W2H_OFF + slot * SLOT_SIZE,
                                          run * SLOT_SIZE)
                        for k in range(run):
                            ln, = struct.unpack_from("<I", blob,
                                                     k * SLOT_SIZE)
                            if 0 < ln <= FRAME_MAX:
                                frames.append(blob[k * SLOT_SIZE + 4:
                                                   k * SLOT_SIZE + 4 + ln])
                        done += run
                    self.w2h_read += avail
                    self._write(MB + H_W2H_READ,
                                struct.pack("<I", self.w2h_read))
                finally:
                    self.rsp.end()
                return frames
            if time.time() >= deadline:
                return []
            time.sleep(0.2)  # RSP stop/continue polling starves guest if faster
