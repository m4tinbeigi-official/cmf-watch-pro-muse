# Simulated voice loop — log

Socketpair simulation only. No mic, speaker, BLE, STT, TTS or AI was used.
- Mic fixture: `mic-fixture-flite-en.wav` — ffmpeg flite voice=slt, English sentence (fixture speech, not Persian, not user voice)
- Transcript: FIXTURE, tied to fixture audio (FIXTURE (no local STT installed); tied to flite fixture audio)
- Answer: canned demo text (no AI call); text in `phone-stub/voice/answer-fa.txt`
- TTS: FIXTURE formant synth, NOT speech (no espeak-ng/piper installed)
- ADPCM self-test (440 Hz sine, 8 kHz): SNR 30.0 dB
- Uplink ADPCM quality (8 kHz speech fixture): SNR 26.0 dB
- Downlink ADPCM quality (16 kHz fixture): SNR 32.0 dB

## Traffic (frame bytes only; sim socket adds 2 B/frame transport prefix)

| max_frame | direction | frames | bytes |
|---:|---|---:|---:|
| 128 | w->h | 83 | 10133 |
| 128 | h->w | 348 | 43926 |
| 512 | w->h | 23 | 9653 |
| 512 | h->w | 88 | 41846 |

Uplink: 2360 ms fixture speech, 9440 B ADPCM in 79 frames @128 B cap (32.0 kbit/s payload).
Downlink: 5115 ms fixture TTS, 40920 B ADPCM in 341 frames @128 B cap.

## WAV fixtures (`voice/fixtures/`)

- `mic-fixture-flite-en.wav`: 16000 Hz mono s16, 37760 samples, 2.36 s, 75598 B
- `mic-8k-pre-encode.wav`: 8000 Hz mono s16, 18880 samples, 2.36 s, 37804 B
- `mic-decoded-at-host.wav`: 8000 Hz mono s16, 18880 samples, 2.36 s, 37804 B
- `tts-fixture-not-speech.wav`: 16000 Hz mono s16, 81840 samples, 5.12 s, 163724 B
- `speaker-out.wav`: 16000 Hz mono s16, 81840 samples, 5.12 s, 163724 B

Raw run data: `voice/fixtures/sim-run.json`.
