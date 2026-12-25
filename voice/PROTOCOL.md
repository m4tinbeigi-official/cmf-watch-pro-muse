# Muse voice protocol v1

Frames ride the future host channel as opaque messages, WP2 model:
**one frame = one host message, 1..128 B**, both directions
(`cmf-watch-sdk/docs/abi-1.1.md`). If a larger MTU is ever negotiated, the
same frames may grow to the negotiated `max_frame`; receivers must accept
any frame ≤ their advertised max and senders must not exceed the peer's.
Implemented and simulated in `phone-stub/voice/` (socketpair; the 2-byte
length prefix there is simulation transport only, never sent over BLE).

## Frame layout (all integers little-endian)

| Offset | Size | Field |
|---:|---:|---|
| 0 | u8 | type |
| 1 | u8 | flags: bit0 `LAST` (final chunk of a stream/text), bit2 `STATE_PRESENT` (audio payload prefixed with ADPCM state, see below); other bits reserved, send 0 |
| 2 | u16 | turn_id — increments per PTT turn, wraps; both directions echo it |
| 4 | u16 | seq — per (direction, stream): AUDIO_UP, AUDIO_DOWN, TRANSCRIPT, ANSWER_TEXT each count from 0 within a turn; control frames send 0 |
| 6 | u16 | payload_len — must equal frame length − 8 |
| 8 | … | payload, ≤ max_frame − 8 (120 B at the 128 B cap) |

A frame with wrong payload_len, unknown type, or stale turn_id is dropped
and answered with ERROR (control frames) or ignored (audio). Audio seq gaps
are fatal to the stream (ADPCM state is continuous): receiver sends
ERROR/SEQ_GAP, sender aborts the turn; no retransmission — BLE GATT is
ordered/reliable, a gap means the channel itself dropped messages (e.g.
WP2-style depth-4 inbox overflow), which flow control must prevent:
sender keeps ≤3 unacknowledged-by-progress audio frames in flight when the
channel is poll-bound, or streams at ≤ negotiated rate. (Simulation is
lossless and asserts seq continuity.)

## Types

| Type | Dir | Payload |
|---:|---|---|
| 0x01 HELLO | w→h | ver u8 (=1), max_frame u16, codec bitmap u8 (bit0 PCM16, bit1 IMA-ADPCM, bit2 Opus-reserved), rate bitmap u8 (bit0 8k, bit1 16k, bit2 24k, bit3 32k, bit4 48k) |
| 0x02 HELLO_ACK | h→w | ver u8, max_frame u16 (chosen, ≤ both), uplink codec u8, downlink codec u8 |
| 0x10 PTT_START | w→h | audio-start (below) |
| 0x11 AUDIO_UP | w→h | encoded audio chunk |
| 0x12 PTT_STOP | w→h | end block (below) |
| 0x13 PTT_CANCEL | w→h | reason u8 (0 user, 1 timeout, 2 error) |
| 0x20 STATE | h→w | state u8: 1 thinking, 2 speaking, 3 idle, 4 error |
| 0x21 TRANSCRIPT | h→w | UTF-8 chunk of recognized user speech, LAST on final |
| 0x22 ANSWER_TEXT | h→w | UTF-8 chunk of answer (for screen), LAST on final |
| 0x23 TTS_START | h→w | audio-start |
| 0x24 AUDIO_DOWN | h→w | encoded audio chunk |
| 0x25 TTS_END | h→w | end block |
| 0x26 PLAY_DONE | w→h | end block (frames/samples actually played) |
| 0x30 ERROR | either | code u8 (1 bad frame, 2 seq gap, 3 unsupported, 4 busy, 5 no host), then UTF-8 message |
| 0x31 PING / 0x32 PONG | either | empty (also the poll that drains a WP2-style outbox) |

Audio-start payload (8 B): codec u8 (0 PCM16, 1 IMA-ADPCM, 2 Opus
reserved), rate_code u8 (0=8000, 1=16000, 2=24000, 3=32000, 4=48000),
channels u8 (=1), frame_ms u8 (nominal chunk duration, informational),
total_samples u32 (0 if unknown/streaming; set for TTS).

End block (8 B): total_frames u16, total_samples u32, duration_ms u16.
Receivers verify total_frames against frames received; total_samples trims
codec padding (ADPCM pads to an even sample count).

## Audio chunking

Default profile: uplink IMA-ADPCM 8 kHz mono, downlink IMA-ADPCM 16 kHz
mono (8 kHz fallback if throughput probe is poor). ADPCM state
(predictor 0, index 0) resets at PTT_START/TTS_START and runs continuously
across chunks; nibbles low-first. At 120 B payload: 240 samples =
30 ms uplink, 15 ms downlink. At max_frame 512: 504 B payload = 1008
samples (126 ms / 63 ms) — sender may use any payload ≤ max_frame−8;
chunk duration is not fixed by the protocol. Optional loss tolerance:
flags bit2 `STATE_PRESENT` prefixes payload with predictor i16 + index u8
(3 B), letting a receiver resync after a gap at slight quality cost;
not used in simulation, off by default.

Text chunking: UTF-8 split on character boundaries, ≤ max_frame−8 bytes
per chunk, seq from 0, LAST on the final chunk. Empty text = one empty
chunk with LAST. TRANSCRIPT precedes ANSWER_TEXT precedes TTS_START;
STATE(thinking) is sent as soon as PTT_STOP is processed so the UI can
leave "recording" immediately.

## Turn sequence (half-duplex PTT)

```
watch                                   host (phone companion)
  | HELLO -----------------------------> |
  | <--------------------------- HELLO_ACK
  | PTT_START -------------------------> |   UI: recording
  | AUDIO_UP seq=0..n -----------------> |   (stream while speaking)
  | PTT_STOP --------------------------> |   UI: waiting
  | <----------------------- STATE(thinking)
  | <----------------------- TRANSCRIPT chunks (LAST)
  | <----------------------- ANSWER_TEXT chunks (LAST)
  | <----------------------- TTS_START    UI: playing (after pre-buffer)
  | <----------------------- AUDIO_DOWN seq=0..m (LAST)
  | <----------------------- TTS_END
  | PLAY_DONE -------------------------> |   UI: idle
```
PTT_CANCEL or ERROR from either side aborts to idle; a new PTT_START with
a new turn_id supersedes any unfinished turn. Max recording 30 s
(watch-enforced, then auto PTT_STOP); max TTS 60 s. Privacy: mic opens
only between PTT_START and PTT_STOP/CANCEL; host stores nothing by default.

## Simulation mapping

`phone-stub/voice/protocol.py` is the reference codec (frames + IMA-ADPCM);
`watch_sim.py` / `host_stub.py` are the two endpoints; `run_sim.py` runs
max_frame 128 and 512 over a socketpair and logs traffic to
`voice/SIM-LOG.md`. Fixture limits (flite English input, fixture
transcript, formant-synth TTS) are labeled there and in the code.
