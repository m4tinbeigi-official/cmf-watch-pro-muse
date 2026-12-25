# Proposed loader/app Api additions for voice (WP1)

Proposal only — nothing here is implemented; `reverse/loader/`,
`reverse/shim/` and the prototype app are untouched (other worker owns
UI/loader). Current table: 72 B, ABI 1.0, fields to `own_back` at +68,
`send_msg` +36 / `recv_msg` +40 are -95 stubs (`reverse/loader/loader.c`).
Append-only growth, WP2 style: existing offsets never move, new fields
after +68, `abi_minor` 0 → 1 when send/recv land, → 2 when audio lands.
An app must check `abi_minor` (and tolerate -95) before calling new fields.
All functions run on the app thread, return i32, negative = errno-style
(-95 unsupported, -107 no host/not open, -11 would-block/full, -22 bad arg,
-12 device open failed) matching WP2 conventions.

## Appended fields

| Offset | Field | Signature | Semantics |
|---:|---|---|---|
| +72 | `mic_open` | `(rate_hz: u32) -> i32` | Start capture, s16 mono at 8000 or 16000 (loader downsamples stock 32 kHz / conditions gain, WP2 `mic::Voice` style). 0 ok, -12 open failed, -11 already open. Foreground only; pause/exit closes. |
| +76 | `mic_read` | `(buf: *mut i16, cap_samples: u32) -> i32` | Copy up to cap samples from loader ring (≥256 ms). Returns samples copied, 0 = none yet (poll/sleep), -107 not open. Never blocks. |
| +80 | `mic_close` | `() -> i32` | Stop capture, drop ring. Idempotent. |
| +84 | `audio_open` | `(rate_hz: u32) -> i32` | Open speaker s16 mono, 8000/16000/32000. Allocates loader queue (≥6 KiB). -12 on failure. |
| +88 | `audio_write` | `(pcm: *const i16, samples: u32) -> i32` | Queue samples; returns samples accepted (partial when queue full, 0 = full, retry after `audio_queued` drops), -107 not open, -22 odd/null. |
| +92 | `audio_queued` | `() -> i32` | Samples still queued (for pre-buffer/underrun logic and PLAY_DONE timing), -107 not open. |
| +96 | `audio_volume` | `(percent: u32) -> i32` | 0..100. WP2 hardware was all-or-nothing; app should scale samples and set 100 until WP1 behavior is measured. |
| +100 | `audio_close` | `() -> i32` | Stop playback, drop queue, release. Idempotent; pause/exit auto-close (WP2 semantics). |
| +104 | `voice_state` | `(state: u32) -> i32` | Optional: app tells loader UI state (0 idle,1 recording,2 waiting,3 playing) so loader can keep panel lit / hold wake lock during recording+playback and show a mic indicator. Loader may ignore (-95) safely. |

Table grows 72 B → 108 B. `send_msg`/`recv_msg` keep their +36/+40 slots
and WP2 signatures `(data,len)->i32` / `(buf,cap)->i32`, 1..128 B;
voice frames (`PROTOCOL.md`) are just messages. New event code for
message arrival (WP2 uses MESSAGE=7, x=length) should be added to
`next_event` alongside existing TOUCH/BUTTON/PAUSE/RESUME.

## Buffer ownership

- App owns all buffers it passes; loader copies synchronously inside
  `mic_read`/`audio_write`/`send_msg`/`recv_msg` and never retains app
  pointers after return (unlike WP2's static-buffer requirement, which
  existed because its loader read app memory asynchronously — if WP1
  loader must do the same, require buffers in the app image and say so).
- Loader owns: mic ring, speaker queue, host inbox/outbox. Sizes are
  loader policy; app discovers pressure only via return values
  (0/partial/-11). No app-visible DMA buffers, no zero-copy.
- ADPCM encode/decode lives in the app (small, testable, codec can evolve
  without loader changes); loader moves PCM only. App budget: codec +
  protocol + state machine ≈ 1–2 KiB of the 16 KiB allowance (estimate,
  unverified until built).

## PTT state machine (app side, matches UI states)

```
idle --tap mic--> recording --tap stop / 30s cap--> waiting
  ^                  |  mic_open(8000); stream AUDIO_UP     | STATE(thinking),
  |                  |  as mic_read yields >=240 samples   | TRANSCRIPT,
  |                  +--tap cancel--> idle (PTT_CANCEL,    | ANSWER_TEXT
  |                                     mic_close)        v
  +---- PLAY_DONE <-- playing <-- TTS_START + pre-buffer >=0.5s audio
                     audio_open(16000); audio_write as AUDIO_DOWN
                     arrives; TTS_END + audio_queued()==0 => done
```
Errors (ERROR frame, -107 no host, seq gap, timeout 20 s in waiting)
return to idle with a brief error state; mic/speaker always closed on
exit/pause. Side button keeps its exit meaning in every state (existing
prototype behavior); recording must not trap the user.

## What each environment can prove

| Claim | Emulator | Hardware only |
|---|---|---|
| Api table growth, app state machine, protocol framing | ✅ | |
| Mic capture path (synthetic 1 kHz triangle via ADC DMA, 32 kHz stock diag) | ✅ if loader uses stock record path or modeled DMA regs | real mic gain/noise/channel count |
| Speaker path (DAC DMA 16/32 kHz, `speaker.pcm`/WAV capture, sample-exact) | ✅ | loudness, PA, fidelity, volume curve |
| ADPCM quality/rate | ✅ (sim SNR 26 dB uplink speech fixture) | intelligibility through real speaker in a room |
| Host channel throughput/latency, MTU, connection interval | ❌ (no BLE model; WP2 Netsim numbers are not WP1) | ✅ probe required |
| HFP/SCO routing, BVRA trigger | ❌ explicitly unmodeled | ✅ |
| Power/thermal, coexistence with calls/notifications | ❌ | ✅ |

Loader implementation unknowns to RE first (not assumed): WP1 stock
`audio_record`/`audio_track` entry points and calling conventions
(strings exist, addresses unpinned), whether they are safe to call from
loader context while stock UI is covered, sample-rate/channel config the
stock recorder accepts besides the 32 kHz factory mode, and the host
channel hook point (Milestone A dependency).
