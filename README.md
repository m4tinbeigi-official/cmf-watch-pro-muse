# Muse on CMF Watch Pro (1st gen)

Turning a first-generation **CMF Watch Pro** into a Muse Charm-style voice
gadget: full-screen animated avatar, tap to talk, Persian captions in
**Vazirmatn**, swipe down for history, swipe up for notes.

> ⚠️ **Emulator-proven only. Do not flash a physical watch.**
> Everything here is verified in the WP1 QEMU emulator against stock
> firmware 11.0.0.57. Physical install, OTA, rollback/recovery, real
> microphone/speaker and real BLE are **not** verified yet. The watch has
> no Wi-Fi/cellular/camera: internet (and any VPN) lives on the phone,
> which bridges to the watch over BLE.

## Muse Charm parity audit

Checked 2026-12-25 against Meta's official
[Muse Charm page](https://www.meta.com/muse-charm/) ("One press. Then ask
for anything", choose name/look/voice, learns preferences) and launch
reviews (WIRED, The Verge/Bloomberg coverage) for interaction and hardware
details. Verdict up front: **the experience is largely reproducible, the
hardware is not** — and nothing is proven on a physical watch yet.

Legend: ✅ proven in emulator · 🟡 designed/simulated, not end-to-end ·
🔴 missing, possible in software · ⛔ impossible on WP1 hardware
(phone workaround noted)

| Muse Charm capability | This project | Status |
|---|---|---|
| Full-screen animated avatar, always on screen | Original scientist avatar, 10 frames: idle/blink/listening/thinking/speaking/muted/error | ✅ |
| Tap screen to mute | Corner-tap mute (centre tap starts talking) | ✅ |
| Swipe down: conversation history | Persian history screen; live caption push over phone channel proven in emulator, history sync not yet | ✅ UI · 🟡 sync |
| Swipe up: notes app | Notes screen; real recording/transcription via phone STT not built | ✅ UI · 🔴 |
| Persian/RTL captions | Phone renders Vazirmatn + HarfBuzz, watch blits bitmaps; joining/digits verified | ✅ (Charm has no equivalent claim) |
| Hold main button to talk, press again to end | Tap avatar today; side button is exit. Button intercept not done | 🟡 |
| Voice conversation (mic + speaker) | Full turn proven in emulator over phone channel (simulated mic, ADPCM up/down, caption, CRC-matched playback); real mic/speaker capture in loader unproven | 🟡 |
| Choose name, look, voice; learns preferences | Custom avatar frames phone-side; name/voice choice and learning live in Muse/phone, not built | 🟡 |
| Background tasks that check back (price/ticket watching) | Muse-side capability; watch push/notification path needs the phone channel (in progress) | 🟡 |
| Reminders, calendar, email, purchases, Spotify by voice | Backend/phone capabilities; no watch approval UI yet | 🟡 |
| Approvals before spending/posting/sending; activity review; per-app permissions | Not built; possible as watch cards + phone settings | 🔴 |
| Swipe up: minigames / fidget toy | Not built; trivial canvas app on our loader | 🔴 |
| Spaces opened from history or by asking | Not built; phone/backend dependent | 🔴 |
| Settings (brightness, themes, timeout, airplane mode) | Stock watch settings exist; no in-app settings | 🔴 |
| Offline queue, syncs when back online | Seq/ACK/retransmit + disconnect/reconnect resync proven in emulator; persistent on-watch queue not built | 🟡 |
| Fingerprint unlock built into main button | No fingerprint sensor. Workaround: phone unlock or watch PIN | ⛔ |
| Front 5 MP + rear 9 MP cameras, visual questions (double-press) | No camera. Phone-camera request protocol + stub placeholder implemented; real capture via companion app pending | ⛔ watch · 🟡 phone |
| Standalone 5G (12 months Verizon included), works without phone | No cellular. BLE to phone; phone provides internet/VPN | ⛔ |
| Wi-Fi 6 | No Wi-Fi. Phone provides connectivity | ⛔ |
| Bluetooth audio to earbuds/glasses | Stock BT calling exists; loader BT-audio unknown. Phone can route audio instead | 🔴 |
| GPS | WP1 has multi-system GPS in stock firmware (not exposed to loader); phone-GPS request protocol + stub placeholder implemented | 🟡 phone |
| Display: 2" OLED 466×466, up to 2,000 nits | 1.96" AMOLED 410×502, 600 nits, AOD — close enough for avatar UI | ✅ comparable |
| Battery: up to 24 h | Stock WP1 rated ~13 days typical; our app's drain unmeasured | 🟡 |
| IP54 splash/dust | Stock WP1 is IP68 — better on paper | ✅ |
| Volume buttons | Single side button only; volume via touch/phone | ⛔ |
| Carry strap / keychain pebble form | It's a watch: worn on wrist, plus stock fitness/health apps Charm lacks | ✅ different form |
| Price $299 + paid cellular after year 1 | Watch you already own; no subscription | ✅ |

**Score:** of 27 capabilities checked — 7 ✅ (incl. comparable/better
hardware), 2 with UI done but live sync/recording incomplete, 7 🟡
designed/simulated or backend-dependent, 6 🔴 missing but buildable,
5 ⛔ impossible on WP1 hardware (fingerprint, cameras, 5G, Wi-Fi, volume
buttons), each with a phone workaround except fingerprint. Update
2026-12-25 late: loader↔phone channel proven end-to-end in the emulator
(live Vazirmatn caption push, full voice turn, drop/corrupt recovery,
reconnect resync; see [CHANNEL.md](CHANNEL.md)).
**Nothing above is proven on physical hardware yet**; the ✅ rows are
emulator screenshots/logs in this repo's docs.

## What works today (in the emulator)

- **Our own patched app + W1LD loader**, reverse-engineered from scratch:
  a 2.5 KB shim appended to the stock app hijacks the Calculator view;
  the loader validates/relocates/runs installable apps from `/NOR:`
  (16 KiB code allowance, canvas + bitmap-blit Api). See [REVERSE.md](REVERSE.md).
- **Charm-style Muse app** (`reverse/app-charm/`): original elderly
  spiky-haired scientist avatar, idle/listening/thinking/speaking/muted/
  error states, tap-to-talk, corner-tap mute, swipe history/notes.
- **Persian Vazirmatn UI**: the phone renders Persian text with real
  Vazirmatn + HarfBuzz shaping into RGB565 bitmaps; the watch blits them.
  Correct RTL/joining/digits verified in screenshots. See [VOICE.md](VOICE.md)
  and `phone-stub/`.
- **Voice protocol + host simulation**: BLE GATT framing with IMA-ADPCM
  (up 8 kHz = 4 KB/s, down 16 kHz = 8 KB/s). See `voice/PROTOCOL.md`.
- **Loader↔phone channel** (`channel/`, [CHANNEL.md](CHANNEL.md)): real
  `send_msg`/`recv_msg` in the loader, wire frames byte-identical to the
  planned BLE GATT framing, proven in the emulator over a shared-memory
  mailbox transport (virtual BLE was impractical): live caption push,
  tap-to-talk voice turn, retransmit after drop/corruption, reconnect
  resync, phone camera/GPS request messages. On hardware only the loader
  transport shim changes to BLE GATT; stock BLE stack RE is next.

## Layout

| Path | What |
|---|---|
| `PLAN.md` | Staged plan and hard rules (no physical flash without rollback proof) |
| `PROTOTYPE.md` / `EMULATOR.md` | First prototype and emulator bring-up |
| `REVERSE.md` | Patch + loader design, addresses, evidence |
| `VOICE.md` | Vazirmatn pipeline, Charm parity, voice design |
| `CHANNEL.md` / `channel/` | Loader↔phone messaging: wire protocol, stub, emulator proof |
| `reverse/` | Shim, loader, Charm/Farsi apps, build + emulator harness, RE notes |
| `phone-stub/` | Vazirmatn renderer, avatar frames, voice host stub |
| `voice/` | Audio route analysis, protocol spec, simulation |
| `prototype/` | First canvas Muse prototype |

## Not included, on purpose

- **No vendor firmware or derived binaries** (stock/patched `app.bin`, NOR
  images, fixtures): they are Nothing/CMF copyrighted binaries. Build
  scripts reproduce them locally from the stock 11.0.0.57 package, which
  the upstream [fmctools/cmf-watch-utils](https://github.com/fmctools/cmf-watch-utils)
  project documents and references.
- No emulator runtime/QEMU binaries, no raw firmware disassembly dumps,
  no device logs/identifiers, no generated build outputs or screenshots
  (regenerate with `reverse/run-wp1.py`).

## Credits

- [fmctools/cmf-watch-utils](https://github.com/fmctools/cmf-watch-utils)
  (AGPL-3.0) — firmware tooling, WP1 emulator, format documentation.
- [fmctools/cmf-watch-sdk](https://github.com/fmctools/cmf-watch-sdk)
  (MIT) — WP2 app-loader design reference.
- [Vazirmatn](https://github.com/rastikerdar/vazirmatn) font (OFL-1.1,
  see `phone-stub/fonts/OFL.txt`).
- UX inspired by Meta's Muse Charm. Not affiliated with Meta, Nothing,
  or CMF. Avatar artwork is original.

## License

MIT — see [LICENSE](LICENSE). Third-party components keep their licenses
(see above and `phone-stub/fonts/OFL.txt`).
