#!/usr/bin/env python3
"""Simulated watch endpoint: PTT capture from a fixture WAV, playback to WAV.

Mic model: fixture WAV is 16 kHz mono PCM; like WP2's mic::Voice it is
downsampled to 8 kHz mono, gain-normalized, IMA-ADPCM encoded, and sent in
<=max_frame host messages. Speaker model: downlink ADPCM decoded to a WAV.
No real mic/speaker/BLE is involved.
"""
import struct, wave
from pathlib import Path

import protocol as P
from host_stub import send_frame, recv_frame, write_wav

UPLINK_RATE = 8000


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        assert w.getnchannels() == 1 and w.getsampwidth() == 2
        rate, n = w.getframerate(), w.getnframes()
        samples = list(struct.unpack("<%dh" % n, w.readframes(n)))
    return samples, rate


def downsample_16k_to_8k(samples):
    # 3-tap FIR [1,2,1]/4 anti-alias, then decimate by 2 (sim-grade).
    out = []
    for i in range(0, len(samples) - 1, 2):
        a = samples[i - 1] if i else samples[i]
        out.append((a + 2 * samples[i] + samples[i + 1]) // 4)
    return out


def normalize(samples, target_peak=22000):
    peak = max(1, max(abs(s) for s in samples))
    gain = min(12.0, target_peak / peak)  # cap mirrors WP2 mic::Voice x12
    return [max(-32768, min(32767, int(s * gain))) for s in samples], gain


def run_watch(sock, mic_wav, fixtures_dir, max_frame=P.DEFAULT_MAX_FRAME, turn=1):
    stats, info = [], {}
    max_payload = max_frame - P.HEADER_SIZE
    fixtures_dir = Path(fixtures_dir)

    # HELLO: ver u8, max_frame u16, codec bitmap u8, rate bitmap u8
    send_frame(sock, P.encode(P.HELLO, turn, 0,
               struct.pack("<BHBB", 1, max_frame, 0b011, 0b00011)), stats, "w->h")
    ftype, flags, t2, seq, payload = P.decode(recv_frame(sock))
    stats.append(("h->w", ftype, P.HEADER_SIZE + len(payload)))
    assert ftype == P.HELLO_ACK
    _ver, negotiated, up_codec, down_codec = struct.unpack("<BHBB", payload[:5])
    assert negotiated == max_frame and up_codec == P.CODEC_IMA_ADPCM
    info["negotiated_max_frame"] = negotiated

    samples16, rate16 = read_wav(mic_wav)
    assert rate16 == 16000, rate16
    samples8, gain = normalize(downsample_16k_to_8k(samples16))
    write_wav(fixtures_dir / "mic-8k-pre-encode.wav", samples8, UPLINK_RATE)
    info["mic"] = dict(fixture_rate=rate16, fixture_samples=len(samples16),
                       uplink_rate=UPLINK_RATE, uplink_samples=len(samples8),
                       gain=round(gain, 2),
                       duration_ms=round(len(samples8) * 1000 / UPLINK_RATE))

    # idle -> recording (tap mic)
    send_frame(sock, P.encode(P.PTT_START, turn, 0,
               P.audio_start_payload(P.CODEC_IMA_ADPCM, UPLINK_RATE, 1, 30)),
               stats, "w->h")
    adpcm = P.AdpcmEncoder().encode(samples8)
    chunks = P.chunk_bytes(adpcm, max_payload)
    for i, c in enumerate(chunks):
        fl = P.FLAG_LAST if i == len(chunks) - 1 else 0
        send_frame(sock, P.encode(P.AUDIO_UP, turn, i, c, fl), stats, "w->h")
    send_frame(sock, P.encode(P.PTT_STOP, turn, 0,
               P.end_payload(len(chunks), len(samples8), info["mic"]["duration_ms"])),
               stats, "w->h")
    info["uplink_frames"] = len(chunks)
    info["uplink_adpcm_bytes"] = len(adpcm)

    # waiting -> playing -> idle
    transcript, answer = b"", b""
    dec, played, expect_seq, down_frames = P.AdpcmDecoder(), [], 0, 0
    tts_rate = None
    while True:
        frame = recv_frame(sock)
        ftype, flags, t2, seq, payload = P.decode(frame)
        stats.append(("h->w", ftype, len(frame)))
        assert t2 == turn
        if ftype == P.STATE:
            info["host_state"] = payload[0]
        elif ftype == P.TRANSCRIPT:
            transcript += payload
        elif ftype == P.ANSWER_TEXT:
            answer += payload
        elif ftype == P.TTS_START:
            codec, tts_rate, ch, fms, total = P.parse_audio_start(payload)
            assert codec == P.CODEC_IMA_ADPCM and ch == 1
            info["tts"] = dict(rate=tts_rate, declared_samples=total)
        elif ftype == P.AUDIO_DOWN:
            assert seq == expect_seq, f"seq gap {seq} != {expect_seq}"
            expect_seq += 1
            down_frames += 1
            played.extend(dec.decode(payload))
        elif ftype == P.TTS_END:
            total_frames, total_samples, dur_ms = P.parse_end(payload)
            assert total_frames == down_frames
            # ADPCM pads to even sample count; trim to declared length.
            played = played[:total_samples]
            info["tts"].update(frames=down_frames, samples=len(played),
                               duration_ms=dur_ms)
            break
        elif ftype == P.ERROR:
            raise RuntimeError(f"host ERROR code={payload[0]} {payload[1:]!r}")
        else:
            raise ValueError(f"unexpected frame {ftype:#x}")

    write_wav(fixtures_dir / "speaker-out.wav", played, tts_rate)
    info["transcript_received"] = transcript.decode("utf-8")
    info["answer_received"] = answer.decode("utf-8")
    send_frame(sock, P.encode(P.PLAY_DONE, turn, 0,
               P.end_payload(down_frames, len(played), info["tts"]["duration_ms"])),
               stats, "w->h")
    return stats, info
