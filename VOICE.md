# Vazirmatn + voice + Charm-style UI — WP1 stage record

Date: 2026-12-25. Emulator + host simulation only. No physical watch
contact, no BLE, no flash. Experience parity with Muse Charm is the goal;
hardware parity is not possible on this watch (table below).

## Architecture

```
Watch (WP1, our patched app + W1LD loader + Charm app)
  avatar frames + Persian captions pre-installed in NOR (W1DAT.BIN)
  mic capture / speaker playback: NOT yet implemented (Api proposal only)
        |  BLE GATT host channel (future; protocol designed + simulated)
Phone companion (future Android app; today: phone-stub/ on host)
  renders Vazirmatn Persian captions/history to bitmaps
  STT -> Muse backend bridge -> TTS  (phone internet + phone VPN)
        |
Muse
```

The watch never gets internet or a VPN client; the phone is the bridge.
Avatar animation is local (pre-installed frames) because BLE cannot stream
frames at animation rate (math below). Only per-answer caption records
(~4 KB) and ADPCM voice need the BLE channel.

## Milestone A — Vazirmatn Persian + Charm UI (emulator-verified)

- Font: official Vazirmatn (google/fonts), Regular/Bold static TTF,
  OFL 1.1; source/license in `phone-stub/fonts/README.md`. (The local
  arabic-subset woff2 lacked `:`/`…`, so the full official font is used.)
- Shaping: Pillow + libraqm (HarfBuzz/FriBidi) on the phone/host side —
  real joining, RTL order, ZWNJ, Persian digits. The watch only blits
  bitmaps; no TTF/shaping engine on-watch (does not fit 16 KiB app).
- Renderer: `phone-stub/render_fa.py` (text) + `phone-stub/avatar.py`
  (original elderly spiky-haired scientist avatar, PIL-drawn; not Rick
  Sanchez artwork, not Meta Jolly). Wire/container format:
  `phone-stub/FORMAT.md`. Text = A4 alpha-mask records; avatar =
  16-color palette + RLE frames 340×380.
- Loader Api extended append-only after the 72 B table: `+72 blit_a4`,
  `+76 data_blit`, `+80 data_info` (table abi_minor=1, package
  abi_minor stays 0 for the upstream validator). Records stream from
  `W1DAT.BIN` in the NOR app volume via FAT/XIP with CRC check (the
  157 KB container does not fit the small heap). Old prototype app
  still runs on the new loader (backward compatible).
- Charm app `reverse/app-charm/src/main.rs`, image 1,780 B,
  package `reverse/build/muse-charm.wp2app` 1,852 B.
  Build: `python3 reverse/build.py charm`.
- UI/state machine: home = full-screen avatar; tap avatar ->
  listening -> thinking (1.6 s scripted) -> speaking (3.6 s scripted,
  mouth frames) -> idle; corner tap = mute toggle (tap avatar while
  muted -> error frame); swipe down = history (Persian Vazirmatn list),
  swipe up = notes/tasks; tap = back. 10 avatar frames:
  idle/blink/listening/thinking/speaking×mouth/muted/error.
  Side button still exits the app (Charm main-button start/end maps to
  the tap target in emulator; side-button intercept = future patch).
- Screenshots `reverse/shots/muse-charm/`: 02 idle («بزن و صحبت کن»),
  03 listening («گوش میدم…»), 04 thinking, 05 speaking
  («ساعت ۱۹:۳۰ شروع میشه»), 07 muted, 08 error, 09 history,
  10 notes, 12 back to stock face. Coordinator viewed idle/listening/
  speaking/history: letters joined, ؟/… on the left, ۱۹:۳۰ / ۱۸:۴۵
  digit order correct, nothing mirrored or disconnected.
- Sizes/bandwidth: avatar frame 8.4–11.3 KB (avg 9,492 B) vs 258 KB
  raw RGB565; 10 frames = 94,920 B; whole `W1DAT.BIN` = 157,384 B,
  pre-installed in NOR (preferred). Streaming one frame over BLE:
  ~0.95/0.32/0.12 s at 10/30/80 KB/s effective — animation over BLE is
  not viable; per-answer caption ~4 KB = 0.4/0.13/0.05 s, fine.
  Bubble-chat variant kept as artifact (`shots/muse-fa/`,
  `W1DAT-bubbles.BIN` 30,820 B), not the home UI.

## Milestone B — voice pipeline (designed + simulated, not on-watch)

Full evidence: `voice/AUDIO-ROUTES.md`, protocol `voice/PROTOCOL.md`,
Api proposal `voice/API-PROPOSAL.md`, sim log `voice/SIM-LOG.md`.

- Stock audio evidence (app.bin strings): PMUDAC_0, ADC/DAC DMA,
  `audio_track_create`, `audio_record_create`, `/NOR:/record.pcm`,
  external PA; HFP voice-assistant view 142 (`AT+BVRA=1`,
  `AT+BAC=1,2` CVSD+mSBC, SCO/Siri strings). No Opus/ADPCM/LC3 in
  stock — no speech codec to borrow.
- Route chosen: **BLE GATT + IMA-ADPCM**, not HFP/SCO. SCO feeds the
  phone assistant/call stack; Android gives a companion app no
  reliable way to force the watch to open SCO to it or claim the BVRA
  session (default-assistant role is the sanctioned entry; unverified
  on the user's phone). SCO = fallback only.
- Bandwidth: PCM never fits (16–64 KB/s). IMA-ADPCM uplink 8 kHz mono
  = 4 KB/s (real-time at ~8 KB/s BLE throughput; 5 s speech =
  +5.7 s backlog at pessimistic 2 KB/s), downlink 16 kHz = 8 KB/s.
  Opus 12–24 kbit/s reserved as codec id; encoder not viable in the
  16 KiB app. First step when send/recv exists: BLE throughput probe
  (WP1 MTU/interval/throughput unmeasured; docs note MTU 23 default).
- Protocol: 8 B header (type/flags/turn/seq/payload_len), HELLO
  negotiation, PTT_START/AUDIO_UP/PTT_STOP, STATE/TRANSCRIPT/
  ANSWER_TEXT/TTS_START/AUDIO_DOWN/TTS_END/PLAY_DONE/ERROR/PING;
  120 B payload at 128 B cap (30 ms up / 15 ms down), larger-MTU
  rules, seq gap = abort turn.
- Loader Api proposal (append-only, after blit entries; final offsets
  to merge with +72..+80 blit block): mic_open/read/close,
  audio_open/write/queued/volume/close, voice_state; PTT state
  machine idle->recording->waiting->playing->idle matching Charm UI.
- Simulation (`phone-stub/voice/`, socketpair, exit 0, re-run
  verified): fixture mic WAV (flite English, 16 kHz, 2.36 s) ->
  8 kHz ADPCM 9,440 B / 79 frames -> host decode (SNR 26.0 dB) ->
  fixture transcript (no whisper/espeak/piper on this VM; labeled)
  -> canned Persian answer (`phone-stub/voice/answer-fa.txt`, feeds
  the Vazirmatn renderer) -> fixture TTS WAV (formant synth, NOT
  speech; 16 kHz, 5.12 s) -> ADPCM 40,920 B / 341 frames ->
  speaker-out WAV (SNR 32.0 dB). Traffic at 128 B cap: watch->host
  83 frames/10,133 B, host->watch 348/43,926 B; at 512 B: 23/9,653 B
  and 88/41,846 B. Fixtures in `voice/fixtures/`.
- Emulator audio reality: mic = synthetic 1 kHz triangle via ADC DMA
  (stock diag records 32 kHz s16 mono; no host mic); DAC 16/32 kHz
  mono opt-in (`QEMU_WP1_AUDIODEV=wp1` + audiodev wav, not set by
  `run-wp1.py`); BT call audio unmodeled. `speaker.pcm` in old shots
  = web-bridge DAC export, 32 silent samples — boot blip, not app
  sound. So capture/playback through our loader is NOT yet proven
  even in emulator; the protocol/codec/host loop is.

## Charm parity

| Muse Charm feature | WP1 watch equivalent | Status |
|---|---|---|
| Whole screen = animated avatar | Full-screen avatar, 10 frames, 6 states | Emulator-verified |
| One press, then ask anything | Tap avatar to talk; side button exits (intercept = future patch) | Emulator (tap); button unverified |
| Hold button to talk / press to end | Tap start -> listening -> thinking -> speaking (scripted timing) | UI verified; real PTT timing future |
| Tap screen to mute | Corner mute toggle + muted/error frames | Emulator-verified |
| Swipe down = history | Swipe down = Persian Vazirmatn history | Emulator-verified |
| Swipe up = notes/camera/minigames | Swipe up = notes/tasks; no camera on WP1 | Notes verified; camera impossible |
| Customizable name/look/voice | Avatar/captions are phone-rendered assets — reskinnable; voice = phone TTS choice | Design-ready, not built |
| Little animations while Muse works | Thinking state frames | Emulator-verified |
| Background tasks check back | Phone companion can push caption+voice later; needs BLE channel + notifications | Design only |
| Standalone 5G/Wi-Fi | None — phone bridge over BLE, phone internet/VPN | Hardware-impossible standalone |
| Cameras | None on WP1 | Impossible |
| Fingerprint button | Side button only, no fingerprint | Impossible |
| 3-mic array | Single watch mic (assumed; channels/gain unmeasured) via phone bridge | Unverified on hardware |
| Speaker voice answers | Watch speaker via loader audio Api (proposed) + ADPCM downlink | Simulated host loop only |

Experience parity: yes, in emulator. Hardware parity: no — stated
plainly. The watch is a Charm-style face/voice terminal; the phone
is its brain, modem, STT/TTS and Muse bridge.

## Verified vs simulated vs unverified

Verified (emulator screenshots): Charm avatar states + animation,
tap/mute/swipe flow, Persian Vazirmatn captions/history/notes with
correct shaping/RTL/digits, loader blit Api + W1DAT streaming,
backward compat with old app, exit to stock face.
Simulated (host only): voice protocol frames, IMA-ADPCM codec
(SNR 26/32 dB), fixture STT/TTS loop, traffic sizes.
Unverified: physical mic/speaker, loader audio capture/playback even
in emulator, BLE MTU/throughput/latency, SCO/Android routing,
Persian STT/TTS quality, Muse backend bridge, side-button intercept,
everything physical (install/OTA/rollback), firmware != 11.0.0.57.

## Artifacts (sha256)

| file | sha256 |
|---|---|
| reverse/build/muse-charm.wp2app (1,852 B) | 8c61aed369335b35d5b13bfb9f60ea6e9e5deaf0a821f789e23334ec338f2db4 |
| reverse/build/loader-fa.pkg (6,452 B) | 18a323d83e2513004b6c14140ffc4bbe45cbb3d65cc0782d54174baed04084fa |
| reverse/build/nor-charm.bin | 825bbfca48b14011e62a449548d60972c7faec6cb732f386e17aa11da0072d2d |
| reverse/build/app-patched-muse.bin | 8c98e63fff41373064e00102bf12eeaa5e39299acbe6bd92d93de71d4b8b4084 |
| phone-stub/render_fa.py | 698cfeb5c3b9561becb85abaeaf082a36f6217cf2a305cec17d7405efe6cf622 |
| phone-stub/avatar.py | acd5260f9cc81eba047b3e6d5f4ace736a3bbd9c66b34f3c15279b26012222cb |
| voice/PROTOCOL.md | b31cc580db12b824f0066246c02cc6f577db89fdc53a06ff60fb4b70d39f1839 |

Docs: phone-stub/FORMAT.md, phone-stub/fonts/README.md,
reverse/notes-vazirmatn.md, voice/AUDIO-ROUTES.md, voice/PROTOCOL.md,
voice/API-PROPOSAL.md, voice/SIM-LOG.md. Clones verified clean.

## Next step

Single next step: implement the loader host-message channel
(send/recv) against a phone stub in the emulator — it unblocks both
live Persian captions (caption record -> blit_a4) and the ADPCM voice
frames, and lets us probe throughput before any physical decision.
Physical install/rollback remains a separate explicit decision.

Update 2026-12-25: the loader host-message channel is implemented and
proven in the emulator against a phone stub (live Vazirmatn captions,
ADPCM uplink/downlink, reconnect, phone camera/GPS request messages).
See CHANNEL.md. Real BLE/mic/speaker remain unverified.
