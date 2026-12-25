#!/usr/bin/env python3
"""Run the simulated voice loop end to end over a socketpair.

Fixture input: ffmpeg flite (English, voice=slt) if available, else the
formant synth. Transcript/answer/TTS are fixtures (see host_stub.py).
Writes WAVs to ../../voice/fixtures/, log to ../../voice/SIM-LOG.md,
answer text to answer-fa.txt (for the Milestone A renderer).
Runs twice: max_frame=128 (WP2 host-message cap) and 512 (larger MTU).
"""
import json, math, shutil, socket, subprocess, sys, threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
FIXTURES = PROJECT / "voice" / "fixtures"
sys.path.insert(0, str(HERE))

import protocol as P
import host_stub, watch_sim


def make_mic_fixture():
    FIXTURES.mkdir(parents=True, exist_ok=True)
    out = FIXTURES / "mic-fixture-flite-en.wav"
    if shutil.which("ffmpeg"):
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
             "-i", "flite=text='What is the weather in Tehran today':voice=slt",
             "-ar", "16000", "-ac", "1", "-y", str(out)],
            capture_output=True, text=True)
        if r.returncode == 0 and out.exists():
            return out, "ffmpeg flite voice=slt, English sentence (fixture speech, not Persian, not user voice)"
    samples, rate = host_stub.synth_tts_fixture("fixture", 16000)
    host_stub.write_wav(out, samples, rate)
    return out, "formant synth fallback (ffmpeg/flite unavailable), NOT speech"


def snr_db(ref, test):
    n = min(len(ref), len(test))
    sig = sum(s * s for s in ref[:n])
    noise = sum((ref[i] - test[i]) ** 2 for i in range(n))
    return round(10 * math.log10(sig / noise), 1) if noise else float("inf")


def one_run(mic_wav, max_frame):
    a, b = socket.socketpair()
    result = {}

    def host():
        try:
            result["host"] = host_stub.run_host(b, FIXTURES, max_frame)
        except BaseException as e:  # surfaced in main thread
            result["host_error"] = e

    t = threading.Thread(target=host, daemon=True)
    t.start()
    watch_stats, watch_info = watch_sim.run_watch(a, mic_wav, FIXTURES, max_frame)
    t.join(timeout=10)
    a.close(); b.close()
    if "host_error" in result:
        raise result["host_error"]
    host_stats, host_info = result["host"]
    # both sides log every frame; use watch side's log as canonical, cross-check counts
    assert len(watch_stats) == len(host_stats), (len(watch_stats), len(host_stats))
    by_dir = {}
    for direction, ftype, size in watch_stats:
        d = by_dir.setdefault(direction, {"frames": 0, "bytes": 0, "by_type": {}})
        d["frames"] += 1; d["bytes"] += size
        d["by_type"][hex(ftype)] = d["by_type"].get(hex(ftype), 0) + 1
    return by_dir, watch_info, host_info


def main():
    # codec self-test: sine round-trip
    sine = [int(20000 * math.sin(2 * math.pi * 440 * i / 8000)) for i in range(8000)]
    dec = P.AdpcmDecoder().decode(P.AdpcmEncoder().encode(sine))
    selftest_snr = snr_db(sine[100:], dec[100:])

    mic_wav, mic_source = make_mic_fixture()
    runs = {}
    for max_frame in (128, 512):
        by_dir, winfo, hinfo = one_run(mic_wav, max_frame)
        runs[max_frame] = dict(traffic=by_dir, watch=winfo, host=hinfo)
        print(f"max_frame={max_frame}: " +
              ", ".join(f"{d} {v['frames']} frames/{v['bytes']} B" for d, v in by_dir.items()))

    # uplink quality: pre-encode 8k vs decoded-at-host 8k
    ref, _ = watch_sim.read_wav(FIXTURES / "mic-8k-pre-encode.wav")
    got, _ = watch_sim.read_wav(FIXTURES / "mic-decoded-at-host.wav")
    uplink_snr = snr_db(ref[50:], got[50:])
    tref, _ = watch_sim.read_wav(FIXTURES / "tts-fixture-not-speech.wav")
    tgot, _ = watch_sim.read_wav(FIXTURES / "speaker-out.wav")
    downlink_snr = snr_db(tref[50:], tgot[50:])

    answer = runs[128]["watch"]["answer_received"]
    (HERE / "answer-fa.txt").write_text(answer + "\n", encoding="utf-8")
    (FIXTURES / "transcript-fixture.txt").write_text(
        runs[128]["watch"]["transcript_received"] + "\n", encoding="utf-8")

    w, h = runs[128]["watch"], runs[128]["host"]
    lines = [
        "# Simulated voice loop — log", "",
        "Socketpair simulation only. No mic, speaker, BLE, STT, TTS or AI was used.",
        f"- Mic fixture: `{mic_wav.name}` — {mic_source}",
        f"- Transcript: FIXTURE, tied to fixture audio ({h['transcript_source']})",
        f"- Answer: {h['answer_source']}; text in `phone-stub/voice/answer-fa.txt`",
        f"- TTS: {h['tts_source']}",
        f"- ADPCM self-test (440 Hz sine, 8 kHz): SNR {selftest_snr} dB",
        f"- Uplink ADPCM quality (8 kHz speech fixture): SNR {uplink_snr} dB",
        f"- Downlink ADPCM quality (16 kHz fixture): SNR {downlink_snr} dB", "",
        "## Traffic (frame bytes only; sim socket adds 2 B/frame transport prefix)", "",
        "| max_frame | direction | frames | bytes |", "|---:|---|---:|---:|",
    ]
    for mf, run in runs.items():
        for direction, v in run["traffic"].items():
            lines.append(f"| {mf} | {direction} | {v['frames']} | {v['bytes']} |")
    lines += ["",
              f"Uplink: {w['mic']['duration_ms']} ms fixture speech, "
              f"{w['uplink_adpcm_bytes']} B ADPCM in {w['uplink_frames']} frames @128 B cap "
              f"({w['uplink_adpcm_bytes'] * 8 / (w['mic']['duration_ms'] / 1000) / 1000:.1f} kbit/s payload).",
              f"Downlink: {h['downlink']['duration_ms']} ms fixture TTS, "
              f"{h['downlink']['adpcm_bytes']} B ADPCM in {h['downlink']['frames']} frames @128 B cap.",
              "", "## WAV fixtures (`voice/fixtures/`)", ""]
    for name in ("mic-fixture-flite-en.wav", "mic-8k-pre-encode.wav",
                 "mic-decoded-at-host.wav", "tts-fixture-not-speech.wav", "speaker-out.wav"):
        p = FIXTURES / name
        samples, rate = watch_sim.read_wav(p)
        lines.append(f"- `{name}`: {rate} Hz mono s16, {len(samples)} samples, "
                     f"{len(samples) / rate:.2f} s, {p.stat().st_size} B")
    lines += ["", "Raw run data: `voice/fixtures/sim-run.json`."]
    (PROJECT / "voice" / "SIM-LOG.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (FIXTURES / "sim-run.json").write_text(
        json.dumps({"mic_source": mic_source, "selftest_snr_db": selftest_snr,
                    "uplink_snr_db": uplink_snr, "downlink_snr_db": downlink_snr,
                    "runs": {str(k): v for k, v in runs.items()}},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
