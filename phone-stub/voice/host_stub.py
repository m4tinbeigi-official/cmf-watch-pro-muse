#!/usr/bin/env python3
"""Simulated phone companion (host stub) for the Muse voice loop.

Receives PTT audio frames, decodes IMA-ADPCM, then replies with a FIXTURE
transcript (no STT is installed in this VM), a canned Persian answer text,
and a FIXTURE TTS waveform (formant-like synth, NOT speech; no espeak-ng /
piper is installed). Everything is labeled as fixture in the log.
"""
import math, struct, wave
from pathlib import Path

import protocol as P

FIXTURE_TRANSCRIPT = "What is the weather in Tehran today?"  # matches flite fixture audio; NOT STT output
CANNED_ANSWER_FA = "سلام! صدات رو از ساعت شنیدم. این یه جواب آزمایشی از طرف میوزه و هنوز به هوای واقعی وصل نیستم."


def send_frame(sock, frame, stats, direction):
    sock.sendall(struct.pack("<H", len(frame)) + frame)  # sim transport prefix only
    stats.append((direction, frame[0], len(frame)))


def recv_frame(sock):
    hdr = b""
    while len(hdr) < 2:
        part = sock.recv(2 - len(hdr))
        if not part:
            raise EOFError("peer closed")
        hdr += part
    (n,) = struct.unpack("<H", hdr)
    data = b""
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise EOFError("peer closed mid-frame")
        data += part
    return data


def synth_tts_fixture(text, rate=16000):
    """Deterministic formant-like pseudo-speech. NOT intelligible speech.

    Duration scales with text length; syllable bursts with a falling f0
    contour and two moving formants, purely so the downlink/playback path
    carries a speech-shaped signal with realistic duration/level.
    """
    seconds = max(1.2, min(6.0, len(text) * 0.055))
    n = int(seconds * rate)
    syllables = max(4, len(text) // 6)
    out = []
    phase = 0.0
    for i in range(n):
        t = i / rate
        frac = i / n
        syl = (frac * syllables) % 1.0
        env = math.sin(math.pi * min(1.0, syl * 1.15)) ** 2
        env *= min(1.0, t / 0.03, (seconds - t) / 0.05)
        f0 = 125 - 25 * frac + 8 * math.sin(2 * math.pi * 2.2 * t)
        phase += 2 * math.pi * f0 / rate
        f1 = 500 + 250 * math.sin(2 * math.pi * 1.7 * t + 1.0)
        f2 = 1500 + 600 * math.sin(2 * math.pi * 1.3 * t)
        v = 0.0
        for harm in range(1, 24):
            f = f0 * harm
            if f > rate / 2 - 200:
                break
            gain = (math.exp(-((f - f1) / 350) ** 2)
                    + 0.6 * math.exp(-((f - f2) / 500) ** 2) + 0.08) / harm
            v += gain * math.sin(harm * phase)
        out.append(int(max(-1.0, min(1.0, v * 0.55)) * env * 24000))
    return out, rate


def write_wav(path, samples, rate):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack("<%dh" % len(samples), *samples))


def run_host(sock, fixtures_dir, max_frame=P.DEFAULT_MAX_FRAME):
    """One turn. Returns (stats, info dict)."""
    stats, info = [], {}
    max_payload = max_frame - P.HEADER_SIZE

    ftype, flags, turn, seq, payload = P.decode(recv_frame(sock))
    assert ftype == P.HELLO, hex(ftype)
    stats.append(("w->h", ftype, P.HEADER_SIZE + len(payload)))
    # HELLO_ACK: ver u8, max_frame u16, uplink codec u8, downlink codec u8
    send_frame(sock, P.encode(P.HELLO_ACK, turn, 0,
               struct.pack("<BHBB", 1, max_frame, P.CODEC_IMA_ADPCM, P.CODEC_IMA_ADPCM)),
               stats, "h->w")

    ftype, flags, turn, seq, payload = P.decode(recv_frame(sock))
    assert ftype == P.PTT_START, hex(ftype)
    stats.append(("w->h", ftype, P.HEADER_SIZE + len(payload)))
    codec, rate, ch, fms, _ = P.parse_audio_start(payload)
    assert codec == P.CODEC_IMA_ADPCM and ch == 1
    info["uplink"] = dict(codec="IMA-ADPCM", rate=rate, frame_ms=fms)

    dec, samples, expect_seq, audio_frames = P.AdpcmDecoder(), [], 0, 0
    while True:
        frame = recv_frame(sock)
        ftype, flags, t2, seq, payload = P.decode(frame)
        stats.append(("w->h", ftype, len(frame)))
        assert t2 == turn
        if ftype == P.AUDIO_UP:
            assert seq == expect_seq, f"seq gap {seq} != {expect_seq}"
            expect_seq += 1
            audio_frames += 1
            samples.extend(dec.decode(payload))
        elif ftype == P.PTT_STOP:
            total_frames, total_samples, dur_ms = P.parse_end(payload)
            assert total_frames == audio_frames, (total_frames, audio_frames)
            info["uplink"].update(frames=audio_frames, samples=len(samples),
                                  declared_samples=total_samples, duration_ms=dur_ms)
            break
        elif ftype == P.PTT_CANCEL:
            info["cancelled"] = True
            return stats, info
        else:
            raise ValueError(f"unexpected frame {ftype:#x}")

    fixtures_dir = Path(fixtures_dir)
    write_wav(fixtures_dir / "mic-decoded-at-host.wav", samples, rate)
    info["transcript"] = FIXTURE_TRANSCRIPT
    info["transcript_source"] = "FIXTURE (no local STT installed); tied to flite fixture audio"
    info["answer_fa"] = CANNED_ANSWER_FA
    info["answer_source"] = "canned demo text (no AI call)"

    send_frame(sock, P.encode(P.STATE, turn, 0, bytes([P.STATE_THINKING])), stats, "h->w")
    for ftype, text in ((P.TRANSCRIPT, FIXTURE_TRANSCRIPT), (P.ANSWER_TEXT, CANNED_ANSWER_FA)):
        chunks = P.chunk_utf8(text.encode("utf-8"), max_payload)
        for i, c in enumerate(chunks):
            fl = P.FLAG_LAST if i == len(chunks) - 1 else 0
            send_frame(sock, P.encode(ftype, turn, i, c, fl), stats, "h->w")

    tts_samples, tts_rate = synth_tts_fixture(CANNED_ANSWER_FA)
    write_wav(fixtures_dir / "tts-fixture-not-speech.wav", tts_samples, tts_rate)
    info["tts_source"] = "FIXTURE formant synth, NOT speech (no espeak-ng/piper installed)"
    enc = P.AdpcmEncoder()
    adpcm = enc.encode(tts_samples)
    send_frame(sock, P.encode(P.TTS_START, turn, 0,
               P.audio_start_payload(P.CODEC_IMA_ADPCM, tts_rate, 1, 15, len(tts_samples))),
               stats, "h->w")
    chunks = P.chunk_bytes(adpcm, max_payload)
    for i, c in enumerate(chunks):
        fl = P.FLAG_LAST if i == len(chunks) - 1 else 0
        send_frame(sock, P.encode(P.AUDIO_DOWN, turn, i, c, fl), stats, "h->w")
    dur_ms = round(len(tts_samples) * 1000 / tts_rate)
    send_frame(sock, P.encode(P.TTS_END, turn, 0,
               P.end_payload(len(chunks), len(tts_samples), dur_ms)), stats, "h->w")
    info["downlink"] = dict(codec="IMA-ADPCM", rate=tts_rate, frames=len(chunks),
                            samples=len(tts_samples), duration_ms=dur_ms,
                            adpcm_bytes=len(adpcm))

    ftype, flags, t2, seq, payload = P.decode(recv_frame(sock))
    stats.append(("w->h", ftype, P.HEADER_SIZE + len(payload)))
    info["play_done_received"] = (ftype == P.PLAY_DONE)
    return stats, info
