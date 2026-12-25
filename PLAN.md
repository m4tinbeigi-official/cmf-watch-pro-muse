# Muse on CMF Watch Pro (1st gen) — standalone UI route

Owner decision (2026-12-25): pursue the on-watch standalone UI route and accept
the device risk. That acceptance does NOT skip stages: no physical flash until
emulator proof, a stock-rollback path, and a separate explicit go at flash time.
Note: the watch has no Wi-Fi/cellular, so "standalone" means the app/UI lives
on the watch; Muse answers still arrive via the phone over BLE.

## Known state (from fmctools/cmf-watch-utils docs, read 2026-12-25)
- Reference firmware: 11.0.0.57, board ats3085c_jx_watch_ext_nor_max,
  ATS3085C, 410x502 rectangular display, 32 MiB NOR configured, no NAND
  registered in firmware.
- Experimental WP1 app execution exists in the EMULATOR only: a stock-app
  patch adds a Custom Apps view (private view 240), a checked W1LD loader
  package, 16 app slots, 16 KiB code allowance per app.
- App API today: canvas rectangles + legacy 16px text, touch, timing, exit.
  Unsupported: phone messaging, app filesystem, audio, vibration, battery,
  wall clock, LVGL batches, widgets.
- Explicit upstream warning: do not install the experimental firmware/loader
  on a physical WP1. No physical WP1 update, rollback, or recovery verified.
- Offline container tooling is verified: unchanged rebuild byte-identical;
  app-only rebuild passes checksum/XML checks. That is not a verified
  physical OTA.

## Gaps to a real Muse app on the physical watch
1. Physical install path: prove stock OTA accepts a rebuilt (first
   byte-identical, then minimally patched) WP1 package, or find another
   write path. Highest brick risk; needs rollback evidence first.
2. Recovery: bootloader/recovery route for WP1 is unverified (UART path
   unknown). Without it, a bad app patch can be permanent.
3. Phone messaging for apps: BLE host-message channel must be added to the
   loader/patch (WP2 has host messages; WP1 API returns -95 today).
   Without it the watch app cannot reach Muse at all.
4. Text: legacy 16px canvas text almost certainly lacks Persian glyphs/RTL.
   Options: phone renders answer pages to bitmaps and streams them, or embed
   a small Persian bitmap font + shaping in the 16 KiB budget (hard).
   Bitmap streaming is the realistic v1.
5. Input: touch-only canvas; voice input would need audio API work.
   v1 input = preset prompts / tap-to-ask, typed on phone.

## Stages
- Stage 0 (now): repos cloned read-only; docs reviewed. Confirm the owner's
  watch firmware version (Settings > About) — patch addresses are pinned to
  11.0.0.57.
- Stage 1 (emulator, no watch contact): build/run WP1 emulator + experimental
  loader; write a 16 KiB Muse UI prototype (chat bubbles as rectangles/text,
  preset prompts, fake streamed answer) and verify launch/exit/relaunch.
- Stage 2 (emulator): design + implement phone-messaging in the loader over
  the virtual BLE transport; phone companion stub sends answer bitmaps/text.
- Stage 3 (physical, read-only): BLE scan/info against the real watch;
  verify firmware/board; capture stock state. No writes.
- Stage 4 (physical write, separate explicit approval): only with a proven
  rollback or owner's informed acceptance that recovery may be impossible.
  First write = byte-identical stock rebuild if the OTA path allows it;
  patched app only after that boots.

## Hard rules
- Never flash WP2/WP3 firmware or loader files to WP1.
- No device writes without explicit owner approval at that stage.
- Keep MAC/serial/authkeys out of files and logs.
