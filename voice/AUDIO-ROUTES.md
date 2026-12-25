# Voice routes for Muse on WP1 — investigation (Milestone B)

Date 2026-12-25. Emulator/workspace evidence only; no physical watch, BLE,
OTA or flash contact. **Nothing here proves physical mic/speaker/BLE voice
works.** Recommendation up front, evidence after.

## Recommendation

**Route 1: custom loader capture/playback + IMA-ADPCM over the future BLE
GATT host channel** (the same channel Milestone A needs for text), push-to-talk
half-duplex, store-and-forward tolerant. Uplink 8 kHz ADPCM (4 KB/s), downlink
16 kHz ADPCM (8 KB/s) with 8 kHz fallback, codec/rate negotiated per session
(`PROTOCOL.md`). This is exactly the architecture the WP2 SDK already chose
for its assistant design (below), so the codec, mic conditioning and privacy
rules have a proven sibling implementation to copy.

**Route 2 (HFP/SCO) is not recommended as the primary path**: stock firmware
clearly implements HFP voice-recognition (the phone-assistant path), but that
audio goes to the *phone's* assistant/call stack, not to a companion app, and
Android gives a normal app no reliable way to force the watch to open SCO to
it or to claim that audio. Details and caveats in §4.

First implementation step either way: a **throughput probe** (app streams
ADPCM frames, host counts arrival rate) once send/recv exists — the cinder
design lists the same probe as its stage 4 first step. All latency numbers
below hinge on that unmeasured number.

## 1. What the stock WP1 firmware contains (strings in `emulator-work/fixtures/app.bin`)

Stock 11.0.0.57 app (1,685,632 B; same strings in `reverse/app-stock-from-nor.bin`).
Offsets are file offsets; guest XIP = 0x10000000 + offset. Strings prove code
is compiled in, not that a path is reachable from our loader.

Audio in/out (Actions/Zephyr-style stack):
- `PMUDAC_0` @0x16ef09, `pmuadc0`, `ACTS-AUDIO OUT initialized`,
  `ACTS-AUDIO IN initialized`, `audio_in`, `audio_out`
- DAC: `Failed to get DAC DMA info`, `DAC FIFO0/1`, `PCM_BUF_CTL/STAT/
  THRES_HE/THRES_HF/CNT`, `AUDIOPLL0/1_CTL`, `mapping sample rate:%d to osr`,
  `audio external PA power on/off` (external speaker amp), `keytone.pcm`
- ADC: `Failed to get ADC DMA info`, `ADC FIFO0 now is working`,
  `ADC channel gain {%d,%d,%d,%d}`, `Enable AIN DMA separated mode`
- Framework: `audio_track_create`, `audio_record_create`, `/NOR:/record.pcm`
  @0x17f58e, `pcm_player_play`, `pcm_recorder_start`, `media_resample_open`,
  `mix_stream %p, sample_rate %d->%d`, `drop mic`, `aec force disabled`,
  TTS item/stream machinery (`_tts_create_item`, `tts stream %p`) — stock
  plays TTS clips; format/source unknown.
- No `opus`, `adpcm`, `lc3`, `msbc`, `cvsd` strings (searched): no evidence of
  a stock speech codec we could borrow; ACT clips are the stock compressed
  format and the emulator only replays hash-verified known clips.

Bluetooth / HFP (watch = Hands-Free unit, phone = Audio Gateway):
- `voice_assistant` view: view-table idx 100, id 142, handler 0x1007e641
  (`reverse/viewtable.md`), strings `enter voice_assistant_view`,
  `voice_assistant view key event: KEY_POWER/KEY_MENU`
- HFP AT set incl. `AT+BVRA=1` / `AT+BVRA=0` (voice recognition activation),
  `AT+BAC=1,2` (codec list: 1 = CVSD, 2 = mSBC — wideband speech offered),
  `AT+BCS=%u`, `AT+BCC`, `AT+NREC=0`, `AT+VGM/VGS`, `AT+CLCC`, `AT+CHUP`…
- State strings: `hfp sco cnnected`, `hfp sco discnnected`, `hfp sco rejected`,
  `allow sco %d->%d`, `bt_manager_allow_sco_connect true/false`,
  `codec_id %d sample_rate %d`, `hfp siri change state %d`, `in siri`,
  `BHF voice rec start/stop`, `Voice recognition is %s in the AG`
- Also A2DP/AVRCP/SPP/PBAP/HID/MAP, ANCS/AMS clients, BLE GATT
  (`ble_stream_open`, `wewear_ble_send_data len= %d`, `ble_conn_speed %d`,
  ATT MTU strings). MTU value on WP1: **not found**; MTU 23 is documented
  for WP2 (`cmf-watch-sdk/README.md:86`, WP2 device page) and assumed as
  worst case here.

## 2. Emulator audio modeling (what can be proven without hardware)

`cmf-watch-utils/emulator/wp1/` (read-only clone) models both directions at
the register/DMA level for WP1:

- **Mic**: synthetic only, no host mic. `sensor mic-amplitude N` (0..32767)
  generates a deterministic 1 kHz triangle; default silence. Stock factory
  diagnostic records **32 kHz, 16-bit mono PCM** to `/NOR:/record.pcm` through
  emulated ADC DMA (`emulator/wp1/README.md`, `wp1-startup-probe.c`
  mic DMA: ctl `0x0010008b`, ADC regs 0x5c100=0x11000, 0x5c114=0x2093,
  clock 0x109c=0x01e0a001; period = bytes/64000 s ⇒ 32 kHz s16 mono).
- **Speaker/DAC**: mono s16 playback at **16/32 kHz** (48 kHz boot config);
  DAC regs at SoC offset 0x5c000 (DIGCTL/FIFOCTL/PCM_CTL/STAT/HE/HF/COUNT),
  2048-sample FIFO, DMA ctl `0x00108b00`, rate decoded from DIGCTL+clock
  (0xb8/0x01000003→16 k, 0x74/0x01000001→32 k, 0x88/0x01000003→48 k).
  Host output opt-in: `QEMU_WP1_AUDIODEV=wp1` + `-audiodev wav,id=wp1,...`.
  Verified upstream: stock PCM playback matched 92,928 non-silent samples;
  ACT Aging clips matched 59,680 samples at 16 kHz. `run-wp1.py` passes
  neither audiodev nor the env var, so our runs were silent by construction.
- **`speaker.pcm` mystery solved**: the web bridge
  (`wp1-web-bridge.h:144-147`) writes it beside the frame file whenever DAC
  samples were played: 12 B header (u32 rate, u32 end-sample, u32 epoch) +
  s16 PCM. Every copy in this workspace is 76 B = header
  (48000 Hz, 32 samples, epoch 2) + 64 B of zeros — a silent 48 kHz boot
  blip, identical in stock and Muse runs. It is not evidence our app made
  sound.
- Bluetooth call audio is explicitly outside the emulator model
  (`emulator/README.md`: "Bluetooth call audio and arbitrary DSP programs
  are outside this model"; DSP instruction execution unimplemented).

So in-emulator we can eventually prove: loader mic capture of the synthetic
1 kHz signal via stock audio paths, ADPCM encode, host-channel framing, TTS
ADPCM decode into DAC DMA, and sample-exact `speaker.pcm`/WAV capture.
Hardware-only: real mic gain/noise, speaker loudness/fidelity, PA behavior,
SCO routing, BLE throughput/latency, power.

## 3. WP2 precedent (sibling SDK, not WP1 — copy design, not addresses)

`cmf-watch-sdk` (WP2/WP3) already ships what WP1 lacks:
- Host messages: 1..128 B both directions, inbox/outbox depth 4, EVENT
  frames piggyback on host frames, host polls with PING
  (`docs/abi-1.1.md`). Emulator (Netsim, MTU 23): host→app 14–16 ms per
  acked 128 B (≈8.5 KB/s), app→host 72 ms per EVENT in a burst
  (≈1.8 KB/s), echo median 270 ms. These are poll-model artifacts, **not**
  hardware measurements — but they warn that a poll-bound channel can be
  far slower than raw BLE.
- Speaker API: s16 mono PCM 8/16/24/32/48 kHz, 6 KiB loader queue,
  `audio_write` partial-accept; volume all-or-nothing on real WP2 hardware,
  scale samples instead (`docs/abi-1.4.md` "Audio", `docs/speaker-tuning.md`).
- Mic API: 16 kHz s16 from stock recorder (real WP2: 2 channels ≈63 KB/s,
  quiet, peaks ~3,500–4,500; emulator mono 32 KB/s); SDK `mic::Voice`
  downsamples to **8 kHz mono + AGC (target peak 22,000, max ×12)**.
- Codec: IMA-ADPCM in SDK (`sdk/cmf-wp2-app/src/adpcm.rs`, "16 kHz mono in
  8 KB/s, half of what the phone link carries"; mic path 8 kHz = 4 KB/s).
- Assistant design (`docs/specs/2026-12-12-cinder-design.md`): hold-to-talk
  → audio over BLE → host STT → answer text; spoken answers later via
  `audio_write` + ADPCM; privacy: no audio leaves without the button held,
  no default storage/logging. Our protocol adopts all of this.

## 4. Route comparison

### Route 1 — loader capture/playback + ADPCM over GATT host channel
Needs (all future work, none exists on WP1 today): send/recv host channel in
loader/shim; loader mic + speaker services over stock `audio_record`/
`audio_track` equivalents (WP1 addresses unknown — RE task; emulator DMA
register model above is the fallback); ADPCM in app or loader (~200 B code).
Pros: full control (PTT semantics, Persian STT/TTS on phone, transcript +
answer text for the screen, works with any phone OS, no call-stack
interference, privacy = only while PTT held). Cons: throughput unproven;
half-duplex; latency dominated by transfer + phone STT/AI/TTS.

### Route 2 — HFP/SCO headset route to Android companion
Stock side is real: voice-assistant view + `AT+BVRA` + SCO + CVSD/mSBC.
But that path activates the **phone's** voice assistant / call audio.
What an Android companion can/can't do (public Android knowledge,
**unverified on the user's phone/OEM build**):
- Can: with `RECORD_AUDIO`, `BLUETOOTH_CONNECT`, `MODIFY_AUDIO_SETTINGS`
  (and a foreground service for background use), route *its own* audio
  through an already-connected SCO headset: legacy
  `AudioManager.startBluetoothSco()` (deprecated API 31) or
  `setCommunicationDevice(TYPE_BLUETOOTH_SCO)` (API 31+), then
  `AudioRecord` (VOICE_COMMUNICATION) captures watch mic, `AudioTrack`
  plays TTS to watch speaker. CVSD 8 kHz or mSBC 16 kHz, ~64 kbit/s,
  low latency, phone does codec.
- Can't (reliably): force the watch to open SCO on demand — SCO opens for
  calls or when the HF sends `AT+BVRA=1` (stock voice-assistant view), and
  then Android normally hands it to the default assistant/telecom, not to
  an arbitrary app; there is no public API for an app to act as HFP Audio
  Gateway or to claim another app's voice-recognition session. Becoming
  the default assistant (`VoiceInteractionService`) is the sanctioned way
  in, with OEM/role restrictions. Hijacking SCO also breaks real calls,
  the stock assistant, and A2DP routing, and behavior varies by OEM.
- Our loader app also cannot currently trigger the stock voice_assistant
  view or BVRA (no API; view-jump from loader unproven), and even if it
  could, the audio would not arrive in our protocol.
Verdict: keep as fallback research only if GATT throughput proves unusable
(<~2 KB/s sustained) **and** the user accepts default-assistant constraints.

## 5. Bandwidth math

Payload rates, mono:

| Format | Rate | Bytes/s | kbit/s |
|---|---:|---:|---:|
| PCM s16 | 8 kHz | 16,000 | 128 |
| PCM s16 | 16 kHz | 32,000 | 256 |
| PCM s16 (stock mic diag) | 32 kHz | 64,000 | 512 |
| IMA-ADPCM 4-bit | 8 kHz | 4,000 | 32 |
| IMA-ADPCM 4-bit | 16 kHz | 8,000 | 64 |
| Opus-class speech | 16 kHz | 1,500–3,000 | 12–24 |
| CVSD (SCO narrowband) | 8 kHz | 8,000 | 64 |
| mSBC (SCO wideband) | 16 kHz | ~7,600 | ~61 |

Protocol overhead at 128 B cap: 8 B header + 120 B payload ⇒ ×1.067 wire
bytes (before BLE/ATT/crypto framing; at MTU 23 a 128 B message fragments
into ~7 ATT payloads of 20 B, and write-with-response long writes serialize).

Realistic GATT throughput scenarios (WP1 hardware unmeasured):
pessimistic ~2 KB/s (WP2 emulator app→host poll model), mid ~8 KB/s
(WP2 emulator host→app; also ≈120 B per 15 ms), optimistic 30–80 KB/s
(negotiated MTU 247+, short connection interval, several packets/interval —
generic BLE capability, no evidence WP1 firmware allows it; watch power
policy usually prefers long intervals, e.g. 30–50 ms, which at MTU 23 and
~4–6 packets/interval is only ~1.6–4 KB/s).

Transfer time for a 5 s utterance (wire bytes incl. header overhead),
streamed concurrently with recording where possible:

| Stream | Wire KB | @2 KB/s | @8 KB/s | @30 KB/s |
|---|---:|---:|---:|---:|
| Uplink ADPCM 8 kHz, 5 s | 21.3 | 10.7 s (backlog +5.7 s after release) | 2.7 s (real-time) | 0.7 s |
| Uplink ADPCM 16 kHz, 5 s | 42.7 | 21 s | 5.3 s (≈real-time) | 1.4 s |
| Uplink Opus 16 kbit/s, 5 s | 10.7 | 5.3 s (≈real-time) | 1.3 s | 0.4 s |
| Downlink TTS ADPCM 16 kHz, 5 s | 42.7 | 21 s store-forward | 5.3 s (buffer ~1 s, then play) | 1.4 s |
| Downlink TTS ADPCM 8 kHz, 5 s | 21.3 | 10.7 s | 2.7 s | 0.7 s |

Conclusions: PCM never fits; ADPCM 8 kHz uplink fits at mid throughput and
degrades gracefully (extra seconds) at pessimistic; ADPCM 16 kHz downlink
needs mid throughput or the 8 kHz fallback; Opus would fix the pessimistic
case but an Opus encoder does not fit the 16 KiB app budget sensibly
(decoder-only on watch + phone-side encode is conceivable later; codec id
reserved in protocol). PTT latency budget: 30 ms frame + 1–2 connection
intervals + transfer backlog + phone STT/AI/TTS (seconds, dominant) +
downlink pre-buffer. Half-duplex is acceptable and matches stock assistant
behavior.

## 6. Unverified list

WP1 BLE MTU/connection interval/throughput; WP1 stock `audio_record`/
`audio_track` entry points and whether loader code may call them safely;
real mic channel count/gain/noise (WP2 was stereo+quiet); speaker volume
curve/PA on WP1; whether stock voice_assistant/BVRA can be triggered from
loader code; Android SCO behavior on the user's phone; Persian STT/TTS
quality on the phone (companion-side choice, not investigated here);
power cost of streaming. Simulation artifacts: `SIM-LOG.md`, `fixtures/`.
