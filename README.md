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
  (up 8 kHz = 4 KB/s, down 16 kHz = 8 KB/s), full loop simulated on host.
  See `voice/PROTOCOL.md`. Loader↔phone messaging channel is in progress.

## Layout

| Path | What |
|---|---|
| `PLAN.md` | Staged plan and hard rules (no physical flash without rollback proof) |
| `PROTOTYPE.md` / `EMULATOR.md` | First prototype and emulator bring-up |
| `REVERSE.md` | Patch + loader design, addresses, evidence |
| `VOICE.md` | Vazirmatn pipeline, Charm parity table, voice design |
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
