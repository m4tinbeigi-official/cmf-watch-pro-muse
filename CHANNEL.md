# Loader ↔ phone host-messaging channel (WP1 emulator proof)

Status 2026-12-25: **proven end-to-end in the WP1 emulator** against a
host phone stub. Live Persian Vazirmatn caption push, tap-to-talk
ADPCM uplink (simulated mic), thinking state, caption + TTS ADPCM
downlink with PCM-CRC verification, drop/corrupt recovery,
disconnect/reconnect resync, phone camera/GPS request messages
(protocol/stub level), and app exit/relaunch all pass in one run:
`channel/run_channel.py` → "ALL SCENARIOS PASSED", log
`channel/logs/run.log`, numbers `channel/logs/summary.json`,
screenshots `reverse/shots/muse-channel/01..11*.png`.

**This is not real BLE and not hardware.** The emulator transport is a
shared-memory mailbox; the wire frames are byte-identical to the
planned BLE GATT host messages, so on hardware only the transport
shim in the loader changes. No physical watch was contacted (watch
off, no charger), no OTA/flash, no external APIs, local fixtures only.

## Transport investigation (evidence)

Options evaluated for guest↔host bytes in the WP1 emulator:

1. **Virtual BLE (H4 chardev `wp1-hci`)** — the QEMU machine can
   forward guest HCI packets to a host chardev, but there is no radio
   backend/peer: the host would have to emulate a BLE controller +
   central + ATT + the stock stack's pairing/auth/GATT behaviour.
   Impractical for this stage and would prove little about the real
   stock BLE stack. Rejected for now; real BLE remains the hardware
   transport (see Unverified).
2. **UART chardev** — guest TX/console only in this machine; no
   modelled RX data path suitable for host→guest messages. Rejected.
3. **Emulator input/frame bridge** — touch/button/time/sensor/snapshot
   commands only; encoding data through them would be slow and
   unfaithful. Rejected as transport (still used for taps/keepalive).
4. **Shared fixture file (NOR/FAT)** — static, no live bidirectional
   channel. Rejected (already used for preinstalled assets).
5. **PSRAM shared-memory mailbox via QEMU gdb stub (RSP)** — chosen.
   Host reads/writes a fixed mailbox at guest `0x187e0000`; the loader
   uses the uncached alias `0x1c7e0000`. Two 32-slot rings of 132 B
   slots `{u32 len, frame[128]}`, monotonic producer/consumer counters
   in a 64 B header (`MCH1` magic, guest/host epoch, ready flags).
   Producer writes slot(s), barriers, bumps write counter; consumer
   copies, barriers, bumps read counter. Loader init zeroes counters
   and bumps `guest_epoch` when the magic survives; relaunch may reuse
   the loader image without bumping epoch (verified), so the stub also
   resyncs when a fresh app HELLO appears in the w2h ring.

RSP findings that shaped the stub (all verified 2026-12-25):

- `PacketSize=0x1000`; binary `X` packet unsupported → hex `M`/`m`
  writes/reads chunked to 1024 B.
- **A single RSP memory access without a following `c` (continue)
  freezes the guest permanently** (guest clock stopped, input bridge
  unacked). Every stub read/write is therefore a transaction:
  interrupt (`\x03`) if running → memory ops → continue. Batched via
  `RSP.begin()/end()` into one stop/continue cycle per ring operation.
- Polling faster than ~5 Hz stop/continue starves the guest; the stub
  polls the header every 0.2 s. This, not bandwidth, bounds emulator
  throughput (see Numbers).
- On reconnect QEMU may push an initial stop reply; the client drains
  it and skips async stop replies ahead of command replies. Closing
  the stub resumes the guest first, so disconnect ≠ frozen watch.
- The guest early-suspends if untouched; orchestration sends a small
  horizontal bottom swipe (neither tap nor page-swipe in the app)
  every 4 s as keepalive, paused around intentional taps. The app
  also keeps polling the channel inside its PAUSE (screen-asleep)
  loop, so HELLO/caption/reconnect work while the screen sleeps.

Risk noted: mailbox sits at the top of PSRAM (`0x7e0000` offset)
assumed free; magic/epoch checks detect clobbering, but stock PSRAM
usage of that region is not fully proven. Emulator-only concern; the
hardware transport is BLE, not this mailbox.

## Wire format (identical for mailbox now, BLE GATT later)

Frame ≤128 B: `type u8, flags u8, turn u16le, seq u16le,
payload_len u16le, payload ≤118 B, crc16-ccitt u16le` over
header+payload. Payload cap is 118 B (not 120) so the CRC trailer
fits the 128 B host message.

| Type | Name | Direction | Reliability |
|---|---|---|---|
| 0x01/0x02 | HELLO / HELLO_ACK | both | resync point; app re-HELLOs every 1.5 s until connected; host HELLO drops partial caption/turn |
| 0x10–0x13 | PTT_START / AUDIO_UP / PTT_STOP / PTT_CANCEL | watch→phone | audio: no retransmit, seq continuity + end totals (frames/samples/duration) checked |
| 0x20 | STATE (1 thinking, 2 speaking, 3 idle, 4 error) | phone→watch | reliable: retransmit until ACK |
| 0x23–0x26 | TTS_START / AUDIO_DOWN / TTS_END / PLAY_DONE | phone→watch, PLAY_DONE back | audio: no retransmit; watch decodes IMA-ADPCM, CRC32s decoded PCM, returns frames/samples/duration/CRC in PLAY_DONE |
| 0x30–0x32 | ERROR / PING / PONG | both | PONG echoes seq |
| 0x40/0x41 | CAPTION / ACK | phone→watch / back | reliable stream, below |
| 0x50/0x51 | PHONE_REQ / PHONE_RESP | watch→phone / back | phone-provided capabilities, below |

**Caption stream:** chunk 0 payload = `total_len u32 + record_crc32
u32 + first 110 B` of a MUB1 A4 record (phone-rendered Vazirmatn,
see `phone-stub/FORMAT.md`); later chunks carry 118 B. Receiver
reassembles into an 8 KiB static buffer (records must be ≤8 KiB;
single-line size-20 captions are ~2.8–4.4 KB), tracks a received
bitmap, ACKs `acked_type, base_contiguous_seq, bitmap32, status`.
Status 1 = CRC16-corrupt frame seen (NAK), 2 = bad chunk, 3 = record
too large, 4 = whole-record CRC32 mismatch (full resend). Sender
window 8, retransmits missing chunks on NAK bitmap or 1.5 s ACK
timeout. Whole-record CRC32 must pass before display; on success the
app enters speaking state and blits the live caption.

**Audio:** IMA-ADPCM, uplink 8 kHz (4 KB/s, 236 samples/118 B frame),
downlink 16 kHz (8 KB/s). Loss handling is explicit: no retransmit
(latency), gaps detected by seq and by end-total/PLAY_DONE mismatch.

**Phone-provided capabilities** (user direction 2026-12-25: do
everything possible on the watch, the rest via the phone, ultimately
phone camera/GPS): `PHONE_REQ` payload `kind u8 (1=camera,
2=location), req_id u16`; `PHONE_RESP` payload `kind, req_id,
status, metadata…`. In the app, top-right corner tap requests the
phone camera, bottom-right requests phone location; the watch ACKs
the response. The stub replies with placeholder metadata only
(camera 4032×3024 ~2.4 MB placeholder flag; location accuracy 25 m,
coordinates withheld). On hardware the Android companion performs
the real capture/fix and streams back a caption/thumbnail — raw GPS
coordinates are not part of the default response. Protocol/stub
level only in this stage; no real camera/GPS anywhere.

## Loader Api changes

Existing Api slots, no layout change (old apps unaffected):
`send_msg` (+36) and `recv_msg` (+40) were -95 stubs, now real:

- `send_msg(buf, len) -> len | negative` — one frame ≤128 B into the
  w2h ring; blocks while ring full up to ~3 s, then -2.
- `recv_msg(buf, cap, timeout_ms) -> frame len | 0 timeout | negative`
  — timeout 0 = poll once; malformed slot dropped with -4.

App (`reverse/app-charm/src/main.rs`) implements the protocol above:
HELLO/reconnect, caption reassembly + live `blit_a4`, host-driven
states, simulated-mic uplink (synthetic 440 Hz triangle, real
IMA-ADPCM encoding — labelled simulated; physical mic capture is
future loader work), downlink decode accounting, PHONE_REQ corners,
channel polling during screen-asleep PAUSE.

Build: `cd reverse && python3 build.py channel` →
`build/loader-chan.pkg` (image 6,676 B, passes upstream
`validateWp1Loader`), `build/muse-charm.wp2app` (image 14,476 B of
16 KiB, passes `validateWp1App`), `build/nor-chan.bin` (patched app +
loader + app + `W1DAT.BIN` assets).

## Phone stub usage

```
cd channel && python3 run_channel.py   # full S1–S4 proof, ~3 min
```

Boots QEMU (`-gdb tcp::12400`, patched app, `nor-chan.bin`),
navigates face → app list → Calculator row (template-matched
"Calculator" text, `channel/calc_template.png`; fixed tap-y and
icon matching both proved unreliable), then:

- **S1** unsolicited live caption «فردا ساعت ۹:۱۵ جلسه با تیم داری،
  یادت نره!» with injected drop (seq 5) + corrupt (seq 2).
- **S2** tap-to-talk: PTT_START + 79 AUDIO_UP frames, STATE thinking,
  caption «باشه، ساعت ۲۱:۰۰ پست رو آماده می‌کنم.», TTS downlink from
  `voice/fixtures/tts-fixture-not-speech.wav` (formant synth, not
  speech), PLAY_DONE PCM CRC asserted equal to host decode.
- **S3** stub disconnect/reconnect, PING/PONG, resync caption
  «دوباره وصل شدم، از همین‌جا ادامه بدیم؟».
- **S3b** PHONE_REQ camera + location corner taps, placeholder
  responses ACKed by the watch.
- **S4** button exit to face, relaunch, handshake resync, caption
  «بعد از اجرای دوباره هم اینجام!», exit.

Code: `channel/rsp.py` (RSP client), `channel/wire.py` (framing +
mailbox), `channel/phone_stub.py` (stub), `channel/run_channel.py`
(orchestration). `channel/diag_hello.py` / `diag_sleep.py` are the
diagnostics that isolated the RSP-freeze and guest-sleep behaviour.
Clones `cmf-watch-utils/` and `cmf-watch-sdk/` untouched (clean).

## Verification matrix (run 2026-12-25 20:18, ALL SCENARIOS PASSED)

| Claim | Evidence |
|---|---|
| Handshake both ways, PING/PONG | `channel/logs/run.log`; `01-charm-idle-connected.png` |
| Live caption not baked into NOR, correct RTL/joining/digits, speaking state | `02-live-caption.png` (viewed: «فردا ساعت ۹:۱۵ جلسه با تیم داری، یادت نره!») |
| Drop+corrupt recovery | S1: 4,449 B record, 38 chunks, 40 transmissions, 2 retransmissions, 1 NAK, delivered 5.10 s |
| Tap-to-talk uplink seq continuity + CRC | 79 frames, 9,322 B ADPCM, 18,644 samples (2.33 s), seq contiguous, PCM CRC32 `0xb306321d`, RMS 4,485; `04-listening.png` |
| Thinking state from host | STATE acked attempt 1; `05-thinking.png` |
| Turn caption + speaking | 4,262 B, 37 chunks, 0 retrans, 6.11 s; `06-turn-speaking.png` (viewed, digits ۲۱:۰۰ correct) |
| TTS downlink integrity | 347 frames, 40,920 B ADPCM, 81,840 samples; PLAY_DONE frames/samples match, PCM CRC32 `0x9ab013bf` host == watch (asserted) |
| Disconnect/reconnect resync, no crash | S3 caption 3,819 B, 33 chunks, 4.32 s; `08-reconnected-caption.png` (viewed) |
| Phone camera/GPS requests | S3b: req 1 camera + req 2 location, placeholder responses ACKed by watch (log) |
| Exit/relaunch with channel up | S4 caption 2,807 B, 24 chunks, 2.81 s; `09-back-face.png`, `10-relaunched-caption.png` (viewed), `11-back-face-again.png` |
| No bad frames | summary `bad_frames: 0` |

## Numbers (emulator-measured; transport-bound, not BLE)

- Caption push: ~2.8–4.4 KB records in 2.8–6.1 s ≈ **0.87–1.0 KB/s**
  record throughput. Wire overhead: 10 B header+CRC per 128 B frame
  (8.5% of payload capacity) plus one small ACK per chunk; S1 wire
  bytes 5,093 for a 4,449 B record incl. 2 retransmissions (+14.5%).
- Audio downlink: 40,920 B ADPCM in 16.7 s ≈ **2.46 KB/s** — below
  the 8 KB/s real-time rate, bounded by 0.2 s header polling +
  stop/continue cycles + ring drain, not by frame size. Uplink
  9,322 B arrived during the ~2.3 s simulated utterance plus drain.
- Raw RSP memory bandwidth measured earlier (16 KiB write ~21 KiB/s,
  read ~11 KiB/s, 16 B poll ~70 ms) is not the limit; the
  stop/continue polling cadence is.

**BLE extrapolation (estimates, WP1 parameters unknown):** with
negotiated MTU 247 (ATT payload 244 B, one 128 B frame per
notification) and a 30 ms connection interval, one frame/interval ≈
3.9 KB/s payload → caption ~1.1 s; TTS downlink 8 KB/s needs ~2.1
frames/interval and uplink 4 KB/s ~1.05 frames/interval, feasible
only if the WP1 stack allows multiple notifications per interval and
MTU negotiation succeeds. With stock MTU 23 (20 B ATT payload) a
128 B frame fragments into 7 ATT packets; a 38-chunk caption becomes
~266 packets ≈ 8 s at one packet/interval — impractical. **MTU
negotiation and notifications-per-interval on WP1 are unknown** and
decide whether voice is real-time on hardware.

## Unverified

- Real BLE GATT on hardware: characteristic design, MTU negotiation,
  connection interval, throughput, coexistence with the stock BLE
  stack and Nothing X pairing/authkey. The loader currently has no
  BLE code; the mailbox shim must be replaced by stock-stack GATT
  calls whose API is not yet reverse-engineered.
- Physical mic capture and speaker playback in the loader (uplink is
  a simulated tone, downlink is decode-accounting only; TTS fixture
  is formant synth, not speech; no Persian STT/TTS yet).
- Android companion app, Muse backend bridge, phone VPN/internet path.
- Real phone camera capture / GPS fix (placeholder metadata only).
- Everything physical from REVERSE.md/VOICE.md still stands: install/
  OTA/rollback, firmware version of the user's watch (patch locked
  to 11.0.0.57), cache/XIP/framebuffer-pool behaviour on hardware,
  side-button talk intercept, long-run stability.
- Mailbox PSRAM region freedom on stock firmware (emulator-only
  transport, but noted above).

## Next steps

Single next step: **reverse-engineer the stock BLE stack API in the
patched app** (GATT server/client entry points, pairing/authkey
handling, MTU/interval parameters) in the emulator, so the loader
transport shim can be swapped from mailbox to BLE GATT with identical
frames — still no physical flash without rollback evidence and a
separate explicit go.

Authorized following stage (user direction 2026-12-25, after this
channel proof; not done here): Charm-parity buildables — minigame,
approval cards, in-app settings, offline queue, side-button talk
intercept — plus real phone-camera/GPS companion behaviour. Watch
does everything it can itself; phone provides camera, GPS, internet/
VPN, STT/TTS and the Muse bridge.
