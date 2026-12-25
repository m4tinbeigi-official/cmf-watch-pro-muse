#!/usr/bin/env python3
"""Phone stub for the WP1 host channel (emulator mailbox transport).

Implements the phone side of the wire protocol: HELLO handshake,
reliable CAPTION bitmap push (window + ACK bitmap + retransmit),
STATE with ACK, ADPCM audio uplink collection and TTS downlink
streaming.  On hardware this becomes the Android companion; the
frames are identical, only the transport shim changes to BLE GATT.
"""
import struct
import sys
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "phone-stub"))
sys.path.insert(0, str(ROOT / "phone-stub" / "voice"))

import wire  # noqa: E402
from wire import Mailbox  # noqa: E402
import protocol as voice_proto  # noqa: E402  (IMA-ADPCM codec)


class PhoneStub:
    def __init__(self, port=12400, log=print):
        self.mb = Mailbox(port, log=log)
        self.log = log
        self.turn = 0
        self.inbox = []       # decoded frames not yet consumed
        self.bad_frames = 0
        self.queue_log = []   # (qseq, kind, arg) in arrival order
        self._queue_seen = set()

    def close(self):
        self.mb.close()

    # -- frame pump -------------------------------------------------
    def pump(self, timeout=0.0):
        for raw in self.mb.recv_frames(timeout):
            try:
                frame = wire.decode(raw)
            except ValueError as e:
                self.bad_frames += 1
                self.log(f"  stub: bad frame from watch ({e}) len={len(raw)}")
                continue
            if frame[0] == wire.PHONE_REQ:
                self._phone_req(frame)
                continue
            if frame[0] == wire.QUEUE_ITEM:
                self._queue_item(frame)
                continue
            if frame[0] == wire.HELLO:
                # opportunistic reconnect (watch re-HELLOs after a
                # >15 s silence marks the link down)
                self.send(wire.HELLO_ACK, 0, bytes([1, 128, 0, 1, 1]))
                continue
            self.inbox.append(frame)
        return self.inbox

    def _phone_req(self, frame):
        """Watch asks phone for camera/location. Stub replies with
        placeholder metadata only (no real capture/GPS in emulator);
        on hardware the Android companion does the real thing and
        streams back a caption/thumbnail, never raw GPS by default."""
        kind = frame[4][0]
        req = struct.unpack_from("<H", frame[4], 1)[0]
        if kind == 1:  # camera: status, w, h, approx bytes, placeholder
            payload = struct.pack("<BHBHHIB", 1, req, 0, 4032, 3024,
                                  2400000, 1)
            self.log(f"stub: PHONE_REQ camera req={req} -> placeholder "
                     f"4032x3024 ~2.4MB (stub, no real capture)")
        else:  # location: status, accuracy m, placeholder; no coords
            payload = struct.pack("<BHBHB", 2, req, 0, 25, 1)
            self.log(f"stub: PHONE_REQ location req={req} -> placeholder "
                     f"accuracy=25m, coords withheld (stub)")
        self.send(wire.PHONE_RESP, req, payload)

    def _queue_item(self, frame):
        """Store-and-forward item from the watch offline queue.
        ACK every transmission (watch retries until ACK); act only
        on first sight of a qseq.  Camera/location kinds get the
        same placeholder PHONE_RESP as a direct PHONE_REQ."""
        qseq, kind, arg = struct.unpack_from("<HBH", frame[4])
        self.send(wire.QUEUE_ACK, qseq, struct.pack("<H", qseq))
        if qseq in self._queue_seen:
            self.log(f"stub: QUEUE_ITEM qseq={qseq} duplicate, re-ACKed")
            return
        self._queue_seen.add(qseq)
        self.queue_log.append((qseq, kind, arg))
        names = {1: "camera", 2: "location", 3: "note"}
        self.log(f"stub: QUEUE_ITEM qseq={qseq} kind={names.get(kind, kind)}"
                 f" arg={arg} -> ACK (#{len(self.queue_log)} flushed)")
        if kind in (1, 2):
            fake = (wire.PHONE_REQ, 0, frame[2], arg,
                    bytes([kind]) + struct.pack("<H", arg))
            self._phone_req(fake)

    def wait_frame(self, types, timeout=30.0, keep_others=True):
        deadline = time.time() + timeout
        while True:
            # answer app HELLOs opportunistically (unless caller wants them)
            if wire.HELLO not in types:
                rest = []
                for f in self.inbox:
                    if f[0] == wire.HELLO:
                        self.send(wire.HELLO_ACK, 0, bytes([1, 128, 0, 1, 1]))
                    else:
                        rest.append(f)
                self.inbox = rest
            for i, f in enumerate(self.inbox):
                if f[0] in types:
                    return self.inbox.pop(i)
            if time.time() >= deadline:
                raise TimeoutError(
                    f"waiting for {[wire.NAMES.get(t, t) for t in types]}, "
                    f"inbox={[(wire.NAMES.get(f[0], f[0]), f[3]) for f in self.inbox]}")
            self.pump(timeout=min(0.5, max(0.0, deadline - time.time())))

    def send(self, ftype, seq, payload=b"", flags=0, turn=None):
        frame = wire.encode(ftype, self.turn if turn is None else turn,
                            seq, payload, flags)
        self.mb.send_frame(frame)
        return frame

    # -- handshake --------------------------------------------------
    def handshake(self, timeout=30.0, expect_new_epoch=False):
        """Wait for guest mailbox, exchange HELLO both ways."""
        self.mb.wait_guest(timeout, expect_new=expect_new_epoch)
        self.send(wire.HELLO, 0, bytes([1, 128, 0, 0b110, 0b011]))
        # app replies HELLO_ACK to our HELLO and/or sends its own HELLO
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                f = self.wait_frame({wire.HELLO_ACK, wire.HELLO},
                                    timeout=max(0.1, deadline - time.time()))
            except TimeoutError:
                break
            if f[0] == wire.HELLO_ACK:
                self.log("stub: HELLO_ACK from watch, channel up")
                return True
            # app HELLO: answer and keep waiting for its ACK of ours
            self.send(wire.HELLO_ACK, 0, bytes([1, 128, 0, 1, 1]))
            self.log("stub: answered watch HELLO")
        raise TimeoutError("handshake failed")

    def ping(self, timeout=10.0):
        self.send(wire.PING, 7)
        f = self.wait_frame({wire.PONG}, timeout)
        assert f[3] == 7, f
        self.log("stub: PING/PONG ok")

    # -- reliable caption push --------------------------------------
    def send_caption(self, record: bytes, drop_seq=None, corrupt_seq=None,
                     window=8, ack_timeout=1.5, timeout=60.0, purpose=0):
        """Reliable stream of a MUB1 record.  drop_seq/corrupt_seq are
        fault-injection for the robustness test (first transmission
        only).  Returns stats dict."""
        chunks = []
        first = struct.pack("<II", len(record),
                            zlib.crc32(record) & 0xFFFFFFFF) + \
            record[:wire.PAYLOAD_MAX - 8]
        chunks.append(first)
        rest = record[wire.PAYLOAD_MAX - 8:]
        for i in range(0, len(rest), wire.PAYLOAD_MAX):
            chunks.append(rest[i:i + wire.PAYLOAD_MAX])
        n = len(chunks)
        frames = [wire.encode(wire.CAPTION, self.turn, seq, chunks[seq],
                              (purpose << 1) |
                              (wire.FLAG_LAST if seq == n - 1 else 0))
                  for seq in range(n)]
        acked = [False] * n
        sent_once = [False] * n
        stats = {"record_bytes": len(record), "chunks": n,
                 "transmissions": 0, "retransmissions": 0, "acks": 0,
                 "naks": 0, "injected_drop": drop_seq,
                 "injected_corrupt": corrupt_seq}
        t0 = time.time()
        deadline = t0 + timeout
        while not all(acked):
            if time.time() > deadline:
                raise TimeoutError(f"caption incomplete acked={acked}")
            # send up to `window` unacked chunks
            to_send = []
            for seq in range(n):
                if acked[seq] or len(to_send) >= window:
                    continue
                if sent_once[seq] and not getattr(self, "_resend_due", True):
                    continue
                to_send.append(seq)
            batch = []
            for seq in to_send:
                if drop_seq == seq and not sent_once[seq]:
                    self.log(f"  stub: INJECT drop caption seq={seq} "
                             f"(first transmission withheld)")
                    sent_once[seq] = True
                    stats["transmissions"] += 1  # counted as attempted
                    continue
                frame = frames[seq]
                if corrupt_seq == seq and not sent_once[seq]:
                    frame = bytearray(frame)
                    frame[12] ^= 0xFF  # payload byte; crc16 now invalid
                    frame = bytes(frame)
                    self.log(f"  stub: INJECT corrupt caption seq={seq}")
                batch.append(frame)
                if sent_once[seq]:
                    stats["retransmissions"] += 1
                    self.log(f"  stub: retransmit caption seq={seq}")
                sent_once[seq] = True
                stats["transmissions"] += 1
            if batch:
                self.mb.send_frames(batch)
            self._resend_due = False
            # collect ACKs until ack_timeout of silence
            ack_deadline = time.time() + ack_timeout
            while time.time() < ack_deadline and not all(acked):
                self.pump(timeout=max(0.0, ack_deadline - time.time()))
                progressed = False
                acks = [f for f in self.inbox if f[0] == wire.ACK]
                self.inbox = [f for f in self.inbox if f[0] != wire.ACK]
                for f in acks:
                    acked_type, base, bitmap, status = \
                        f[4][0], struct.unpack_from("<H", f[4], 1)[0], \
                        struct.unpack_from("<I", f[4], 3)[0], f[4][7]
                    if acked_type != wire.CAPTION:
                        self.inbox.append(f)
                        continue
                    stats["acks"] += 1
                    if status != 0:
                        stats["naks"] += 1
                        self.log(f"  stub: caption NAK status={status} "
                                 f"base={base} bitmap={bitmap:#010x}")
                    for seq in range(min(base, n)):
                        if not acked[seq]:
                            acked[seq] = True
                            progressed = True
                    for i2 in range(32):
                        seq = base + i2
                        if seq < n and (bitmap >> i2) & 1 and not acked[seq]:
                            acked[seq] = True
                            progressed = True
                    self.log(f"  stub: caption ACK base={base} "
                             f"bitmap={bitmap:#010x} status={status} "
                             f"acked={sum(acked)}/{n}")
                    ack_deadline = time.time() + ack_timeout
                if progressed:
                    self._resend_due = True
                    break
            self._resend_due = True  # timeout: retransmit missing
        stats["seconds"] = round(time.time() - t0, 3)
        stats["bytes_on_wire"] = sum(len(f) for f in frames) + \
            stats["retransmissions"] * (10 + wire.PAYLOAD_MAX)
        self.log(f"stub: caption purpose={purpose} delivered {len(record)}B in {n} chunks, "
                 f"{stats['transmissions']} transmissions "
                 f"({stats['retransmissions']} retrans), "
                 f"{stats['seconds']}s")
        return stats

    # -- parity: approvals / history / notes -------------------------
    def send_approval(self, approval_id, record, kind=1):
        self.send(wire.APPROVAL_REQ, approval_id,
                  struct.pack("<HB", approval_id, kind))
        self.log(f"stub: APPROVAL_REQ id={approval_id} kind={kind}, "
                 f"sending card bitmap")
        return self.send_caption(record, purpose=wire.PURPOSE_APPROVAL)

    def wait_decision(self, approval_id, timeout=30.0):
        f = self.wait_frame({wire.APPROVAL_DECISION}, timeout)
        aid, decision = struct.unpack_from("<HB", f[4])
        assert aid == approval_id, (aid, approval_id)
        self.log(f"stub: APPROVAL_DECISION id={aid} "
                 f"decision={'APPROVE' if decision else 'DENY'}")
        return decision

    def send_history(self, count, record):
        self.send(wire.HISTORY_META, 0, bytes([count]))
        self.log(f"stub: HISTORY_META count={count}, sending bitmap")
        return self.send_caption(record, purpose=wire.PURPOSE_HISTORY)

    def send_transcript(self, record):
        return self.send_caption(record, purpose=wire.PURPOSE_TRANSCRIPT)

    def send_state(self, state, timeout=15.0):
        """STATE is reliable control: retransmit until ACKed."""
        seq = int(time.time() * 10) & 0xFFFF
        deadline = time.time() + timeout
        attempts = 0
        while time.time() < deadline:
            self.send(wire.STATE, seq, bytes([state]))
            attempts += 1
            try:
                while True:
                    f = self.wait_frame({wire.ACK}, timeout=1.5)
                    if f[4][0] == wire.STATE and \
                            struct.unpack_from("<H", f[4], 1)[0] == seq:
                        self.log(f"stub: STATE {state} acked "
                                 f"(attempt {attempts})")
                        return attempts
            except TimeoutError:
                self.log(f"  stub: STATE {state} no ACK, retransmitting")
        raise TimeoutError(f"STATE {state} never acked")

    # -- voice turn ---------------------------------------------------
    def recv_turn(self, timeout=60.0, first=None):
        """Collect PTT_START + AUDIO_UP* + PTT_STOP.  Returns stats +
        decoded PCM (simulated mic on the watch side)."""
        f = first or self.wait_frame({wire.PTT_START}, timeout)
        self.turn = f[2]
        self.log(f"stub: PTT_START turn={self.turn} payload={f[4].hex()}")
        adpcm = bytearray()
        seqs = []
        deadline = time.time() + timeout
        while True:
            f = self.wait_frame({wire.AUDIO_UP, wire.PTT_STOP, wire.PTT_CANCEL},
                                timeout=max(0.1, deadline - time.time()))
            if f[0] == wire.PTT_CANCEL:
                raise IOError("watch cancelled turn")
            if f[0] == wire.PTT_STOP:
                total_frames, total_samples, dur = \
                    struct.unpack_from("<HIH", f[4])
                break
            seqs.append(f[3])
            adpcm += f[4]
        assert seqs == list(range(len(seqs))), f"uplink seq gap: {seqs[:20]}..."
        dec = voice_proto.AdpcmDecoder()
        pcm = dec.decode(bytes(adpcm))
        pcm_bytes = struct.pack(f"<{len(pcm)}h", *pcm)
        rms = (sum(s * s for s in pcm) / max(1, len(pcm))) ** 0.5
        stats = {"uplink_frames": len(seqs), "uplink_adpcm_bytes": len(adpcm),
                 "uplink_samples": len(pcm), "end_total_frames": total_frames,
                 "end_total_samples": total_samples, "end_duration_ms": dur,
                 "pcm_crc32": zlib.crc32(pcm_bytes) & 0xFFFFFFFF,
                 "pcm_rms": round(rms, 1), "seq_contiguous": True}
        self.log(f"stub: uplink {len(seqs)} frames {len(adpcm)}B ADPCM, "
                 f"{len(pcm)} samples, rms={rms:.0f}, "
                 f"pcm_crc32={stats['pcm_crc32']:#010x}")
        return stats

    def stream_tts(self, adpcm: bytes, total_samples: int, timeout=120.0):
        """TTS_START + AUDIO_DOWN* + TTS_END (no retransmit; seq +
        end totals + PLAY_DONE pcm_crc verify integrity)."""
        start = struct.pack("<BBBBI", 1, 1, 1, 15, total_samples)
        self.send(wire.TTS_START, 0, start)
        chunks = [adpcm[i:i + wire.PAYLOAD_MAX]
                  for i in range(0, len(adpcm), wire.PAYLOAD_MAX)]
        frames = [wire.encode(wire.AUDIO_DOWN, self.turn, seq, chunks[seq],
                              wire.FLAG_LAST if seq == len(chunks) - 1 else 0)
                  for seq in range(len(chunks))]
        t0 = time.time()
        # batch into ring-sized groups; mailbox send waits for drain
        for i in range(0, len(frames), 24):
            self.mb.send_frames(frames[i:i + 24], timeout=timeout)
        end = struct.pack("<HIH", len(chunks), total_samples,
                          total_samples // 16)
        self.send(wire.TTS_END, 0, end)
        stats = {"downlink_frames": len(chunks),
                 "downlink_adpcm_bytes": len(adpcm),
                 "seconds": round(time.time() - t0, 3)}
        self.log(f"stub: downlink {len(chunks)} frames {len(adpcm)}B ADPCM "
                 f"sent in {stats['seconds']}s")
        return stats

    def wait_play_done(self, timeout=30.0):
        f = self.wait_frame({wire.PLAY_DONE}, timeout)
        frames, samples, dur, crc = struct.unpack_from("<HIHI", f[4])
        stats = {"play_done_frames": frames, "play_done_samples": samples,
                 "play_done_duration_ms": dur, "play_done_pcm_crc32": crc}
        self.log(f"stub: PLAY_DONE frames={frames} samples={samples} "
                 f"pcm_crc32={crc:#010x}")
        return stats
