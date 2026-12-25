# Charm parity stage — what closed, what remains

Status 2026-12-26: software parity gaps closed in the WP1 emulator
(`channel/run_parity.py` → ALL PARITY SCENARIOS PASSED; regression
`channel/run_channel.py` → ALL SCENARIOS PASSED) and the stock BLE
stack reverse-engineered statically ([BLE.md](BLE.md)). Detail:
`channel/PARITY-NOTES.md`, log `channel/logs/parity.log`, summary
`channel/logs/parity-summary.json`, screenshots
`reverse/shots/muse-parity/01–24*.png` (viewed; Persian RTL/joining/
digits correct). **Nothing here is proven on physical hardware.**
Watch off, no charger, firmware version unconfirmed, rollback
unproven — no flash/OTA/BLE contact has occurred.

## Closed in emulator

| Gap | Proof |
|---|---|
| Approval cards | `APPROVAL_REQ 0x60` + Persian Vazirmatn card (CAPTION purpose=1), YES/NO zones → `APPROVAL_DECISION 0x61`; approve («پست کانال رو ساعت ۲۱ منتشر کنم؟») and deny («پرداخت رو تأیید می‌کنی؟») both logged by stub. Shots 04–06 |
| History live sync | `HISTORY_META 0x63` + purpose=2 bitmap, 3 entries; swipe-down shows `LIVE x3` + entries. Shot 07 |
| Notes flow | Swipe-up menu → `NOTE_START 0x64` / `NOTE_STOP 0x65`; stub transcript (purpose=3) shown on watch. Shots 08–11. Real recording/STT remains phone-side |
| Offline queue | Link-down after 15 s silence (OFFLINE + Q3 badge); camera/location/note queued while stub gone, survived app exit/relaunch, flushed in order qseq 1–3 with `QUEUE_ACK 0x67`, no loss. Shots 17–21 |
| Minigame | Swipe-up menu → tap-the-disc, 30 s, score 00→01, target moves. Shots 12–13 |
| Settings | Accent orange→cyan, caption time 6 s→10 s, mute default; applied immediately, still set after relaunch. Shots 14–16, 22 |
| Hold-to-talk fallback | Hold avatar ≥500 ms starts, tap ends (early PTT_STOP, 72 frames seq-contiguous); swipes can't trigger it (loader forwards LVGL PRESSING as TOUCH_MOVE). Shots 02–03 |

Sizes: app image 15,904 B / 16 KiB (`validateWp1App` passes, no
validator deviation; caption arena 8192→4608 B, largest proven record
4,449 B), loader 7,157 B (`validateWp1Loader` passes). Wire added:
0x60/0x61 approval, 0x63 history meta, 0x64/0x65 note start/stop,
0x66/0x67 queue item/ack; bitmap purpose in CAPTION flags bits 1–2.
Api +84/+88 `store_read/write` (abi_minor 2).

Persistence honesty: stock FS/KV write was not safely reachable
(mount unproven, no pinned entry points) and a PSRAM retained blob
was clobbered between launches. Working store is a preallocated
`W1STOR.BIN` in the NOR app volume, written by the loader via the
uncached XIP alias. It survives disconnect and app exit/relaunch in
the emulator; it does **not** survive QEMU restart/reboot/power
loss, and XIP writes would not program physical flash. Real
persistence still needs stock FS/KV reverse engineering. No
host-file faking was used.

## Blocked: side-button talk

Stock navigation owns the side button: the shim only calls
`loader_key(2/3)` (pause/resume), no `key(1)` call site exists, and
cmd4 delete → `loader_stop()` pushes BUTTON only to wake the app to
return. Intercepting hold/press for conversation needs a stock nav
patch (new reverse-engineering + patch surface). Until then:
hold-avatar talk, side button remains the clean exit — arguably
safer than Charm's model while exit paths are unproven on hardware.

## BLE stack findings (headline; full evidence in BLE.md)

- **Own GATT service: feasible via stock APIs.** Firmware itself
  runtime-registers a custom FFD0 service via
  `bt_manager_register_service` 0x100ee178 → `bt_gatt_service_register`
  wrapper 0x101421b0; notify via `bt_gatt_notify_cb` 0x1014220a;
  write-receive is standard Zephyr attr->write dispatched at
  0x100f92ec. Caveats: no unregister (structures leak per boot,
  <512 B), CCC config store appears capped at 8 entries.
- **MTU cap 247 proven** (exchange handler 0x100f9c8c clamps 0xf7;
  default 23, watch initiates exchange). One 128 B frame = one
  notification at MTU ≥131; CHANNEL.md throughput estimates hold,
  TTS 8 KB/s plausible with 7.5–18.75 ms conn-speed modes.
  Notifications-per-interval / TX depth unmeasured; -12 is the
  backpressure signal.
- **Coexistence is the hard constraint:** single connection pointer,
  second central ignored ("Already connected", cb 0x100ed954). The
  Android companion must **replace** Nothing X as the one connected
  central (or we patch the callback; `CONFIG_BT_MAX_CONN` unknown).
  Tunnelling through wewear FFF0 is worse: AES-CBC + authkey =
  sha256(r1‖r2‖APP_SECRET) with per-device secret. SMP is Just
  Works; sppble characteristics need no link encryption.
- `channel/ble/ble_shim.{h,c}`: unproven skeleton against the
  discovered API, mailbox-matching send/recv interface,
  compile-checked freestanding thumbv7em, never run.

## What remains

Physical (needs the watch): charger + firmware version confirmation
(patch locked to 11.0.0.57), install/OTA/rollback/recovery proof,
real BLE behaviour (advertising name/UUID16, MAX_CONN, CCC capacity,
TX depth, companion-connects-without-wewear-auth), real mic capture
+ speaker playback in loader, flash persistence via stock FS/KV,
side-button nav patch, long-run stability, battery drain.

Software (no watch needed): Android companion app implementing the
BLE.md spec (scan, MTU 247 request, service discovery, notify/write,
reconnect; phone camera/GPS/internet/VPN, Persian STT/TTS, Muse
bridge), loader BLE shim integration, Spaces, activity review /
per-app permissions, multi-card approval queueing, per-entry history
records (batch bitmap today), name/voice choice UI.

## Single next step

Build the Android companion + integrate `ble_shim` registration into
the loader, proven against an emulator virtual-BLE (H4) peer if
feasible — all software, no flashing. In parallel the only user-side
blocker is physical: find the charger and confirm the watch firmware
version; no physical step happens without rollback evidence and a
separate explicit go.
