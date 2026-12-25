#!/usr/bin/env python3
"""Muse voice protocol v1 (see ../../voice/PROTOCOL.md).

One frame == one host message (<=128 B in the WP2 model; larger only if
negotiated in HELLO). On a stream socket the simulation adds a u16-LE
length prefix OUTSIDE the frame; that prefix is transport framing, not
part of the protocol and not sent over BLE.
"""
import struct

HEADER = struct.Struct("<BBHHH")  # type, flags, turn_id, seq, payload_len
HEADER_SIZE = HEADER.size  # 8
DEFAULT_MAX_FRAME = 128

# frame types
HELLO, HELLO_ACK = 0x01, 0x02
PTT_START, AUDIO_UP, PTT_STOP, PTT_CANCEL = 0x10, 0x11, 0x12, 0x13
STATE, TRANSCRIPT, ANSWER_TEXT = 0x20, 0x21, 0x22
TTS_START, AUDIO_DOWN, TTS_END, PLAY_DONE = 0x23, 0x24, 0x25, 0x26
ERROR, PING, PONG = 0x30, 0x31, 0x32

FLAG_LAST = 0x01
FLAG_STATE_PRESENT = 0x04  # audio payload starts: predictor i16 LE, index u8

CODEC_PCM16, CODEC_IMA_ADPCM, CODEC_OPUS_RESERVED = 0, 1, 2
RATE_CODE = {8000: 0, 16000: 1, 24000: 2, 32000: 3, 48000: 4}
CODE_RATE = {v: k for k, v in RATE_CODE.items()}

STATE_THINKING, STATE_SPEAKING, STATE_IDLE, STATE_ERROR = 1, 2, 3, 4
ERR_BAD_FRAME, ERR_SEQ_GAP, ERR_UNSUPPORTED, ERR_BUSY, ERR_NO_HOST = 1, 2, 3, 4, 5


def encode(ftype, turn, seq, payload=b"", flags=0):
    return HEADER.pack(ftype, flags, turn & 0xFFFF, seq & 0xFFFF, len(payload)) + payload


def decode(frame):
    if len(frame) < HEADER_SIZE:
        raise ValueError("short frame")
    ftype, flags, turn, seq, plen = HEADER.unpack_from(frame)
    payload = frame[HEADER_SIZE:]
    if plen != len(payload):
        raise ValueError(f"payload_len {plen} != actual {len(payload)}")
    return ftype, flags, turn, seq, payload


def audio_start_payload(codec, rate, channels=1, frame_ms=30, total_samples=0):
    # codec u8, rate_code u8, channels u8, frame_ms u8, total_samples u32 LE
    return struct.pack("<BBBBI", codec, RATE_CODE[rate], channels, frame_ms, total_samples)


def parse_audio_start(payload):
    codec, rc, ch, fms, total = struct.unpack("<BBBBI", payload[:8])
    return codec, CODE_RATE[rc], ch, fms, total


def end_payload(total_frames, total_samples, duration_ms):
    # total_frames u16, total_samples u32, duration_ms u16 (all LE)
    return struct.pack("<HIH", total_frames, total_samples, duration_ms)


def parse_end(payload):
    return struct.unpack("<HIH", payload[:8])


def chunk_utf8(data: bytes, max_payload: int):
    """Split UTF-8 bytes into <=max_payload chunks on character boundaries."""
    chunks, cur = [], b""
    for ch in data.decode("utf-8"):
        b = ch.encode("utf-8")
        if len(cur) + len(b) > max_payload and cur:
            chunks.append(cur)
            cur = b
        else:
            cur += b
    if cur or not chunks:
        chunks.append(cur)
    return chunks


def chunk_bytes(data: bytes, max_payload: int):
    return [data[i:i + max_payload] for i in range(0, len(data), max_payload)] or [b""]


# ---- IMA-ADPCM (standard IMA/DVI, 4 bit/sample, low nibble first) ----
_STEP = [7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37,
         41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173,
         190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658,
         724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066,
         2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
         6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289,
         16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767]
_INDEX = [-1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8]


class AdpcmEncoder:
    def __init__(self):
        self.pred, self.idx = 0, 0

    def encode_sample(self, sample):
        step = _STEP[self.idx]
        diff = sample - self.pred
        code = 0
        if diff < 0:
            code, diff = 8, -diff
        delta = step >> 3
        if diff >= step:
            code |= 4; diff -= step; delta += step
        if diff >= step >> 1:
            code |= 2; diff -= step >> 1; delta += step >> 1
        if diff >= step >> 2:
            code |= 1; delta += step >> 2
        self.pred += -delta if code & 8 else delta
        self.pred = max(-32768, min(32767, self.pred))
        self.idx = max(0, min(88, self.idx + _INDEX[code]))
        return code

    def encode(self, samples):
        if len(samples) % 2:
            samples = list(samples) + [samples[-1] if samples else 0]
        out = bytearray()
        for i in range(0, len(samples), 2):
            out.append(self.encode_sample(samples[i]) |
                       (self.encode_sample(samples[i + 1]) << 4))
        return bytes(out)


class AdpcmDecoder:
    def __init__(self):
        self.pred, self.idx = 0, 0

    def decode_code(self, code):
        step = _STEP[self.idx]
        delta = step >> 3
        if code & 4:
            delta += step
        if code & 2:
            delta += step >> 1
        if code & 1:
            delta += step >> 2
        self.pred += -delta if code & 8 else delta
        self.pred = max(-32768, min(32767, self.pred))
        self.idx = max(0, min(88, self.idx + _INDEX[code]))
        return self.pred

    def decode(self, data):
        out = []
        for byte in data:
            out.append(self.decode_code(byte & 0x0F))
            out.append(self.decode_code(byte >> 4))
        return out
