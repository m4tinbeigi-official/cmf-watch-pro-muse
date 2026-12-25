# WP1 loader formats + Api contract — implementation spec

Scope: emulator only, CMF Watch Pro 1st gen (WP1), stock 11.0.0.57, our own
patched stock app + W1LD loader running `prototype/build/muse.wp2app`.
Sources are quoted by path relative to `~/workspace/cmf-watch-pro-muse/`.
Cloned repos were read, not modified.

## 0. The three things that are NOT in any source (design freedom, not blockers)

1. **W1LD prefix entries #2 and #3 (image +24, +28) have no name or signature
   anywhere** in `cmf-watch-utils/emulator/web/wp1-app-storage.mjs`,
   `cmf-watch-utils/emulator/tests/wp1-app-storage.mjs`, or
   `cmf-watch-utils/site/src/content/docs/devices/cmf-watch-pro/apps.md`.
   Only entry #1 (+20) is identified: docs call it the "run offset" and the
   validator requires it to equal the outer WP2A header entry `| 1`.
   Plausible upstream uses (inference only): extra callbacks the patch invokes
   from hooks it owns (stop/teardown, key/back handling, LVGL timer tick), or a
   split view lifecycle (preload/layout/delete). Since we write **both** the
   patch and the loader, we define them ourselves (proposal in §6); the
   validator only requires three odd in-image offsets. This only matters if we
   ever wanted to run upstream's unpublished loader/patch pair, which we don't
   have.
2. **WP1 stock addresses / view-message numbers / heap & FS entry points** are
   not in these sources (WP2 values in §4 are pattern only). They must come
   from RE of the stock `app.bin` (separate workstream). WP1 facts known:
   view table `0x10037198..0x10037be8`, 110 records × 24 B, private view 240,
   App List handler changed, bounded child-count wrappers for stock
   20-element resource arrays (`.../devices/cmf-watch-pro/firmware.md`,
   `apps.md`).
3. **Whether upstream WP1 delivers `BUTTON`/`PAUSE`/`RESUME` events** is not
   stated; `apps.md` only promises touch input, exit by app return, and
   side-button teardown. The prototype assumes WP2 event semantics (§3); a
   loader that delivers BUTTON then force-stops after a grace period, and
   sends PAUSE/RESUME on cover/sleep, satisfies both readings.

Everything else below is exact from source.

---

## 1. W1LD loader package + FAT12 app volume

Source: `cmf-watch-utils/emulator/web/wp1-app-storage.mjs`
(`validateWp1Loader`, `validateWp1App`, `wp1AppVolume`,
`populateWp1AppVolume`, `installWp1Apps`), generic envelope checks in
`cmf-watch-utils/emulator/web/app-storage.mjs` (`validateAppPackage`),
synthetic fixture in `cmf-watch-utils/emulator/tests/wp1-app-storage.mjs`,
volume formatter `empty_app_volume` in
`cmf-watch-utils/src/cmf_watch_utils/emu/prepare.py`, partition layout in
`cmf-watch-utils/emulator/wp1/prepare.py`.

### 1.1 Package shape

A W1LD loader is a normal WP2A envelope (§2) with **kind 1, abi 1,
abi_minor 0**, whose **image starts with a private 32-byte prefix**. Installed
as file `/NOR:/W1LOAD.BIN`; apps as `/NOR:/W1A00.BIN` … `/NOR:/W1A15.BIN`
(16 slots, root directory, 8.3 names) in the `udisk` FAT12 volume.
The patched stock app loads the loader file at view-open time (presumed;
docs: "checked W1LD loader package", separate file so loader updates don't
rebuild the patch). Our patch must implement the same WP2A load+relocate
(§2.3) for the loader that the loader implements for apps.

Generic validator bounds that also apply to the loader
(`validateAppPackage(bytes, 1)`): exact length `64 + image_size +
4*reloc_count` (no trailer), `1 <= image_size <= 131072`,
`entry < image_size`, `reloc_count <= image_size/4`, reserved header bytes
56..63 all zero, header CRC + body CRC valid, reloc offsets strictly
increasing with `offset+4 <= image_size`. Staging
(`cmf-watch-utils/emulator/web/stage-wp1.py`) additionally bounds the loader
file to 96..262208 B (= 64 + 128 KiB image + 128 KiB max reloc table) and
the patched app image to 520..0x1A0000 B. Note the stock app is 1,685,632 B
and its NOR partition (`fw0_sys` at NOR 0x10000) is 0x1A0000 B, so an
appended patch has only **18,304 B** of growth room; in-place patching is
the norm. ACTH checksums must be repaired after patching (header 512 B,
vectors at +0x200, body length at +0x18, complement-of-word-sum at +0x1C,
header checksum at +0x20; see `validateWp1Image` in the same .mjs and
`firmware.md`).

### 1.2 The 32-byte prefix (image offsets; add 64 for package offsets)

All little-endian. Field-by-field from `validateWp1Loader`:

| Img off | Pkg off | Type | Required value | Meaning |
|---|---|---|---|---|
| 0 | 64 | char[4] | `"W1LD"` | magic |
| 4 | 68 | u16 | 1 | prefix/format version |
| 6 | 70 | u16 | 410 | display width |
| 8 | 72 | u16 | 502 | display height |
| 10 | 74 | u16 | 0 | reserved |
| 12 | 76 | u8[8] | `c1 57 51 58 e9 c7 41 df` | stock-app hash tag (below) |
| 20 | 84 | u32 | odd, 33 <= v < image_size | **run entry** (relative, Thumb bit set); must equal `(header.entry \| 1)` |
| 24 | 88 | u32 | odd, 33 <= v < image_size | entry #2, unnamed upstream |
| 28 | 92 | u32 | odd, 33 <= v < image_size | entry #3, unnamed upstream |

Rules and consequences:

- Entries are **relative image offsets with the Thumb bit already set**, so
  the patch calls `load_base + (entry & ~1) | 1`. They must **not** appear
  in the package relocation table (relocation would make them absolute and
  break the relative convention; the validator reads the file form).
- `>= 33` forces code to start after the 32-byte prefix (smallest legal
  target is image offset 32, stored as 33). Entries need not be distinct,
  sorted, or 4-aligned beyond oddness; the validator does not check that
  they point at code. Minimum legal image is therefore 34 B (entry 33 <
  size); upstream's synthetic test loader is 40 B image / 104 B package with
  entries 33/35/37 and header entry 32.
- Header `entry` (package +40) is the run offset with Thumb bit stripped
  (even in every sane build), opposite parity to the prefix copies. The
  check is literally `u32@84 == (u32@40 | 1)`, so an odd header entry would
  also pass for a loader — but not for an app (§2.2).
- **Hash tag identified:** `c1575158e9c741df…` is the first 8 bytes of
  SHA-256 of the stock nested `app.bin` (1,685,632 B), whose full hash
  `c1575158e9c741dffedbf7b4ecdf2372036f0616521d10a5433feb29f8a280f1` is in
  `firmware.md`. `apps.md` calls them "eight stock-application hash bytes".
  The browser validator just compares the constant; presumably the patched
  app does the same to refuse a loader built for another stock build. It is
  **not** a hash of the loader itself and is not covered by any CRC beyond
  the body CRC over the whole image. Our loader must embed exactly these
  bytes; our patch should check them.
- Name/version in the WP2A header are unchecked by the WP1 validator (the
  synthetic fixture is named "Example"). Use something sane (`w1loader`, 1).
- Loader `abi_minor` must be 0 (byte 7); generic check allows <= 3, WP1
  check then requires 0.

### 1.3 Where it lives: NOR partition + FAT12 volume

`installWp1Apps(nor, packages, loader)`:

- NOR must be exactly 32 MiB. Partition table `ACPT` at NOR **0x1000**,
  744 B: magic, u8[2] at +4/+5 (=1,1 from `prepare.py`), u16 table size
  744 at +6, u16 record count at +8, u16 record size 24 at +10, records at
  +16, CRC32 (IEEE) of first 740 B at +740. Record (24 B): `name[8]`,
  u8 kind at +8, u8 fileId at +9, u8 flags at +10, u8 pad, u32 start at
  +12, u32 size at +16, u32 start again at +20.
- The app volume is the unique record with `name="udisk"`, kind 4,
  fileId 40, flags 0, **start exactly 0x1200000**, size a whole number of
  MiB, <= 14 MiB. The hosted fixture uses **4 MiB** (0x1200000..0x1600000).
  This layout is synthetic-fixture only, not a physical flash map.
- Inside the volume, `populateWp1AppVolume` parses the existing FAT12 boot
  sector generically (sector must be 512; sectors/cluster power of two
  <= 128; 1–2 FATs, copies must agree; root entries <= 512; cluster count
  1..4084; FAT big enough). It validates every existing file's cluster
  chain (no cycles/cross-links/broken chains), preserves unrelated files,
  deletes/replaces all root `W1A00..W1A15.BIN` entries, and replaces
  `W1LOAD.BIN` only if a loader argument is given (omitting it preserves an
  existing loader and its clusters). Failure leaves the input unchanged.
- Allocation: records are written **apps first (slot order), loader last**.
  A single cursor scans from cluster 2 upward across all records (never
  restarts), taking the lowest free clusters; chain linked in FAT12,
  end-of-chain `0xFFF`, each cluster zero-filled then payload copied in.
  Directory slots are reused in root-scan order (deleted `0xE5` slots and
  replaced owned slots first, then slots after the first `0x00`), assigned
  in record order. New dir entries: 8.3 name space-padded (`W1A00   BIN`,
  `W1LOAD  BIN`), attr `0x20`, everything else zero (timestamps 0),
  first cluster u16 at +26, size u32 at +28.
- General data offset: `NOR = 0x1200000 + firstData + (cluster-2)*clusterBytes`
  where `firstData = reserved*512 + fats*fatSectors*512 +
  ceil(rootEntries*32/512)*512`, `clusterBytes = sectorsPerCluster*512`.
  A file is contiguous in NOR only if its chain is sequential (true on a
  fresh volume; holes from preserved files can fragment it).

### 1.4 Concrete geometry of the standard fixture (exact offsets)

`empty_app_volume` (used for `--format-writable` and the browser fixture)
formats any size with: sector 512, **sectors/cluster 4 (cluster = 2048 B)**,
reserved 1, **FATs 1**, root entries 512, media 0xF8, **FAT sectors 479**
(fixed, mostly wasted), signature 0xAA55, FAT[0..2] = `F8 FF FF FF…`.
Hence for any volume size:

- Boot sector: volume +0x0 (NOR 0x1200000)
- FAT: volume +0x200, 479*512 = 0x3BE00 B
- Root directory: volume **+0x3C000** (512 entries × 32 B = 0x4000)
- First data cluster (cluster 2): volume **+0x40000** → **NOR 0x1240000**
- Cluster N: NOR `0x1240000 + (N-2)*0x800`
- 4 MiB volume: 1920 clusters. (Quirk: with this formatter, volumes
  >= 9 MiB exceed the installer's FAT12 bound of < 4085 clusters and are
  rejected by `populateWp1AppVolume` despite `wp1AppVolume` allowing up to
  14 MiB. 8 MiB = 3968 clusters is the largest that installs.)

Worked example — fresh 4 MiB volume, `installWp1Apps(nor, [muse.wp2app
2166 B], loader)` (matches the cluster numbers observed in EMULATOR.md):

- `W1A00.BIN` dir entry: first root slot, NOR **0x123C000**, first cluster 2,
  size 2166. Data: bytes 0..2047 at NOR **0x1240000** (cluster 2),
  bytes 2048..2165 at NOR **0x1240800** (cluster 3) — contiguous.
- `W1LOAD.BIN` dir entry: next root slot, NOR 0x123C020, first cluster 4,
  data at NOR **0x1241000** (for a loader <= 2048 B; larger loaders take
  clusters 5, 6, … sequentially).
- In general on a fresh volume, slot *k*'s data starts at cluster
  `2 + sum(ceil(size_i/2048) for i<k)`, loader after all apps.
  Pre-existing stock files in the volume shift root slots and can shift
  clusters; the guest-side loader should just open `/NOR:/W1Axx.BIN` via
  the stock FS and not depend on raw NOR offsets. Raw offsets are for
  host-side debugging/installer work only.

---

## 2. WP2A app envelope

Sources: `cmf-watch-sdk/src/wp2apps/package.py` (pack/parse/relocations),
`cmf-watch-sdk/fw/wp2-core/src/pkg.rs` (on-watch parse/relocate),
`cmf-watch-sdk/fw/wp2-core/src/load.rs` (load sequence),
`cmf-watch-utils/emulator/web/wp1-app-storage.mjs` (`validateWp1App`).

### 2.1 Header: 64 B, `<4sHBB24sIIIIII8s`, all little-endian

| Off | Type | Field | Notes |
|---|---|---|---|
| 0 | char[4] | magic | `"WP2A"` |
| 4 | u16 | abi | must be 1 |
| 6 | u8 | kind | 0 app, 1 loader, 2 shell, 3 wasm (WP1: only 0/1) |
| 7 | u8 | abi_minor | WP1: must be 0 (app and loader) |
| 8 | char[24] | name | 1..23 UTF-8 bytes, NUL-padded; menu display name |
| 32 | u32 | version | free-form (menu may show) |
| 36 | u32 | image_size | bytes of image after header |
| 40 | u32 | entry | image-relative entry offset, **Thumb bit stripped (even)**, `< image_size` |
| 44 | u32 | reloc_count | number of u32 reloc offsets after image |
| 48 | u32 | body_crc | CRC32(image ‖ reloc_table) |
| 52 | u32 | header_crc | CRC32(header[0..52]) |
| 56 | u8[8] | reserved | all zero on WP1 (byte 56 is a model byte on WP2/WP3 loaders: 0=WP2, 2=WP3; WP1 validator requires 0) |

Body: `image[image_size]` then `reloc_table[reloc_count]` of u32 LE offsets.
Total file `64 + image_size + 4*reloc_count` exactly on WP1 (WP2 apps may
append a `WP2W` widget-icon trailer; WP1 rejects any trailer).
CRC32 is the standard IEEE reflected CRC (poly 0xEDB88320, init/xorout
0xFFFFFFFF; zlib.crc32). Note reserved bytes 56..63 are covered by **neither**
CRC — validators check them explicitly; do the same.

### 2.2 WP1 app bounds (`validateWp1App`, on top of generic checks)

- kind 0, abi 1, abi_minor 0, entry even, exact length, CRCs, relocs
  strictly increasing and in-bounds (generic).
- **Code allowance 16 KiB**: `image_size <= 16384`, or with a standard icon
  prefix `image_size <= 27664 + 16384 = 44048`.
- Icon prefix (optional, at image offset 0): `"WP2I"`, u8 version 1,
  u8 cf 5 (LV_IMG_CF_TRUE_COLOR_ALPHA), u16 w=96, u16 h=96, u16 reserved 0,
  u32 pixel_bytes = 96*96*3 = 27648; then 27648 B of RGB565-LE + A8 pixels
  (3 B/px, row-major). Prefix total 27664 B. If the image starts with
  `WP2I` but any field is wrong, reject. With an icon, `entry >= 27664`
  (entry == 27664 legal); the whole image including icon is loaded and
  reloc offsets are image-relative, so icon apps need no special execution
  path — only the menu thumbnail uses the pixels. Docs: larger icon-bearing
  images should come from the stock image-memory allocator, not the small
  system heap.
- No icon ⇒ entry may be 0 (prototype: entry 0, image 1962 B, 35 relocs,
  package 2166 B, name `muse`).
- The on-watch loader should enforce the same bounds (upstream does:
  malformed dimensions/descriptor/checksums/entry rejected, newer minor
  rejected). Menu scan may read only header (+ icon descriptor/pixels).

### 2.3 Relocation semantics (exact)

- Image is linked at address 0 (`app.ld` ORIGIN 0; `.entry`, `.text`,
  `.rodata`, `.data` with `.bss`/COMMON folded into `.data`, so **bss zeros
  are physically in the image**; no zeroing beyond `image_size`, no
  constructors). Built with `--emit-relocs` and `-C target-feature=+no-movt`
  so absolute addresses materialize as literal words.
- The reloc table lists offsets of words holding absolute addresses
  (ELF `R_ARM_ABS32` against non-absolute symbols only; PC-relative types
  and ABS-symbol words are excluded by the packager and must not be
  relocated). Loader action per offset, exactly (`pkg.rs::relocate`):
  `*(u32*)(image + off) = wrapping_add(*(u32*)(image + off), load_base)`.
  Nothing else: no Thumb-bit fixups (function pointers in literals already
  carry the odd bit from link time; adding an even-aligned base preserves
  it — allocate the image at least 8-byte aligned, WP2 uses align 8).
- Offsets must strictly increase; each `off+4 <= image_size`. Alignment of
  `off` is not checked by any validator (in practice 4-aligned).
- **CRC order matters:** body_crc covers the pre-relocation image. WP2
  `load.rs` streams it: read header, parse/check, alloc `image_size`,
  read image, CRC image, then read reloc table in scratch chunks
  (512 B), CRC each chunk and apply relocations chunk-wise, finally
  compare CRC; on any error free the block. Then cache-sync the block
  (WP2: `dsb`, stock PSRAM cache flush/invalidate, `dsb`+`isb`) before
  executing — WP1 equivalent needed if the image lands in cached RAM.
- Same loader code serves kind 0 (apps, <= 16 KiB + icon) and, in the
  patch, kind 1 (W1LD loader, <= 128 KiB, plus prefix checks §1.2).

### 2.4 Entry convention / stack

- Call `(load_base + entry) | 1` as `extern "C" fn(api: *const Api) -> i32`:
  **Api pointer in r0**, exit code returned in r0. AAPCS: args r0–r3 then
  stack (so `fill_rect`/`draw_text` 5th arg is on the stack), SP 8-byte
  aligned at entry, callee-saved regs preserved by the app.
- App runs on its own thread with a loader-provided stack (WP2: 8 KiB stack
  + 0x118 B thread struct in loader bss, lowest preemptible priority 14).
  Give WP1 apps >= 8 KiB; the prototype's frames are tiny but other canvas
  apps may not be. No guard page is promised by the format.
- Returning from entry, or calling `api.exit(code)`, ends the app with that
  code; 0 = clean, nonzero = error (WP2 menu shows `Error <code>`; WP1
  errors should return to menu/clock, §5). `exit` is `-> !`: if it ever
  returned, park the thread (WP2 parks in a sleep loop and lets the UI
  thread tear down; never free the image from the app thread itself).

---

## 3. The Api contract our loader must implement (prototype's assumption)

Source: `prototype/muse-wp1/src/main.rs`, field order cross-checked against
`cmf-watch-sdk/sdk/cmf-wp2-app/src/lib.rs` and
`cmf-watch-sdk/fw/wp2-core/src/events.rs` (identical prefix; a layout test
asserts SDK == core). This is the append-only ABI 1.0 prefix; the prototype
deliberately does not declare 1.1+ fields and stamps package abi_minor 0
because the current SDK crate stamps minor 3 and refuses older tables.

### 3.1 Table layout (`#[repr(C)]`, 4-byte pointers, Thumb fn ptrs)

| Off | Field | Type |
|---|---|---|
| 0 | abi | u16 = 1 |
| 2 | abi_minor | u16 = 0 |
| 4 | width | u16 = 410 |
| 6 | height | u16 = 502 |
| 8 | fill_rect | `fn(x: i16, y: i16, w: u16, h: u16, rgb565: u16)` |
| 12 | draw_text | `fn(x: i16, y: i16, text: *const u8, len: usize, rgb565: u16)` |
| 16 | present | `fn()` |
| 20 | next_event | `fn(event: *mut Event, timeout_ms: u32) -> bool` |
| 24 | motor | `fn(duty_permille: u16, freq_hz: u16) -> i32` |
| 28 | millis | `fn() -> u32` |
| 32 | exit | `fn(code: i32) -> !` |

Prototype checks only `api != NULL && api.abi == 1` (not minor/geometry,
which it hardcodes as 410×502) — set them correctly anyway.
**Recommendation:** allocate the full WP2-shaped table (72 B through
`own_back` at +68: send_msg 36, recv_msg 40, load_data 44, save_data 48,
get_time 52, get_battery 56, screen_on 60, lv_submit 64, own_back 68) with
unsupported stubs, because `apps.md` says unsupported integer-returning ops
return **-95** and requesting back-gesture ownership (`own_back`, a 1.3
field) ends the app with -95 — implying upstream's table extends past the
1.0 prefix with stubs even though packages must declare minor 0. Extra
fields are harmless to minor-0 apps. Table must stay valid and immutable
for the app's whole run; apps may cache the pointer.

### 3.2 Event struct and codes

```c
struct Event { u8 kind; u8 _pad; i16 x; i16 y; i16 delta; } // 8 B
```

| Code | Name | Payload | Prototype use |
|---|---|---|---|
| 1 | TOUCH_DOWN | x 0..409, y 0..501 | tap buttons / answer bubble |
| 2 | TOUCH_UP | x, y | ignored (deliver anyway; WP2 does) |
| 3 | CROWN | delta ±1 | n/a on WP1 (no crown); never send |
| 4 | BUTTON | x=0 (WP2: 1 = back swipe) | **return 0 (exit)** |
| 5 | PAUSE | zero | wait for RESUME/BUTTON, then redraw |
| 6 | RESUME | zero | redraw |
| 7+ | MESSAGE/LV/… | — | never send on WP1 |

Zero `_pad` and unused fields. Queue events FIFO (WP2: 16-entry SPSC ring,
15 usable, push drops when full or while paused; PAUSE clears the queue
then enqueues PAUSE). Touch coordinates are panel pixels, origin top-left.

### 3.3 Function semantics (what the prototype relies on)

- **fill_rect(x, y, w, h, rgb565)**: fill into the drawing (back) buffer,
  clipped to 410×502 including negative x/y and overflow past edges
  (WP2 `gfx.rs` clipping). RGB565 native u16. No return, no present implied.
  Prototype draws a full frame of rects then text, then presents; it also
  relies on drawing being invisible until present only loosely (full
  redraw each frame), but docs promise separate drawing/displayed buffers.
- **draw_text(x, y, ptr, len, rgb565)**: `len` is **bytes**, not
  NUL-terminated, read synchronously (ptr may be app image or stack).
  Legacy font: 8×8 glyphs scaled 2×, **16×16 px cell, advance 16 px/char**,
  (x, y) = top-left of first cell, foreground pixels only (transparent
  background — prototype draws text over its own rects). UTF-8 decoded;
  ASCII 0x20..0x7E and Cyrillic А-я/Ё/ё have glyphs, any other char and
  each invalid byte renders one `?` cell (WP2 `gfx.rs`/`font8x8.rs`;
  Cyrillic on WP1 is assumed from the shared canvas API, not stated in
  `apps.md`). WP2 truncates `len` to 64 bytes and ignores NULL; prototype's
  longest string is 18 B. Clip per-pixel at screen edges. No wrapping, no
  newline handling (a `\n` is just a glyph/`?` cell in WP2; prototype
  pre-wraps lines, line pitch 20–24 px in its layout).
- **present()**: publish the drawing buffer (swap buffers / invalidate the
  dirty region) and wake the UI thread. Called once per frame after all
  drawing. While paused, WP2 keeps the dirty box pending and re-invalidates
  fully on RESUME; prototype redraws on RESUME regardless.
- **next_event(ev, timeout_ms) -> bool**: block the app thread until an
  event is queued (write whole 8 B Event, return true) or timeout (return
  false, Event contents unspecified). `timeout_ms = 0xFFFFFFFF` = wait
  forever; 0 = poll once. Prototype: 60 ms ticks while fake-streaming
  (false = advance 3 chars, redraw), `u32::MAX` when idle/paused. A loader
  that caps MAX and returns false early is tolerated (idle: spurious
  redraw; paused: loop re-waits). WP2 polls the queue with 5 ms sleeps and
  compares elapsed with wrapping subtraction — copy that. Must not busy-spin
  (starves UI/BLE) and must wake promptly on BUTTON/PAUSE.
- **motor(duty, freq) -> i32**: never called by the prototype. WP1:
  vibration unsupported ⇒ return **-95** (docs). (WP2 semantics, for
  reference: duty 0..1000 permille, freq 1..20000 Hz, 0 ok, -1 range,
  -3 paused, -4 cap-locked, 2000 ms continuous cap.)
- **millis() -> u32**: wrapping milliseconds since boot (WP2: stock tick
  counter at 1000 Hz truncated to u32). Never called by the prototype;
  implement anyway, cheap.
- **exit(code) -> !**: end app with code; park thread, UI thread tears
  down (§4.4). Prototype exits by returning 0 on BUTTON instead; both paths
  must work, including exit called from deep in app code.
- Unsupported 1.1+ stubs (if table extended): send/recv/load/save/get_time/
  get_battery/screen_on/lv_submit return -95; `own_back(true)` ends the app
  with -95 per docs (implement as exit(-95); `own_back(false)` presumably
  also -95-end or no-op — docs don't split it; ending on any call is the
  literal reading of "requesting ownership").

Threading rule (from WP2, essential): Api functions run on the **app
thread**; they must not call LVGL/stock UI directly. fill_rect/draw_text
write only framebuffer memory + a dirty-box atomic; present publishes the
box; a UI-thread timer (WP2: 10 ms LVGL timer) flushes to the panel.
next_event blocks only the app thread. millis/exit/motor-stub are trivially
thread-safe.

---

## 4. WP2 reference implementation (pattern to copy, addresses are WP2-only)

Sources: `cmf-watch-sdk/fw/wp2-loader/src/{main,app,ui,display,motor,menu}.rs`,
`cmf-watch-sdk/fw/wp2-core/src/{load,pkg,events,gfx,heap,stock,layout}.rs`,
`cmf-watch-sdk/fw/wp2-stub/src/{view,applist}.rs`,
`cmf-watch-sdk/src/wp2apps/firmware.py`, `docs/stub-hooks.md`.
All addresses below are JX402 WP2 firmware 1.0.0.73 — **do not reuse on WP1**;
the call shapes and sequencing are the reusable part.

### 4.1 Stub: how stock firmware reaches the loader

- Stub code is appended to `app.bin` at a fixed offset past the stock end;
  the ResFbHeap size literals are shrunk by 0x1000 to carve out `StubRam`
  (shared stub↔loader state) at the heap top. A boot `bl` (stock heap-init
  call) is repointed to the stub boot hook, which inits the heap and zeroes
  StubRam. Every other hook is a rewritten `bl`, a function-pointer literal,
  or a descriptor slot, verified against expected stock bytes before patch.
- **View table**: the stock table (24 B records
  `<IIIIHHHH` = name, proc, presenter, ?, id u16, flags 0x102, w, h) is
  copied after the stub, new records appended for the loader view id 0xF0
  (plus per-slot page views), and the stock start/end literals repointed at
  the copy. All stock records remain. WP1 analogue: copy/extend the
  110×24 B table at 0x10037198, add view 240 record (410×502), repoint
  whatever literals bound it; docs confirm upstream kept all stock records.
- **App List entry**: the list style descriptor's layout slot is repointed
  to `wp2_applist_layout`, which calls the stock layout first, then adds a
  "Custom Apps" row (stock-like row: vimg icon + vlabel, CLICKED callback
  → `OPEN_VIEW(0xF0, 0)`); grid style likewise. WP1 upstream: entry in the
  stock **Default** list only, **no grid tile**, plus bounded child-count
  wrappers so stock 20-element resource arrays don't index the appended row
  — that wrapper detail is WP1-specific and important.
- **Loader loading**: the view proc (`wp2_view_proc(view_id, msg, data)`)
  on PRELOAD loads the loader package from NAND (`/NAND:/wp2apps/L.pkg`,
  slot 0xFF) via the §2.3 loader into a RES-heap block, remembers
  block/entry, forwards PRELOAD to `loader_main` at `(block+entry)|1`
  (WP2 loader entry is image offset 0, `.entry` section first, asserted in
  `link.ld`; WP1 loader entry is the W1LD run offset instead). All further
  view messages forward to the loader; on DELETE it forwards, then frees
  the loader block. Load failure ⇒ return -2 (refuse view), menu never
  opens, stock UI unaffected. WP1 patch should mirror this with
  `/NOR:/W1LOAD.BIN` + prefix validation.

### 4.2 Loader view lifecycle (msg numbers are WP2's; verify WP1's)

`loader_main(view_id, msg, data) -> i32` dispatches: PRELOAD=2, LAYOUT=3,
DELETE=4, FOCUS=7, DEFOCUS=8, KEY=0xD, SUSPEND=0x82, WAKE=0x83.

- PRELOAD: allocate framebuffer (466×466×2 B, FB heap type 0, align 0x40),
  call stock `VIEW_LAYOUT(view_id)` to request LAYOUT, return its result
  (<0 frees FB and refuses). WP1 FB is 410×502×2 = 411,640 B (0x647F8) per
  buffer; docs say drawing and displayed buffers are separate ⇒ budget
  2× that (823,280 B) or single-buffer + dirty invalidate as a shortcut.
- LAYOUT: `data` points at view data (`*data` = LVGL display,
  `data[1]` = surface). Get active screen
  (`LV_DISP_GET_SCR_ACT`), create a full-screen clickable `lv_img`
  (`LV_IMG_CREATE`, `LV_IMG_SET_SRC` with descriptor
  `{header = CF_TRUE_COLOR(4) | w<<10 | h<<21, data_size, data = fb}`),
  hide it under the menu, register input callbacks
  (`LV_OBJ_ADD_EVENT_CB` for PRESSED=1, PRESSING=2, RELEASED=8, vendor
  KNOB=0x2D), create a 10 ms `LV_TIMER_CREATE` tick, scan app slots
  (open each package, read header, validate, read icon), build menu rows.
  Row CLICKED ⇒ launch that slot; long-press ⇒ action sheet (skip on WP1).
- Tick (UI thread, 10 ms): pause bookkeeping, flush published dirty box
  (cache-sync FB rows, `LV_OBJ_INVALIDATE_AREA` with inclusive i32 area),
  motor watchdog, check app exited / BUTTON escape due ⇒ teardown (§4.4),
  show menu or pop back.
- Input callback (UI thread): LVGL PRESSED/RELEASED on the canvas image ⇒
  `LV_EVENT_GET_PARAM` = indev, `LV_INDEV_GET_POINT` ⇒ (x, y) ⇒ enqueue
  TOUCH_DOWN/TOUCH_UP. KEY message: `data` = u32 key code, byte +4 =
  handled flag; crown press / back swipe map to BUTTON (x=0/1), crown
  rotation to CROWN delta ±1; in menu, keys stay with stock; in app, mark
  handled and arm the escape timer. WP1: side button is the BUTTON source;
  back swipe presumably also BUTTON/teardown (own_back unsupported).
- FOCUS/DEFOCUS + popup flags + SUSPEND/WAKE drive PAUSE/RESUME: when a
  stock popup covers the app or the view defocuses/sleeps, clear queue,
  enqueue PAUSE once; on uncover, enqueue RESUME and invalidate full frame.
- DELETE: stop app, delete menu objects, delete timer + canvas image,
  free FB. Only then does the stub free the loader block — LVGL must hold
  no pointer into loader/app memory at that point (callbacks, image src,
  label texts, fonts).

### 4.3 App launch

`app::launch(slot)`: load+relocate package (§2.3, RES heap type 2, align 8,
file struct 0x2C B, scratch 0x200 B); clear event queue and exit state;
fill canvas black, publish full-frame dirty; create thread via stock
`OS_THREAD_CREATE(buf, buf_size, app_thread, entry|1 as p1, &API as p2, 0,
prio 14, 0, 0)` where buf = 0x118 B thread struct + 8 KiB stack in loader
bss; `app_thread` transmutes p1 to `fn(*const Api) -> i32`, calls it with
p2, parks with the exit code. Thread-create failure ⇒ free image, error.
Api table is a loader-static with abi 1, minor 3, 466×466 on WP2; WP1:
minor 0, 410×502, stubs per §3.1. Canvas draw calls write the FB directly
(`gfx::Canvas` over `&mut [u16]`, W/H compile-time 466 — WP1 needs
410/502; dirty-box packing in 2-px units still fits u8 fields:
410/2=205, 502/2=251). `draw_text` caps len at 64, NULL-safe.
`present` merges pending dirty box into published box (atomic, Release)
only when not paused. `next_event` polls queue + service announcements,
5 ms `OS_SLEEP`, wrapping timeout compare, `u32::MAX` = forever.
`millis` = stock tick getter (u64 ms) truncated. `exit` parks.
`motor` drives PWM via stock driver vtable with range/pause/cap checks and
a UI-tick watchdog (WP1: stub -95 instead).

Relevant stock call shapes (WP2 addresses in `wp2-core/src/stock.rs`):
heap `UI_MEM_ALIGNED_ALLOC(type, align, size, tag) -> ptr` /
`UI_MEM_FREE(type, ptr)` (types: FB=0, RES=2; WP2 pre-checks free-list fit
before allocating to avoid a stock assert — copy that caution);
FS `FS_OPEN/CLOSE/READ/…` (Zephyr-style, file struct 0x2C B);
thread `OS_THREAD_CREATE`, `OS_SLEEP(ms)`, `K_THREAD_ABORT(thread_buf)`,
`SYS_CLOCK_TICK_GET() -> u64`;
view `VIEW_LAYOUT(id)`, `VIEW_OPEN(id, 0)`, `VIEW_POST_MESSAGE(id,msg,0,0)`;
LVGL `LV_DISP_GET_SCR_ACT`, `LV_IMG_CREATE/SET_SRC`, `LV_OBJ_ADD_FLAG/
CLEAR_FLAG/DEL/INVALIDATE_AREA/ADD_EVENT_CB`, `LV_TIMER_CREATE/DEL`,
`LV_EVENT_GET_CODE/GET_PARAM`, `LV_INDEV_GET_POINT`, `LV_REFR_NOW(disp)`,
`LV_LABEL_CREATE/SET_TEXT` for menu, bitmap-font open for stock fonts;
cache `PSRAM_CACHE_FLUSH_INVALIDATE(addr, len)` after writing code/FB
through a cached mapping. WP1 equivalents must be found by RE; expect the
same Actions/Zephyr/LVGL families with different addresses and possibly
different struct offsets (view data, indev point type, thread struct size).

### 4.4 Exit / teardown ordering (copy exactly)

1. App returns or calls exit ⇒ thread parks, exit code recorded; or BUTTON
   escape fires (WP2: 1000 ms after BUTTON for apps that don't own back;
   own-back apps get 5 s hung detection — WP1 has no own_back, use 1000 ms),
   or view DELETE arrives.
2. UI thread `stop_app`: **abort app thread first** (`K_THREAD_ABORT`) so it
   can never run again, then stop services (motor off, etc.), tear down
   any LVGL objects the app caused, **then** free the app image block.
   Docs for WP1 state the same order: "app thread stopped before its UI,
   stack, image and frame buffers are freed."
3. Show menu again (or pop the view back to app list/clock on error /
   launched-from-list), restore row text after showing `Error <code>` for
   ~2 s on nonzero exit. Relaunch must work repeatedly: all per-app state
   (queue, exit flag, dirty boxes, FB contents) reset at launch; loader
   bss is **not** re-zeroed between view opens unless the block is freed
   and reloaded (WP2 frees loader on DELETE and reloads on PRELOAD, so
   statics start fresh each open; within one open, menu↔app cycles reuse
   loader state deliberately).

Crash handling (WP2 has a fault catcher parking the app with code -1000):
optional for minimal WP1; a faulting app in the emulator is diagnosable
without it. Do not let a hung app trap the user: BUTTON escape covers it.

---

## 5. Upstream WP1 behavior: replicate vs skip

Source: `apps.md` (+ `firmware.md`, `troubleshooting.md`, web README
"Experimental Watch Pro app installation"). Upstream claims emulator-checked
launch/touch/side-button-exit/app-return/repeated launches/reboot with saved
files/empty and full menus/icon and icon-free packages/missing+truncated
loader/bad checksum, errors returning to the stock clock.

**Must replicate (contract / correctness):**

- Layers: patched stock app (Custom Apps view 240, Default-list entry, no
  grid tile, all stock view records kept) → `/NOR:/W1LOAD.BIN` checked
  W1LD loader → 16 slots `/NOR:/W1A00..15.BIN`. Loader updatable without
  rebuilding patch.
- Package bounds §2.2 (kind 0, minor 0, 16 KiB code, optional standard
  96-px icon with entry after prefix, CRCs/entry/dimensions rejected when
  malformed, newer minor rejected, no widget trailers).
- Canvas API 1.0 only: 410×502, rects + legacy 16-px-cell text, separate
  drawing/displayed buffers, touch, elapsed ms, exit by return and
  side-button teardown. Unsupported integer ops return -95; back-gesture
  ownership request ends app with -95. No LVGL batches, app FS, phone
  messaging, audio, vibration, battery, wall clock, widgets.
- Menu: whole rows are tap targets; app name from header; icon ⇒ thumbnail,
  no icon ⇒ initial letter; thumbnail memory released after menu objects
  deleted and before app starts (don't hold 16 icons × 27 KB during app run;
  WP2 keeps menu icons alive under the app — WP1 explicitly does not).
- Lifecycle: app thread stopped before UI/stack/image/frame buffers freed;
  repeated launch/exit/relaunch; empty menu and full 16-slot menu both
  sane; missing/truncated/bad-checksum loader or app ⇒ error path back to
  stock clock/menu, never a deleted view left on the nav stack; saved
  virtual files survive reboot (that's just the FAT volume persisting).
- Menu uses stock fonts + native event dispatch upstream. For minimal
  viable, drawing the menu on our own canvas with legacy text + same touch
  callback is functionally equivalent; stock-font fidelity is cosmetic.
  But whole-row tap targets and readable names are not optional.

**Can skip for minimal viable (not contract):**

- 64-px thumbnails from 96-px icons (show initial letter for all; still
  accept and run icon packages). Add later if menu polish matters.
- Grid-view tile (upstream doesn't have one either), long-press sheets,
  delete-app UI, widgets/pages/face, app ordering, version/size display.
- Crash catcher, AOD/ambient handling, popup-pause fidelity beyond
  PAUSE/RESUME on defocus/sleep, back-swipe drag animation.
- Phone messaging / bitmap streaming (future stage; needs new loader
  service, not in ABI 1.0).
- Exact upstream error texts/timings; any clean return to menu/clock with
  the code visible in logs is enough for emulator work.

---

## 6. Minimal loader feature checklist (build order)

Patch (in stock app, <= ~18 KiB growth, ACTH checksums repaired):

- [ ] Verify stock identity before patching (hash-pinned 11.0.0.57);
      every patch site checks expected stock bytes.
- [ ] View table copy/extension: + view 240 record (410×502), repoint
      bounds; all 110 stock records preserved.
- [ ] App List (Default style) entry row → open view 240; bounded
      child-count wrappers for 20-element stock arrays; no grid tile.
- [ ] View 240 proc: on PRELOAD, open `/NOR:/W1LOAD.BIN`, WP2A-load +
      relocate (kind 1, <= 128 KiB), validate W1LD prefix (§1.2 incl. hash
      tag), call run entry `(base + (prefix[20]&~1))|1` with
      `(view_id, msg, data)`; forward all msgs; on DELETE forward then free
      loader block. Any failure ⇒ refuse view / return to clock, no leak.
      Define prefix entries #2/#3 now even if stubbed — proposal:
      #2 = `stop()` (patch calls on side-button/back teardown paths it
      owns), #3 = `key(code) -> handled` (patch forwards side-button/back
      keys that don't arrive as view msgs). If RE shows all input arrives
      as view msgs, point both at a `bx lr` stub and keep the shape.
- [ ] Shared state block patch↔loader if needed (WP2 StubRam analogue):
      loader block/entry, launch slot, exit/error reporting. Carve from a
      heap reservation or a fixed RAM cell found by RE; zero it at boot.
- [ ] Heap reservation for loader+app+FB allocations if stock heap would
      otherwise exhaust (WP2 shrinks ResFbHeap by StubRam size; WP1 docs
      hint image-memory allocator for large blocks).

Loader (W1LD image: 32 B prefix + code, linked at 0, relocatable):

- [ ] Prefix exactly §1.2; header entry = run-1; entries #2/#3 per patch
      contract; prefix words excluded from reloc table.
- [ ] View dispatch: PRELOAD alloc FB(s); LAYOUT build canvas image +
      input cb + 10 ms tick + menu; FOCUS/DEFOCUS/SUSPEND/WAKE ⇒
      PAUSE/RESUME; KEY ⇒ BUTTON; DELETE ⇒ full teardown. (Msg numbers
      from WP1 RE, not WP2's.)
- [ ] Menu: scan slots 0..15, open `/NOR:/W1A%02d.BIN`, read+validate
      header (bounds §2.2, minor 0), list names (+initial), whole-row tap
      ⇒ launch; empty menu state; error row/text on launch failure.
      Free any icon/thumbnail memory before starting the app.
- [ ] App load: §2.3 streaming load+CRC+relocate, align 8, cache-sync,
      bounds enforced (16 KiB code / 44048 with icon).
- [ ] App thread: >= 8 KiB stack, low priority, entry `(base+entry)|1`,
      r0 = &Api; park on return/exit with code.
- [ ] Api table §3.1 (full 72 B with -95 stubs, own_back ⇒ exit(-95),
      motor ⇒ -95); fill_rect/draw_text clipped into back buffer,
      16-px-cell legacy font (ASCII+Cyrillic, `?` fallback, len cap 64,
      NULL-safe); present publishes/swaps + wakes UI; next_event queue
      with 5 ms poll, wrapping timeout, MAX = forever; millis wrapping u32.
- [ ] Input: touch PRESSED/RELEASED ⇒ TOUCH_DOWN/UP (0..409, 0..501);
      side button (and back swipe if applicable) ⇒ BUTTON queued +
      1000 ms escape force-stop; drop/coalesce sensibly when queue full;
      no events to a paused app except PAUSE/RESUME/BUTTON handling.
- [ ] Teardown §4.4 order; reset all per-app state; menu↔app and
      repeated launches leak-free; nonzero exit ⇒ error shown, back to
      menu/clock; DELETE while app running stops app first.
- [ ] Validation matrix before calling it done: muse.wp2app launch/touch/
      BUTTON-exit/relaunch; icon-bearing app; 16 slots; empty slots;
      truncated app; bad body CRC; abi_minor 1 app rejected; missing
      loader; truncated loader; bad W1LD hash/geometry/entry; app that
      never polls next_event + BUTTON escape; app calling exit(3);
      PAUSE/RESUME redraw; reboot with files installed.

---

## 7. Surprises / contradictions / open questions

1. **Hash tag = SHA-256(stock app.bin)[0..8]** (§1.2) — identified by
   matching `firmware.md`'s full hash; not stated anywhere as an algorithm.
2. **Entry parity flips** between header (even, Thumb stripped) and W1LD
   prefix (odd, Thumb set); app validator rejects odd header entry, loader
   validator would accept it. Packagers must strip for header, set for
   prefix.
3. **own_back -95** implies an Api table longer than the ABI 1.0 prefix
   despite minor-0 packages (§3.1). Providing the full stubbed table is
   the safe superset.
4. **FAT geometry quirks**: formatter's fixed 479-sector FAT + 512 root
   entries put data at volume+0x40000 exactly (nice), but volumes >= 9 MiB
   formatted that way fail the installer's own FAT12 cluster bound;
   partition check allows 14 MiB. Use 4 MiB.
5. **Patch growth budget is tiny** (18,304 B to the 0x1A0000 partition
   cap) — the patch must be a thin shim; everything else lives in the
   loader file. This also explains the 3-entry prefix design pressure:
   the patch needs loader callbacks it can reach without growing.
6. **Docs vs WP2 canvas**: WP1 promises separate drawing/displayed
   buffers and thumbnail memory freed before app start; WP2 canvas uses a
   single FB with dirty-box invalidate and keeps menu icons alive. Follow
   WP1 docs where they differ; single-FB is only a shortcut.
7. **BUTTON/PAUSE/RESUME delivery on WP1 is assumed**, not documented
   (§0.3). Prototype survives either BUTTON semantics; PAUSE absence is
   also fine. Cyrillic glyphs in WP1 canvas text likewise assumed from
   the shared API.
8. **Validator gaps to not inherit**: no name/version check, entries not
   required distinct or pointing at code, reloc offsets may target the
   W1LD prefix or be unaligned, reserved header bytes outside both CRCs.
   Our patch/loader should check at least as much as the browser
   validator, plus name sanity for the menu.
9. **Loader size limits disagree slightly**: generic envelope 128 KiB
   image; staging file bound 262208 B includes max reloc table; browser
   picker caps app files at 88160 B. None binds a sane build.
10. Open (RE workstream): WP1 view-msg numbers and view-data layout,
    LVGL/FS/thread/heap stock addresses and struct sizes, side-button key
    code path, back-swipe path, popup/sleep signals for PAUSE, which heap
    type holds 2×411,640 B frame buffers + 128 KiB loader + 44 KiB app,
    cache-sync requirement for RAM-executed code, and where StubRam-like
    shared state can live.
