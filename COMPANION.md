# Android companion + loader BLE shim (WP1)

Status 2026-12-26: **source complete, nothing proven on a phone or
watch.** `companion/` is a buildable Android project (Kotlin,
platform BLE/STT/TTS APIs, one AndroidX dependency) implementing the
phone side of the emulator-proven wire protocol over BLE GATT.
`reverse/build.py loader-ble` compiles/packages the loader with the
BLE transport shim behind `LOADER_BLE_TRANSPORT`; the default build
keeps the emulator mailbox and the channel regression still passes
on it. No physical watch/phone contact, no flashing, no external
APIs or credentials: the Muse bridge is an interface with an offline
echo stub and a user-configured HTTP implementation.

## Architecture

```
watch app (app-charm)          loader Api send_msg/recv_msg
        |  wire frames <=128 B (channel/wire.py, identical bytes)
        +-- emulator: PSRAM mailbox (default build, proven)
        +-- hardware: BLE GATT via channel/ble/ble_shim.c
                      (LOADER_BLE_TRANSPORT build, compile-checked only)
                              |  notify (watch->phone)
                              |  write-without-response (phone->watch)
Android companion (companion/)
  BleClient        scan/connect/MTU 247/discover/subscribe/write queue
  CompanionService foreground service + protocol engine (below)
  CaptionRenderer  Vazirmatn fa text -> MUB1 A4 record (phone-stub/FORMAT.md)
  VoiceLoop        TTS fa-IR -> WAV -> 16 kHz PCM -> IMA-ADPCM downlink;
                   SpeechRecognizer fa-IR on phone mic (notes/tests)
  PhoneActions     camera capture intent + GPS fix (PHONE_REQ/QUEUE_ITEM)
  MuseBridge       interface; StubMuseBridge (echo, offline) or
                   HttpMuseBridge (user's own server, settings UI)
  MainActivity     setup/debug UI: scan candidates, test buttons, log
```

Watch does everything it can itself (avatar, states, history/notes
screens, approval cards, offline queue, settings, minigame); the
phone provides camera, GPS, internet/VPN, Persian STT/TTS and the
Muse bridge — the user's direction from 2026-12-25.

## BLE service

UUIDs are the project values already in `channel/ble/ble_shim.c`:

| Role | UUID | Properties |
|---|---|---|
| Service | `6d757365-0001-4000-8000-000000000001` | primary |
| Write (phone→watch) | `6d757365-0002-4000-8000-000000000001` | write + write-without-response, perm write |
| Notify (watch→phone) | `6d757365-0003-4000-8000-000000000001` | notify + CCC |

- One wire frame per write/notification. Companion requests MTU 247
  (stock stack cap proven, BLE.md; watch also initiates exchange).
  At MTU ≥131 a 128 B frame is one ATT packet; below that the app
  logs a warning (voice impractical fragmented).
- **Scan is unfiltered**: stock advertising carries flags + an
  incomplete 16-bit UUID list + manufacturer data, not our 128-bit
  service UUID, so filtering by service UUID would find nothing.
  Candidates are ranked (advertises our UUID, then CMF/Watch-like
  name) and the user picks; the address is saved for auto-reconnect
  with backoff (2 s → 60 s).
- **Single-central constraint (BLE.md): the companion replaces
  Nothing X.** The watch stores one connection pointer and ignores a
  second central ("Already connected"). Disconnect/forget the watch
  in Nothing X before connecting the companion, or connection will
  silently fail and stock notifications/calls/weather sync stop
  while the companion holds the slot. That trade-off is inherent
  unless the manager callback is patched (future RE).
- No link encryption is required by our characteristics (perm 2/3,
  like stock sppble); SMP is Just Works if bonding is ever needed.

## Protocol engine (CompanionService)

Byte-identical frames to `channel/wire.py` (Wire.kt is a pure-JVM
port; Adpcm.kt likewise from `phone-stub/voice/protocol.py`):

- HELLO/HELLO_ACK both ways on connect; PING every 5 s (watch marks
  link down after 15 s silence and resumes HELLO).
- Reliable CAPTION stream: window 8, ACK base+bitmap32, retransmit
  missing on NAK progress or 1.5 s silence, 60 s cap — same
  algorithm as `channel/phone_stub.py`. Purposes: caption,
  approval card, history, notes transcript (flags bits 1–2).
- Reliable STATE (thinking/speaking/idle/error) retransmit-until-ACK.
- Voice turn: PTT_START/AUDIO_UP (8 kHz IMA-ADPCM, seq-gap logging)
  /PTT_STOP totals → decode PCM → `MuseBridge.voiceTurn` → STATE
  thinking → Persian caption (watch enters speaking) → TTS fa-IR
  synthesized to file, resampled 16 kHz, ADPCM `AUDIO_DOWN` paced
  ~12 ms/frame → PLAY_DONE logged with PCM CRC32.
  Android `SpeechRecognizer` cannot transcribe arbitrary PCM, so
  watch-mic transcription is the bridge server's job; phone-mic
  SpeechRecognizer (fa-IR) covers notes and manual tests.
- Approval: `APPROVAL_REQ` + purpose-1 card; `APPROVAL_DECISION`
  forwarded to the bridge and recorded in history.
- History: last 3 entries as one purpose-2 bitmap + `HISTORY_META`;
  entries persist in SharedPreferences (transcripts, answers,
  decisions, notes).
- Notes: `NOTE_START` starts phone-mic fa-IR STT; transcript returns
  as purpose-3 bitmap. (Watch-mic note recording would need loader
  mic capture + AUDIO_UP during notes — future work.)
- Offline queue: `QUEUE_ITEM` ACKed every time, acted on only on
  first sight of a qseq (dedup set persisted, last 64); camera/
  location kinds run the phone action, note kind is logged.
- `PHONE_REQ` camera → system capture intent (FileProvider,
  metadata w/h/bytes back in `PHONE_RESP`, placeholder flag 0);
  location → `LocationManager` fix (12 s timeout, last-known
  fallback), `PHONE_RESP` carries accuracy only — **raw coordinates
  never go to the watch**, they stay on the phone as bridge context.

Caption rendering mirrors `phone-stub/render_fa.py` (caption
max_w 380, size 20 bold, fg green RGB565; approval 20 bold white;
history 16; transcript 18), packs MUB1 A4 (not raw RGB565: A4 is
the proven wire format, 4× smaller, fg colour in the header), and
shrinks/truncates to fit the 4,608 B watch arena.

## Muse bridge: stub vs real

- `StubMuseBridge` (default, endpoint empty): offline echo. Voice
  turns answer «صدات رسید، ولی هنوز به Muse وصل نیستم…» so the full
  watch loop (caption + TTS) can be exercised with no server.
- `HttpMuseBridge`: POST `{endpoint}/v1/turn`, Bearer token from
  settings, JSON `{locale, sample_rate, audio_pcm16_b64, text,
  location|null, photo_path}` → `{transcript, answer}`. Endpoint and
  token are user-configured placeholders in the settings UI;
  nothing is hardcoded. **TODO(real Muse):** run a server behind
  that contract doing Persian STT + Muse + memory (phone VPN
  applies to the connection), or replace the implementation.

## Build / install (user steps)

Prerequisites: Android Studio (or JDK 17 + Android SDK 34 + Gradle
8.7). No wrapper jar is committed (binary); Android Studio generates
it on open, or run `gradle wrapper --gradle-version 8.7` once.

```sh
cd companion
tools/fetch-vazirmatn.sh        # copies OFL TTFs from ../phone-stub/fonts
./gradlew :app:assembleDebug    # APK: app/build/outputs/apk/debug/
./gradlew :app:testDebugUnitTest
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Then: grant permissions (Bluetooth scan/connect, notifications,
microphone, camera, location), disconnect the watch in Nothing X,
tap اسکن بلوتوث, pick the watch candidate, watch the log for
`ble: service ready` → `متصل و هم‌گام با ساعت`, and use the test
caption/approval buttons before trying voice. **The watch side of
this only exists once the BLE loader build is installed on the
watch, which has not happened and must not happen yet** (below).

Permissions (manifest): `BLUETOOTH_SCAN` (neverForLocation) +
`BLUETOOTH_CONNECT` (Android 12+), legacy Bluetooth ≤30,
`FOREGROUND_SERVICE` + `FOREGROUND_SERVICE_CONNECTED_DEVICE`,
`POST_NOTIFICATIONS`, `RECORD_AUDIO`, `CAMERA`,
`ACCESS_FINE/COARSE_LOCATION`, `INTERNET`. minSdk 29, targetSdk 34,
compileSdk 34, AGP 8.5.2, Kotlin 2.0.20, only dependency
`androidx.core:core-ktx:1.13.1` (+ JUnit for tests).

## Loader BLE integration

`reverse/loader/loader.c`: `#ifdef LOADER_BLE_TRANSPORT` includes
`channel/ble/ble_shim.c` as a single TU and swaps `api_send_msg`
(one frame = one notification, -12 backpressure retried ≤3 s,
-128/-27 returned immediately), `api_recv_msg` (poll shim RX ring)
and init (`ble_shim_init()` once per boot instead of `mb_init()`).
Default build is byte-for-byte the mailbox loader (image 7,157 B,
same sha256 as before the change). `python3 reverse/build.py
loader-ble` builds/packages only (image 8,805 B, 75 relocs, passes
upstream `validateWp1Loader`); no NOR install, never run in the
emulator (no BLE peer).

One skeleton bug fixed during integration: `ble_shim.c` called
stock malloc with one argument; the proven signature is
`malloc(size, tag)` (reverse/common/stock.h). Calls now pass
`"muse_ble"` and the macro is include-guarded.

## Verification in this VM (honest)

- **No JDK, Kotlin compiler, Gradle, or Android SDK in the VM**
  (checked: no `java`/`kotlinc`/`gradle`/`adb`, no SDK dirs, apt
  lists empty). The APK was **not** compiled and the Kotlin unit
  tests were **not** run here. First build on the user's machine may
  surface compile errors; the code was written against API 34
  signatures and statically reviewed, but that is not a compile.
- `python3 companion/tools/vectors.py` → **ALL COMPANION
  VECTOR/STATIC CHECKS PASSED** (35 checks): every hex vector
  embedded in WireTest/AdpcmTest regenerated from
  `channel/wire.py` + `phone-stub/voice/protocol.py` + MUB1 packing
  (HELLO/HELLO_ACK/STATE/PING frames, 3 caption chunks of a 300 B
  record, ACK payload, MUB1 record, ADPCM small + 236-sample sine
  frame + decoded PCM CRC32); ADPCM STEP/INDEX tables and all Wire
  constants extracted from Kotlin and compared equal to Python;
  UUIDs agree BleClient.kt ↔ ble_shim.c; manifest permissions/FGS
  type present; no hardcoded endpoint/token literals.
- Loader: both variants compile clean with clang-23 thumbv7em
  (`-Wall -Wextra`, no warnings after the malloc fix); standalone
  `ble_shim.c` freestanding compile also clean; both packages pass
  upstream `validateWp1Loader`.
- Mailbox regression: `channel/run_channel.py` rerun after the
  loader change → **ALL SCENARIOS PASSED** (158.7 s, bad_frames 0,
  PLAY_DONE PCM CRC match; log `channel/logs/run.log`). A first
  rerun failed in app-list navigation (Calculator template match
  never converged under VM load) before any channel code ran;
  the mailbox loader image is unchanged either way.

## Unverified

- Everything on real hardware: BLE advertising/discovery of our
  service, pairing/bonding, MTU negotiation result, connection
  interval, notifications-per-interval / TX depth (-12 rate),
  CCC capacity with stock services, companion connecting while
  Nothing X is disconnected, watch-side `bt_gatt_service_register`
  from loader context (shim never run), manager-conn pointer read.
- Physical watch install/OTA/rollback/recovery, firmware version of
  the user's watch (patch locked to 11.0.0.57), charger still
  missing at last report. **Do not flash the BLE loader build.**
- Loader mic capture / speaker playback (uplink still simulated
  tone in emulator; downlink decode-accounting only).
- Android compile itself (no SDK here), runtime permission flows,
  foreground-service behaviour on the user's Android version,
  SpeechRecognizer fa-IR availability/quality, TTS fa-IR voice
  presence/quality, camera intent + GPS fix on device, battery.
- Muse bridge server (contract only), Persian STT quality,
  end-to-end latency watch→phone→server→TTS→watch.
- Vazirmatn rendering via Android Canvas vs Pillow/libraqm:
  shaping should match (both HarfBuzz), metrics/wrap may differ
  slightly; record-size shrink loop guards the arena limit.

## Single next step

Build the companion in Android Studio (`tools/fetch-vazirmatn.sh`,
`./gradlew :app:testDebugUnitTest :app:assembleDebug`), install on
the phone, and confirm it scans/connects far enough to log
`Muse service not found` against the stock watch (proving scan +
GATT + Nothing X single-central behaviour) — still no watch
flashing. In parallel, the physical blocker stands: find the
charger, confirm firmware 11.0.0.57, and get rollback evidence
before any loader install is even discussed.
