# WP1 shim + W1LD loader — implementation record

Date: 2026-12-25. Emulator only; no physical watch contact.
Result: **M1–M4 all proven with screenshots** (`shots/muse-m1..m4/`).
`prototype/build/muse.wp2app` runs on the WP1 emulator: renders, streams,
responds to prompt taps, exits via side button, relaunches cleanly.

Language: C, clang-23 `--target=thumbv7em-none-eabi -mcpu=cortex-m4
-mthumb -Os -ffreestanding -fno-builtin -nostdlib -fuse-ld=lld-23`.
Justification: tiny shim (2,558 B of 18,304 B budget), direct control of
sections/relocations, no runtime/panic machinery, shared FAT/WP2A header
(`common/pkg.h`) between shim and loader. Loader additionally compiled
`-mno-movt` so symbol addresses materialise as literal-pool words
(R_ARM_ABS32 relocs) instead of movw/movt immediates — without it the
loader had 0 relocs and would have pointed at link-time addresses.

Build: `python3 build.py m1|shim|loader-proof|loader` (outputs `build/`).
NOR images built by `install-nor.mjs`, importing upstream
`cmf-watch-utils/emulator/web/wp1-app-storage.mjs` read-only;
`validateWp1Loader`/`validateWp1App` pass; 0 bytes changed outside the
app volume. Clones verified clean (`git status --porcelain` empty);
fixtures unchanged (app.bin sha256 `206717b2…3038`, nor.bin `c673d64c…93c7`).

## Artifacts (sha256)

| file | size | sha256 |
|---|---|---|
| build/shim-m1.bin | 1,002 | 3c40fa1c695bdc47fc075b54ab9008338a50162c32437b7e62949579d9975e0a |
| build/app-m1.bin | 1,686,636 | e91c66d91583af027789a91d6f688ce3649bcdb3a60d6f653e00983796289544 |
| build/shim.bin | 2,558 | d6aab86740504481f387a618af03f7d88ab4699adf8e2329697ca9c98ec44a0b |
| build/app-patched-muse.bin | 1,688,192 | 8c98e63fff41373064e00102bf12eeaa5e39299acbe6bd92d93de71d4b8b4084 |
| build/loader-proof.pkg | 3,176 | b818986445a9b7cc193934290e0735bda2c609b90db563aed2b059711d9e62a5 |
| build/loader.pkg | 4,508 | befafd805e297ee209adca2e5733b29a08b204b5677cdafd1e5c8b9c8c444a81 |
| build/nor-m2.bin | 33,554,432 | 84a47435e4dbf6a973cf8659ad0e299431763831328e7f0ab78cd8d883209427 |
| build/nor-muse.bin | 33,554,432 | 046ce3c2e535dafb2ae244803616227731af463973361ae5de3f91189115d5ac |
| prototype/build/muse.wp2app (input) | 2,166 | 423d27d8dcfde2fb3dd9273f89fc8924adfda29a96d50a42277aa1bad2fb61e6 |

Loader image 4,316 B, 32 relocs, entries run=0xfc stop=0x7a8 key=0x8b0
(odd in prefix). Proof loader image 3,036 B, 19 relocs.

## Design

- **Patch**: stock `fixtures/app.bin` + shim appended at file 0x19b880
  (guest 0x1019b880); calc_view record 103 handler word at file 0x37b44
  → shim handler|1 (verified old handler 0x1007fdbd, id 148 before
  patching); ACTH body length grown, both checksums rebuilt and asserted.
- **Shim** (`shim/shim.c`, no writable globals; state malloc'd at
  view_data[3]): cmd2 → post layout message (see deviations); cmd3 →
  read `W1LOAD.BIN` from FAT12 XIP 0x111f0000 (BPB parsed generically,
  cluster chains followed), validate WP2A kind 1 + W1LD prefix
  (ver 1, 410×502, tag c1575158e9c741df, entries odd/≥33/in-bounds,
  run == header entry|1, first reloc ≥32), malloc-copy, relocate, call
  run(ctx) with `{magic 'SHM1', view_id, view_data, disp, malloc, free,
  log=NULL, fat_base}`. On run error, shim draws an error screen with the
  stage code. cmd4 → loader stop(); free loader image only if stop
  returns 0 (1 = app thread parked/hung, leak deliberately). cmd8 →
  key(2 pause), cmd7 → key(3 resume).
- **Loader** (`loader/loader.c`): 410×502 RGB565 FB from UI-mem type 0
  (see below), `lv_img` on the view screen, img_dsc
  `header = 4 | 410<<10 | 502<<21`, data_size 411,640. Reads
  `W1A00.BIN`, validates WP2A kind 0 / abi_minor 0 / CRCs / bounds
  (≤16 KiB code, or icon-bearing ≤44,048 with WP2I prefix + entry
  ≥27,664), relocates into malloc'd image, builds 72-byte ABI-1.0 Api
  table (fill_rect/draw_text/present/next_event/motor=-95/millis/exit +
  -95 stubs to +68; own_back(true) → exit(-95)). App runs on its own
  thread via os_thread_create (0x118 struct + 8 KiB stack, prio 12).
  Api calls touch only FB memory / event ring / dirty flag; a 20 ms
  LVGL timer invalidates the img when dirty. Touch: PRESSED/RELEASED
  callbacks on the img (CLICKABLE added, scroll/gesture-bubble cleared)
  push TOUCH_DOWN/UP with exact coordinates. next_event polls the ring
  with os_sleep(5), timeout 0xFFFFFFFF = forever. draw_text: embedded
  8×8 font (font8x8_basic, public domain, via cmf-watch-sdk) scaled 2×
  into 16 px cells, fg-only, UTF-8 non-ASCII → one `?` cell.
- **Stop**: push BUTTON → prototype returns 0 → done flag → bounded
  ~1 s wait + 30 ms grace → delete timer/img (UI thread), free
  FB/app/thread buffer; shim frees loader image. Relaunch proven (M4):
  fresh loader copy per launch, .bss materialised as zeros in package.
  Known limitation: an app calling Api.exit() parks its thread in loader
  code; stop then deletes UI objects but leaks FB/app/stack/loader
  image (memory-safe, ~420 KB) rather than freeing under a live thread.
  Prototype exits by returning, which takes the clean path.

## Deviations from prescribed architecture (evidence-based)

1. `view_data[0]` is **lv_disp_t\***, not the screen object — every stock
   handler passes it to lv_disp_get_scr_act (applist 0x10054b5e, calc
   0x1007fe86). Shim ctx passes `disp`; loader calls scr_act itself.
2. **cmd2 returning 0 deadlocks** the view ("view 148 not inflated",
   cmd3 never arrives). cmd2 must post the layout message:
   `0x10148226(view_id)` (test_longview cmd2 tail-calls it). After fix:
   layout inflated/finished/focused in UART.
3. Observed open sequence **cmds 3, 8, 7** (M1 screen label), so cmd8
   must not stop the loader. Stop only on cmd4 (delete; stock calc cmd4
   deletes its root obj there, objects still alive); cmd8 = pause,
   cmd7 = resume, cmd5 = log only.
4. App thread prio **12**, not 14: observed service prios are 3 (UI) to
   13 (vendor); 12 stays inside the observed range, below UI.
5. FB cannot come from stock malloc: 411,640 B failed (loader error
   -60 on screen, M2 first run). FB comes from **ui_mem type 0** pool
   (10 blocks × 0x64800 B), the stock framebuffer allocator.

## Pinned stock addresses (firmware 11.0.0.57; full evidence in common/stock.h)

malloc 0x1013de52 (k_heap_alloc wrapper, small heap), free 0x1013de56,
view_data lookup 0x10114268, layout post 0x10148226,
lv_disp_get_scr_act 0x100bbac8, lv_obj_create 0x100bd6ac,
lv_img_create 0x100cccf0, lv_img_set_src 0x100ccd08 (dsc cf=4 → type 0
variable, stored not freed), lv_label_create 0x100cd530,
lv_label_set_text 0x100cdcbc, lv_obj_set_pos 0x10137786,
lv_obj_set_size 0x101377fc, lv_obj_add_flag 0x10136e76 (CLICKABLE=2),
lv_obj_clear_flag 0x10136eda, lv_obj_add_event_cb 0x100bbd90,
lv_obj_invalidate 0x10137ad0, lv_obj_del 0x10138d66,
lv_timer_create 0x100cac88 (cb receives timer ptr), lv_timer_del
0x100cacc8, style bg_opa 0x10138bc4 / bg_color 0x10138ba4,
lv_event getters code 0x10136448 / user_data 0x10136450 / param
0x1013644c (vendor layout: +0 target, +4 current_target, +8 code,
+0xc user_data, +0x10 param=indev),
**lv_indev_get_point 0x10136766** (copies indev+8/+0xc; proven by raw
param dump `[0x180d63c8, 1, x, y, x, y, …]` for taps (300,400)/(60,450);
the +0x28 candidate 0x101367c6 read (0,0)),
os_thread_create 0x1013149e (buf, buf_size, entry, p1, p2, p3, prio,
options, delay; struct = buf, stack = buf+0x118 → k_thread_create
0x10121efc), os_sleep 0x101314e8, lv_tick_get 0x1013be64,
ui_mem_alloc 0x1010e864 / ui_mem_free 0x1010e884 (dispatcher over table
0x10157290, 3 types × 0x1c; type 0 FB pool alloc 0x1010e938/free
0x1010e9c4, type 1 LVGL 128 KiB pool — lv_mem_alloc 0x100ca1bc uses it,
type 2 resource).

## Navigation recipe (App List → Calculator)

Boot `waitframe 40 60`, `wait 2`, `press` (face → App List), `wait 2`,
then 6× (`swipe 205 420 205 120 24 0.08`, `wait 1`) — slow drag, minimal
momentum — `wait 1`, screenshot row, `tap 205 265`, `wait 2–4`.
Calculator (17th of 20) ends highlighted near centre, centre y observed
230–305; tap y=265 hit it in both cases. Fast swipes (default pacing)
landed Calculator at y≈55 or y≈110 and tap misses hit Flashlight —
always screenshot the row before tapping and retry the run if
Calculator is not near the tap point. Side-button `press` from the app
returns to the watch face. Run scripts: `scripts/m2.txt`, `m3.txt`,
`m4.txt` (M1 used fast swipes + tap 205 110; its relaunch attempt hit
Flashlight — navigation miss, superseded by M4 relaunch proof).

## Milestone evidence (all screenshots viewed)

- **M1** `shots/muse-m1/03-m1-shim.png`: light screen, cyan top /
  magenta bottom bars, label "MUSE SHIM M1 / calc hijack OK /
  cmds: 3 8 7". `05-back-face.png`: stock face after press.
- **M2** `shots/muse-m2/03-loader-proof.png`: blue proof screen
  "W1LD LOADER M2 / loader.pkg from FAT / lv_img framebuffer OK /
  x=205 y=300 c=0 n=0" + raw param dump. `04-proof-touch.png` after
  tap (300,400): "x=300 y=400 c=1 n=2", magenta marker at tap point.
  `05-proof-touch2.png` after tap (60,450): "x=60 y=450 c=1 n=4".
  `06-back-face.png`: stock face.
- **M3** `shots/muse-m3/03-muse.png`: Muse UI mid-stream ("The event
  starts at 19:30. Leave by 18:45 to arr…", "Streaming..."), header/
  bubbles/3 prompt buttons matching `prototype/preview.png` layout.
  `04-muse-streamed.png`: complete answer, "Tap a prompt".
  `05-back-face.png`: stock face; UART view 148 created/layout
  inflated/focused/defocused/deleted.
- **M4** `shots/muse-m4/02-muse-initial.png` prompt 1 selected/complete;
  `03-muse-prompt2.png` after tap (205,418): "Give me a channel post
  idea" / "Post the CMF watch hack: Muse UI on a 410x502 canvas,
  16 KiB, no phone app yet." button 2 highlighted;
  `04-muse-prompt3.png` after tap (205,470): Tehran weather answer,
  button 3 highlighted; `05-back-face.png` stock face after press;
  `07-muse-relaunched.png` identical to initial (same sha256) after
  re-navigating; `08-back-face-again.png` face 12:01 AM. UART: two full
  view-148 lifecycles, no "not inflated"; only fault-grep hit is boot
  line "panic=0".

## Verified vs unverified

Verified (emulator): shim hijack + handler contract; FAT12 load of
loader and app from XIP; WP2A/W1LD validation + relocation; lv_img FB
display + timer invalidate; exact touch coordinates; app thread +
Api table (fill_rect/draw_text/present/next_event/millis exercised by
prototype; motor/stubs return -95 by construction, not exercised);
streaming redraws; prompt-tap state changes; side-button exit with
clean stock UI; relaunch with no stale state; loader passes upstream
`validateWp1Loader`.

Unverified: everything physical (install/OTA/flash, rollback, cache
maintenance for relocated code on real hardware, XIP writability,
FB-pool contention with stock UI on device); phone messaging / BLE
(send_msg/recv_msg are -95 stubs); Persian/RTL text (draw_text is
ASCII + `?` fallback); Api.exit() clean teardown (parks + leaks, see
above); pause/resume semantics beyond queueing PAUSE/RESUME (cmd8/cmd7
observed at open; screen-sleep pause not exercised); long-run stability,
memory fragmentation, multiple apps (only W1A00.BIN); Calculator row
rename (skipped, optional); behaviour on any firmware other than
11.0.0.57 (all pinned addresses).

## Next step

Decide the physical-device path separately (rollback evidence + explicit
go, per PLAN.md) — or, staying in emulator, implement send_msg/recv_msg
against a phone-side stub and Persian text rendering. No blocker stops
the emulator proof; it is complete.

Update 2026-12-25: loader send_msg/recv_msg are real (PSRAM mailbox
transport in emulator, BLE-identical frames) and proven end-to-end
against a phone stub. See CHANNEL.md.
