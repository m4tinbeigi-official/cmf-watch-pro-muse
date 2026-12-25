# Stock WP1 app.bin reverse-engineering notes (emulator only)

Date: 2026-12-25. Target: `emulator-work/fixtures/app.bin`, 1,685,632 B
(`0x19b880`), sha256 `206717b2…3038` = stock 11.0.0.57 + UI-preview patch.
Mapped at `0x10000000`; file offset = address − `0x10000000` throughout.
No physical watch contact; cloned repos unmodified. Analysis scripts/output:
`reverse/analyze1.py/.txt`, `analyze2.py/.txt`, `thumbdis.py`, `vm.txt`.

## 1. Tooling in this VM

- Present: `llvm-objdump-23` (LLVM 23.1.8, ARM targets), GNU objdump 2.42
  (x86 only — `objdump -i` shows no ARM), `strings`, clang 23, Rust +
  `thumbv7em-none-eabi`, Node.
- Absent: capstone (installed 5.0.7 into `reverse/.venv`, direct pip),
  radare2, Ghidra, arm-none-eabi-objdump/gcc, gdb-multiarch.
- Capstone Thumb/M-class + a BL/literal-xref scanner (`thumbdis.py`:
  6,323 BL targets, 45,939 BL sites, 35,796 PC-relative literal loads in
  `0x200..0x155000`) was sufficient for everything below. Caveat: BL scan is
  pattern-based, so isolated false positives are possible; every claim below
  was spot-checked by disassembly.

## 2. ACTH header, vectors, checksums, preview patch

Header (512 B, only nonzero words): magic `ACTHHTCA`, `+0x08` and `+0x14` =
reset `0x100a491d`, `+0x0c` = `0x62`, `+0x18` declared body length
`0x19b4a0`, `+0x1c` = `0xe2310e3e`, `+0x20` = `0x740910fc`, `+0x24` = `0x200`.
Rest of the 512 B is zero (474-byte zero run at `0x26..0x200`).

Checksum algorithm (verified numerically on this file; source:
`cmf-watch-utils/src/cmf_watch_utils/emu/preview.py:wp1_ui_preview`,
`emulator/web/wp1-app-storage.mjs:validateWp1Image`,
`emulator/wp1/wp1-startup-probe.c` capacity-hook patch):

```
size   = u32[0x18]                                   # body bytes after 512 B header
u32[0x1c] = 0xffffffff - sum32(body[0:size])         # LE u32 word sum, mod 2^32
u32[0x20] = 0; u32[0x20] = 0xffffffff - sum32(header[0:512])
# validators check: sum32(header)==0xffffffff and
#                   (sum32(body)+u32[0x1c]) mod 2^32 == 0xffffffff
```

This file: `sum32(header)=0xffffffff`, `sum32(body)=0x1dcef1c1`,
`+u32[0x1c] = 0xffffffff`. So after any patch: recompute `+0x1c` first, zero
`+0x20`, recompute `+0x20`. If appending code, also grow `+0x18` to cover it
(body must stay multiple of 4, `size ≤ filelen−512`, file ≤ `0x1a0000` per
validator and QEMU kernel loader).

Declared body ends at file `0x19b6a0` (addr `0x1019b6a0`); the file has 480
trailing bytes outside it: ~355 zero bytes, then an embedded SDFS tail
(`sdfs.bin`, `sdfs.txt`, `aaaabbbb11111dd4f3d`, truncated
`ZEPHYR_TOOLCHAIN_VARIANT=gnuarmemb\0ZEPHYR_T` at EOF). No literal pointers
into the trailing region. Keep it; append after EOF (see §6).

Vectors at `+0x200`: SP `0x01002d40`, Reset `0x100a491d`, NMI `0x1013238d`,
HardFault/MemManage/BusFault/UsageFault/DebugMon `0x100a48f1`,
SVCall `0x100a42f1`, PendSV `0x100a4255`, SysTick `0x1012f78d`,
IRQ0–63 all `0x100a4399` (shared Zephyr IRQ entry), then `0xffffffff`
padding `0x340..0x1000` (3,264 B). Reset handler `0x100a491c` memsets a
`0x800`-byte stack area with `0xaa`, sets PSP, calls `0x100a41b4`, then
tail-branches to `0x101230a4` (Zephyr thread init path).

UI-preview patch (the 4 halfwords; source `preview.py:wp1_ui_preview`,
verified present in this fixture, stock bytes in parentheses):
`0x49196: 45e0 (45d1)`, `0x491d0: 2de0 (2dd1)`, `0x4b90a: 00bf (13b1)`,
`0x78002: 07e0 (3fb9)` — conditional branches turned unconditional / NOPed
for launcher-cache navigation. Checksums were rebuilt after patching.

## 3. View table — fully decoded

Table `0x10037198..0x10037be8`, 110 records × 24 B. Record layout (proven by
`view_create` disassembly, §4, not just inferred):

| Offset | Field | Evidence |
|---|---|---|
| `+0x00` | `const char *name` (unaligned OK, e.g. `welcome_view` at `0x1015baa5`) | all 110 point to printable names in `0x1015baa5..0x1016a6d3` |
| `+0x04` | handler Thumb ptr | all odd, range `0x1003cab1..0x10126ddf`, 105 unique (6 `clocksel_subview_*` share `0x10080359`) |
| `+0x08`, `+0x0c` | zero in all 110 records | unused/reserved in ROM image |
| `+0x10` | `u16 view_id` | unique, 1..148; compared as `ldrh [rec+0x10]` in view_create |
| `+0x12` | `u8` sort/priority class: 0 (6 records), 1 (10), 2 (94) | copied to ctx+0x13, created-view list is insertion-sorted by it |
| `+0x13` | `u8` = 1 in all records | — |
| `+0x14` | `u16 width` = 410 | ctx+0xc = width−1 |
| `+0x16` | `u16 height` = 502 (only `test_longview`: 1004) | ctx+0xe = height−1 |

Free ids: everything ≥149 (so private 240 is free), plus gaps
0,2–14,17,19,23–27,32,33,42–46,59–63,78,81,96,118,119,124.
Full 110-row dump in the appendix.

Neighbours matter: immediately before the table is a 10×28 B service table
`0x10037080..0x10037198` (`vendor, logsrv, wewear, ble_fate, wewear_ftp,
bluetooth, media, ui_service, sensor_service, gps_service`; fields: name,
stack ptr — PSRAM `0x18018b70..0x18025b40`, `ui_service` stack SRAM
`0x01002d40` — packed size/prio word, 3 zero words, entry ptr; looked up by
name with strcmp, step `0x1c`, at `0x100cf968`). Immediately after the view
table, `0x10037be8..0x10037c08` is an 8-entry function-pointer init array
(called in a loop at `0x100d86c4`), then another pointer array
`0x10037c08..0x10037c2c`. **The view table cannot be extended in place.**

Only two code references to the table bounds exist in the whole image
(literal scan + movw/movt scan, both exhaustive over aligned words):
literals at file `0x114efc` (=`0x10037198`) and `0x114f00` (=`0x10037be8`),
both loaded by `view_create` (`0x10114cd6/0x10114cd8`). The other two
literals that look similar (`0xcfab4`, `0xd86e8`) are the service-table end /
init-array start. So relocating the table = copy records elsewhere + patch
exactly those two literal words.

Key records:

| View | # | id | handler | note |
|---|---:|---:|---|---|
| `applist_view` | 32 | 18 | `0x10054a71` | App List; layout `0x100543d4`, 20 rows (below) |
| `clock` | 4 | 16 | `0x10049ae5` | prio 2 |
| `main` | 5 | 1 | `0x1004a2c5` | prio 1 |
| `about` | 11 | 56 | `0x1004cb69` | hijack candidate (settings-reachable, presumably) |
| `test_longview` | 34 | 35 | `0x10125b73` | minimal handler, 410×1004; reachability unknown |
| `factory_test_view` | 72 | 109 | `0x1007020d` | full handler; reachability unknown |
| `calc_view` | 103 | 148 | `0x1007fdbd` | hijack candidate (applist row, presumably) |
| `lawinfo`/`lawinfo_com`/`reguinfo`/`userguid` | 17/16/19/30 | 126/146/125/55 | — | little-used, settings-reachable presumably |

App List rows: layout `0x100543d4` iterates exactly 20 entries
(`fp = table+0x50`, 4 B each) of resource IDs at `0x10150288`
(`0xa9f4a1d7, 0xe525b7f7, …`), resolving each against the
`/NOR:A/bt_watch.res` scene; per-row arrays in its 0x52c-byte private struct
stride `0x1c`/`0xc`. This matches upstream's "stock 20-element resource
arrays" warning: a 21st row must not index these arrays. Which resource ID
maps to which view id was **not** decoded (scene file is in res.bin, not
app.bin) — so "calc is an applist row" is plausible, not proven.

## 4. How a view handler is invoked

`view_create` at `0x10114c90` (only caller: ui_service message dispatch
`0x1011407e`; create/delete/focus are otherwise only reached via that
dispatch — no direct BL callers in app code):

```
int view_create(u16 id /*r0*/, void *arg /*r1, stored ctx+0x24*/, int flags /*r2*/)
  id==0 -> -22; already-created -> -2; not in table -> -2 ("view %u not found")
  ctx = malloc(0x30, "view_create")          # 0x1013de52(size, tag)
  ctx+4 = record; ctx+0x12 = flags; ctx+0x13 = record[0x12];
  ctx+0xc/e = w-1/h-1; ctx+0x24 = arg
  gui_init(ctx, flags)                        # 0x10116164; fail -> free, return err
  if (!(flags & 1)) handler(id, 2, ctx+0x1c)  # cmd 2 = preload; nonzero -> teardown+free
  insert ctx into created list sorted by ctx+0x13; log "view %d created (flags=0x%x)"
```

Handler signature (all sites): `int handler(u16 view_id, int cmd, void *arg)`
with `arg = ctx+0x1c` ("view_data") for cmds 2/3/4/5/8; generic dispatch
`0x10114288(id, cmd, arg)` forwards a caller-supplied arg for other cmds and
special-cases 7/8/0x0b. Helper `0x10114268(id) -> ctx+0x1c or NULL` is the
first call in most handlers; private per-view pointer lives at
`view_data+0xc`, LVGL screen object at `view_data+0x0` (test_longview cmd 3
does `obj = f([arg])`). Return 0 = success; negative errno-style
(−2, −12 observed; view_create alloc failure −12, preload failure propagates).

Cmd semantics from applist (`0x10054a70`, TBH switch) + calc + factory +
test_longview + manager call sites:

| cmd | meaning | evidence |
|---:|---|---|
| 2 | preload: load scene resources | applist/calc/factory build stack struct `{view_id, view_data, "/NOR:A/bt_watch.res", "/NOR:A/bt_watch.sty"}` and call `0x10110278(?,0,0,struct)`; scene id = own view id (18/148/109) |
| 3 | create/layout | alloc private struct (`malloc(0x52c,"_applist_view_layout")`), memset, store `view_data+0xc`, build LVGL tree; manager calls it from `0x10114b68` |
| 4 | delete | free private, clear `view_data+0xc`; manager `0x101149d2` |
| 5 | focus/resume-ish | manager `0x101143f2`; applist checks a byte + refreshes rows |
| 6 | no-op in applist (return 0) | TBH case |
| 7, 8 | enter/exit-ish | applist 7: calls `0x10148532(18)` + logs `enter`; 8: `0x10148528()` + `exit(…)` strings in its pool. Manager treats 8 as delete-after (calls handler then `0x10116304` teardown) |
| 0x81, 0x82 | refresh/repaint | calc handles both; applist 0x82 re-runs layout `0x100543d4` |

A minimal handler template exists in-tree: `test_longview`
(`0x10125b72`): cmd 2 → tail-call `0x10148226(0x23)`; cmd 3 → create object
on `[arg]`, set bg colour `0xf800`/border `0x001f`, call
`0x10114f28(0x23, 0x30, 1)` (focus); else return 0. ~30 instructions.

Drawing entry points (inferred from call patterns in applist cmd 3, names
not proven — LVGL `__func__` assert strings exist only for some functions):
`0x100bd6ac()` → new LVGL object (result sized 410×502 by
`0x101377fc(obj,0x19a,0x1f6)` = set_size), `0x10137854(obj,9,0)`,
`0x10136eda(obj,0x2000)` flag clear, `0x100bbd90(obj, cb, event, user)` =
add_event_cb, `0x10138d08(obj,i)` = get_child, `0x10138d26(obj)` =
get_child_cnt, `0x10137786(obj,x,y)` = set_pos, `0x10136448/0x10136450(ev)`
= event code/target, `0x100bbac8(obj)` at layout start (clean/get screen).
`lv_init` assert string xref at `0x100bd64a` anchors the LVGL core region
`0x100bb000..0x1013xxxx`. No direct framebuffer address was identified;
stock FBs are PSRAM-allocated (display code + `uimem dump … 0-FB, 1-LVGL,
2-RES` shell string at `0x101706a3`). Canvas-over-LVGL-objects is the
evidence-backed route; raw FB blitting is not.

Other useful stock services (addresses proven by call sites):
malloc `0x1013de52(size, tag)` → `0x100d02e4`; free `0x1013de56(ptr)`
(NULL-safe) → `0x100d031c`; memset `0x10132722`; log `0x100d7d60`
(4,612 call sites, packed level/file/line in r0, fmt in r1);
view_data lookup `0x10114268(id)`; view event dispatch `0x10114288`;
focus `0x10114f28(id, ?, ?)`; `0x10125a2c/0x10125a43/0x10125a55` font/style
getters used by applist rows (literal pool `0x54db0..0x54db8`).

## 5. Memory map (emulator model) and NOR XIP

From `cmf-watch-utils/emulator/wp1/wp1-startup-probe.c:wp1_probe_init`
(machine `wp1-startup-probe`, Cortex-M4, VTOR `0x10000200`):

| Region | Guest addr | Size | Notes |
|---|---|---|---|
| ROM (probe-rom.bin via `-L`) | `0x00000000` | 64 KiB | compatibility ROM, not a dump |
| SRAM | `0x01000000` | `0x1b800` | SP `0x01002d40` inside; validator requires SP in this range |
| DSP ext / heap SRAM / sensor | `0x01040000` / `0x01068000` / `0x01070000..0x0107a520` | `0x28000`/`0x4000`/… | comments cite stock init code clearing these |
| DSP DTCM/PTCM, BT table | `0x01100000`/`0x01140000`/`0x01200000` | `0x18000`/`0x4000`/`0x7038` | |
| **NOR XIP** | **`0x10000000`** | `0x1ff0000` | alias of NOR backing **+0x10000** |
| NOR uncached alias | `0x14000000` | `0x1ff0000` | same +0x10000 offset |
| PSRAM | `0x18000000` | 8 MiB | "provisional"; uncached alias `0x1c000000` |
| NOR backing (host RAM) | `0x20000000` | 32 MiB+4 KiB | also SPI-flash model source |
| MMIO | `0x40000000` | 1 MiB | |

Loading: `-bios nor.bin` must be exactly 32 MiB (`machine->firmware`);
`-kernel app.bin` (≤ `0x1a0000`, ≥ `0x208`) is memcpy'd over NOR offset
`0x10000`. So **NOR offset X (≥0x10000) is guest-readable at
`0x10000000 + (X − 0x10000)`**. The synthetic app volume at NOR `0x1200000`
(4 MiB, `prepare.py` `udisk` partition; `wp1-app-storage.mjs` requires
start `0x1200000`) is therefore at guest **`0x111f0000`** (uncached
`0x151f0000`), *not* `0x11200000`. Verified in fixture: `nor.bin+0x1200000`
starts with a FAT boot sector (`MSDOS5.0`). The XIP alias is RAM-backed and
not marked readonly in the QEMU model, so in-emulator it is readable (and
technically writable/executable); physical XIP behaviour is unverified —
the partition layout itself is synthetic (prepare.py header).

RAM usage evidence: PSRAM literals span `0x18000000..0x187fe000` (5,803
words; only 116 ≥ `0x18100000`, mostly framebuffer-sized reservations);
device-table data/state at `0x1800c594..0x1802d05c`, service stacks
`0x18018b70..0x18025b40+`. SRAM literals `0x01000000..0x0107f241`. No
proven free RAM region — use stock malloc (`0x1013de52`) for loader/app
image + stack, as upstream docs describe (image-memory allocator). Two
410×502×2 B framebuffers = 411,640 B are presumably inside the PSRAM heap.

## 6. Code caves / append space

- **Append (recommended):** file `0x19b880` (addr `0x1019b880`) up to the
  `0x1a0000` partition/kernel limit = **18,304 B** free. Nothing references
  it; ACTH body length + both checksums are recomputable (§2); QEMU hook
  patch only requires `0xb40da ≤ body ≤ 0x1a0000−512`. A relocated view
  table (111×24 = 2,664 B) + handler + loader stub fits easily.
- `0xe000..0x20000` 0xFF run (73,728 B) is **not** a safe cave: 173 literal
  pointers into it (e.g. `0x1000f888`, `0x1001f240`) from the sensor-algo
  library at `0x10001000..0x1000cf94` (VC9202/SpO2 strings, version
  `spo2_v_1_5_1_vp60a2_b_v2` at `0xcf7c`) and from main code
  (`0x24074…`). It is a hole for separately-loaded algo code/data.
- Zero runs: `0xcf94..0xe000` (4,204 B, algo BSS-like, 1 pointer in),
  `0x14cc0c..0x14e4e8` (~6.3 KiB in device/config-table region, pointers
  in), `0x36c4e..0x37000` (946 B before service table, 1 pointer in at
  `0x10036cfc`), `0x196c62..0x197464` (2,050 B, no pointers in — inside
  string/rodata area, nature unproven), `0x340..0x1000` 0xFF (vector
  padding — overwriting risks IRQ-vector assumptions). None is as clean as
  appending; all would need a runtime-write audit first.
- Trailing 480 B (§2) is referenced by nothing but contains the SDFS tail;
  extending the declared body over it without moving it is exactly what a
  rebuild does — safer to append after it and extend body over both.

## 7. Strings survey (selected, file offset = addr−0x10000000)

23,146 printable strings ≥4 B. Assert/`__func__` strings are the main
symbol source; most Zephyr `k_*` names are absent (only
`Zephyr version %d.%d.%d` `0x16f5a6`, `sys_clock` `0x17164c`, fatal/boot
banners `0x18ba67/0x18be43`, toolchain paths). No `f_open/f_read` (FatFs
direct API not named); filesystem is Zephyr FS + Actions SDFS:
`/NOR:` `0x16573d`, `/NOR:/` `0x165743` (14 literal xrefs, e.g. OTA code
`0x10091402`), `/NAND:/` `0x165735`, `/SD:/` `0x165728`,
`/NOR:A/bt_watch.res` `0x15be1b`, `.sty` `0x15be2f`, language files
`/NOR:A/bt_watch.*` `0x169cba…`, fonts `/NOR:A/font32.font` `0x15b604` etc.
(14/18/20/26/28/30/32/36/38/40/48/60/64/100/144 sizes, A/B/C/K partitions),
`sdfs mount fail` `0x170ac6`, `nor_disk_init,size=0x%x, off=0x%x`
`0x17098f` (xref `0x1009928a`), `fs_opendir %s failed` `0x17c375`
(xrefs `0x100d0af4/0x100d1050` — Zephyr fs wrappers live ~`0x100d0xxx`),
FatFs `EXFAT/FAT32/FAT` signatures `0x179cd2…`. Whether the FAT udisk
mounts at `/NOR:/` root in stock code is **not proven** by strings alone;
upstream loader docs use `/NOR:/W1LOAD.BIN`. Direct XIP FAT12 parsing at
`0x111f0000` avoids this unknown entirely in the emulator.

LVGL: `lvgl_virtual_display_create` `0x1581f0` (xrefs `0x1011a478/49a`),
`lv_init` `0x17a1ea`, `lv_label_set_text` `0x17bd88`, full LVGL source paths
`WEST_TOPDIR/thirdparty/lib/gui/lvgl/src/…` `0x179e08…` (core/draw/font/hal
— LVGL 8-style layout), `lvgl_bitmap_font_open` `0x15843c`,
`bitmap_font_init` `0x1580a4`. Display: panels `sh8601z1` `0x1712a7` and
`icna3310` `0x1714c4`, `lcdc_acts` `0x171369`, touch `chsc1716`
`0x177cdd`, `cst820` `0x177e08`. View/launcher: `view_uisrv` `0x1573c0`,
`view_create` `0x1577c8`, `view_manager_init` `0x1577d4`,
`invalid view %u to create` `0x1574f8`, `launcher` `0x15b4e3`,
`default_app: %s` `0x15b69e`, `watch_applist` `0x15b64b`,
`WEST_TOPDIR/application/bt_watch/src/launcher/applist/applist_view.c`
`0x166da1` (per-view `.c` paths throughout `0x166xxx–0x16axxx`).
Shell: Zephyr shell on UART (`shell.shell_uart` `0x16fc4f`, help strings
`0x16fb65…`, memory dump `mdw/mdh/mdb` `0x170512…`, `uimem dump` above) —
a possible debug hook, but command table not located. AT strings are
Bluetooth HFP (`AT+CLCC` `0x18272e`…), not a modem/host channel.
Factory: `factory_test_view` `0x16933b`, `aging.act` `0x16c5a3`,
`fate_cmd_*` BLE factory commands `0x16dc9f…`.

## 8. Recommendation (ranked, for a minimal loader launch)

1. **(b) Hijack an existing reachable view's handler — simplest proof.**
   One 4-byte change: e.g. record 103 (`calc_view`, file `0x37b40+4`) or
   record 11 (`about`, `0x372a0+4`) handler → appended code at
   `0x1019b880+`. Handler contract is fully known (§4): return 0 on cmd 2
   (skip scene preload), on cmd 3 build a minimal LVGL screen / run the
   loader, cmd 4 free. No table relocation, no applist array-bounds risk,
   no new row. Cost: that stock view is gone in the emulator build, and
   reachability of the chosen row from the applist/settings UI still needs
   one emulator click-through to confirm (resource-ID→view mapping
   undecoded). `test_longview`/`factory_test_view` are more "free" but
   their UI reachability is unknown, so they are worse first choices
   unless a trigger is found.
2. **(a) Add private view 240 — the real menu entry, still very feasible.**
   Append relocated table (110 stock records + view 240 record:
   name ptr to appended string, handler in appended code, id 240,
   prio 2, flag 1, 410×502) and patch the two literals at file
   `0x114efc/0x114f00`. Then wrap the applist handler (record 32 handler →
   appended wrapper): forward all cmds to `0x10054a71`, and after cmd 3
   layout append one extra LVGL row (own objects, never indexing the
   20-element arrays at private-struct strides `0x1c/0xc`) whose click
   creates view 240. Open sub-problem: the click→create path — stock code
   goes through ui_service messages (dispatch `0x1011407e` is view_create's
   only caller); either find the message-send API or call
   `view_create(240,…)` + layout/focus directly from the click callback
   (same UI thread, plausible but unproven). This is presumably what
   upstream did ("changes the App List handler and adds private view 240",
   "bounded child-count wrappers").
3. **(c) Hook elsewhere — worst.** Init-array (`0x10037be8`) or service-entry
   hooks run at boot with no UI entry point and risk breaking
   launcher-cache init; shell-command hooks need the unlocated command
   table and a UART the browser bridge may not expose. Only useful as a
   debug trigger, not a launch path.

Loader execution sketch (evidence-backed pieces): read package either via
Zephyr FS (`/NOR:/W1LOAD.BIN`, mount unproven) or by parsing FAT12 directly
from XIP `0x111f0000` (proven readable in emulator model); allocate image
+ stack via stock malloc `0x1013de52`; relocate per WP2A table; call Thumb
entry with an Api table whose canvas calls wrap the LVGL object functions
in §4 (rect = sized/coloured obj, text = label + stock bitmap font);
touch via LVGL event callbacks on the view's screen object; exit = handler
cmd 4 / view delete path. App must not outlive the view: free image/stack
in cmd 4 after stopping any app thread (thread creation API not yet
identified — running the app synchronously inside cmd 3 / event callbacks
avoids it for a first proof).

## 9. What remains unknown

- Resource-ID → view-id mapping for the 20 applist rows (needs res.bin
  scene parse or emulator click-through); hence which hijack target is
  certainly reachable, and how stock rows trigger view creation
  (ui_service message format / send API address).
- Exact identities/signatures of LVGL helpers in §4 (inferred from call
  patterns), font-open API for canvas text, and any direct framebuffer
  address/format for pixel blitting.
- Zephyr thread/timer creation entry points (no `k_thread_*` strings);
  whether a loader-spawned thread is safe vs synchronous execution.
- Whether stock FS mounts the FAT udisk at `/NOR:/` (vs SDFS partitions
  A/B/C/K only) — decides fs_open vs raw XIP FAT parsing.
- Runtime writers to the zero/0xFF runs in §6 (append space avoids this).
- Everything physical: XIP mapping, partition layout, OTA acceptance of a
  grown body, and rollback are emulator-model facts only.

## Appendix: view table dump (110 records)

| # | id | name | handler | prio(+0x12) | flags(+0x13) | w×h |
|---:|---:|---|---|---:|---:|---|
| 0 | 47 | welcome_view | 0x10040e91 | 0 | 1 | 410×502 |
| 1 | 15 | ota_view | 0x10046679 | 0 | 1 | 410×502 |
| 2 | 114 | ota_success_view | 0x10046879 | 0 | 1 | 410×502 |
| 3 | 115 | ota_fail_view_ | 0x10046e3d | 0 | 1 | 410×502 |
| 4 | 16 | clock | 0x10049ae5 | 2 | 1 | 410×502 |
| 5 | 1 | main | 0x1004a2c5 | 1 | 1 | 410×502 |
| 6 | 48 | findphone | 0x1004ac09 | 1 | 1 | 410×502 |
| 7 | 29 | power_restart_view | 0x1004b2a9 | 2 | 1 | 410×502 |
| 8 | 28 | power_view | 0x1004b625 | 2 | 1 | 410×502 |
| 9 | 30 | poweroff_view | 0x1004badd | 2 | 1 | 410×502 |
| 10 | 120 | common_warn | 0x1004be85 | 2 | 1 | 410×502 |
| 11 | 56 | about | 0x1004cb69 | 2 | 1 | 410×502 |
| 12 | 139 | band_poweron_view | 0x1004ced5 | 2 | 1 | 410×502 |
| 13 | 123 | band | 0x1004d0e9 | 2 | 1 | 410×502 |
| 14 | 129 | desktop_style | 0x1004d2d1 | 2 | 1 | 410×502 |
| 15 | 50 | watch_dislist | 0x1004d805 | 2 | 1 | 410×502 |
| 16 | 146 | lawinfo_com | 0x1004dbc1 | 2 | 1 | 410×502 |
| 17 | 126 | lawinfo | 0x1004df09 | 2 | 1 | 410×502 |
| 18 | 65 | disturb | 0x1004e65d | 2 | 1 | 410×502 |
| 19 | 125 | reguinfo | 0x1004ea8d | 2 | 1 | 410×502 |
| 20 | 143 | set_light_time_list | 0x1004ee15 | 1 | 1 | 410×502 |
| 21 | 51 | setbrg | 0x1004f3d1 | 2 | 1 | 410×502 |
| 22 | 53 | setlight | 0x1004f841 | 2 | 1 | 410×502 |
| 23 | 49 | watch_setlist | 0x1004fcad | 2 | 1 | 410×502 |
| 24 | 52 | setscreen | 0x10050239 | 2 | 1 | 410×502 |
| 25 | 64 | setvib | 0x10050901 | 2 | 1 | 410×502 |
| 26 | 58 | setvol | 0x10050ced | 2 | 1 | 410×502 |
| 27 | 66 | starttime | 0x10051471 | 2 | 1 | 410×502 |
| 28 | 67 | stoptime | 0x10051c2d | 2 | 1 | 410×502 |
| 29 | 54 | sysmenulist | 0x100522d5 | 2 | 1 | 410×502 |
| 30 | 55 | userguid | 0x100527c1 | 2 | 1 | 410×502 |
| 31 | 57 | vollist | 0x100529d1 | 2 | 1 | 410×502 |
| 32 | 18 | applist_view | 0x10054a71 | 2 | 1 | 410×502 |
| 33 | 22 | compass | 0x10054fb9 | 2 | 1 | 410×502 |
| 34 | 35 | test_longview | 0x10125b73 | 2 | 1 | 410×1004 |
| 35 | 31 | stopwatch_view | 0x100556c9 | 2 | 1 | 410×502 |
| 36 | 73 | timer_customize_view | 0x10055ffd | 2 | 1 | 410×502 |
| 37 | 72 | timer_home_view | 0x100566e5 | 2 | 1 | 410×502 |
| 38 | 74 | timer_running_view | 0x10057235 | 2 | 1 | 410×502 |
| 39 | 93 | guid_view | 0x1003cab1 | 2 | 1 | 410×502 |
| 40 | 91 | bloodoxygen | 0x10057da1 | 2 | 1 | 410×502 |
| 41 | 95 | measure_view | 0x100583ed | 2 | 1 | 410×502 |
| 42 | 92 | blood_oxygen_note_view | 0x100587f5 | 2 | 1 | 410×502 |
| 43 | 94 | war_view | 0x10058d1d | 2 | 1 | 410×502 |
| 44 | 76 | sport1_view | 0x1005a049 | 2 | 1 | 410×502 |
| 45 | 77 | sport2_view | 0x1005a855 | 2 | 1 | 410×502 |
| 46 | 79 | sport4_view | 0x1005adb5 | 2 | 1 | 410×502 |
| 47 | 80 | sport_calu_view | 0x1005b241 | 2 | 1 | 410×502 |
| 48 | 83 | sport_prepartion_view | 0x1005c509 | 2 | 1 | 410×502 |
| 49 | 140 | sport_prompt_sel_view | 0x1005c9a5 | 2 | 1 | 410×502 |
| 50 | 85 | sport_record_view | 0x1005cbf1 | 2 | 1 | 410×502 |
| 51 | 84 | sport_report_view | 0x1005dd05 | 2 | 1 | 410×502 |
| 52 | 90 | sport_setcalu_view | 0x1005e221 | 2 | 1 | 410×502 |
| 53 | 88 | sport_setdistance_view | 0x1005e6e5 | 2 | 1 | 410×502 |
| 54 | 87 | sport_setlist_object_view | 0x1005ed21 | 2 | 1 | 410×502 |
| 55 | 89 | sport_settime_view | 0x1005f0a9 | 2 | 1 | 410×502 |
| 56 | 86 | sport_unrecorded | 0x1005f501 | 2 | 1 | 410×502 |
| 57 | 82 | sportlist_view | 0x10126ddf | 2 | 1 | 410×502 |
| 58 | 102 | act_hours_note_view | 0x10060249 | 2 | 1 | 410×502 |
| 59 | 101 | act_strenght_note_view | 0x10060591 | 2 | 1 | 410×502 |
| 60 | 98 | appactivity_record_steps | 0x100609d5 | 2 | 1 | 410×502 |
| 61 | 99 | appactivity_record_strenght | 0x100611ad | 2 | 1 | 410×502 |
| 62 | 75 | activity_record | 0x100619d9 | 2 | 1 | 410×502 |
| 63 | 100 | appactivity_record_hour | 0x100621bd | 2 | 1 | 410×502 |
| 64 | 97 | appactivity_record_one | 0x10062955 | 2 | 1 | 410×502 |
| 65 | 103 | appweather_view | 0x10062e81 | 2 | 1 | 410×502 |
| 66 | 69 | weather_main_view | 0x1006315d | 2 | 1 | 410×502 |
| 67 | 68 | weather_view | 0x1006314d | 2 | 1 | 410×502 |
| 68 | 107 | alarm_clock_edit_repeat_view | 0x1003ce89 | 2 | 1 | 410×502 |
| 69 | 106 | alarm_clock_edit_time_view | 0x1006423d | 2 | 1 | 410×502 |
| 70 | 105 | alarm_clock_edit_view | 0x10064a89 | 2 | 1 | 410×502 |
| 71 | 104 | alarm_clock_view | 0x10065289 | 2 | 1 | 410×502 |
| 72 | 109 | factory_test_view | 0x1007020d | 2 | 1 | 410×502 |
| 73 | 112 | heart_note_view | 0x10071705 | 2 | 1 | 410×502 |
| 74 | 111 | heart_report_view | 0x10071a45 | 2 | 1 | 410×502 |
| 75 | 20 | heart_view | 0x10071d7d | 2 | 1 | 410×502 |
| 76 | 108 | flash_light | 0x100724e1 | 2 | 1 | 410×502 |
| 77 | 110 | photograph | 0x10072c29 | 2 | 1 | 410×502 |
| 78 | 113 | music_main | 0x1007373d | 2 | 1 | 410×502 |
| 79 | 116 | contacts | 0x100743e5 | 1 | 1 | 410×502 |
| 80 | 117 | callrecords | 0x10075225 | 1 | 1 | 410×502 |
| 81 | 71 | appsleep_view | 0x100755e9 | 2 | 1 | 410×502 |
| 82 | 70 | sleep_view | 0x10075ead | 2 | 1 | 410×502 |
| 83 | 144 | pressure_detecting_view | 0x10076341 | 2 | 1 | 410×502 |
| 84 | 147 | pressure_note_view | 0x10076801 | 2 | 1 | 410×502 |
| 85 | 122 | PRESS_RATIO | 0x10076b6d | 2 | 1 | 410×502 |
| 86 | 121 | PRESSURE | 0x1007718d | 2 | 1 | 410×502 |
| 87 | 145 | pressure_war_view | 0x10077d51 | 2 | 1 | 410×502 |
| 88 | 21 | messagelist_view | 0x100787c5 | 1 | 1 | 410×502 |
| 89 | 128 | call_dial | 0x100790b5 | 1 | 1 | 410×502 |
| 90 | 127 | call_tag | 0x10079ac1 | 1 | 1 | 410×502 |
| 91 | 130 | lang_select_view | 0x10079e65 | 2 | 1 | 410×502 |
| 92 | 131 | power_saving | 0x1007a6f1 | 2 | 1 | 410×502 |
| 93 | 133 | aod_onoff | 0x1007b0e1 | 2 | 1 | 410×502 |
| 94 | 141 | aod_sel_clock | 0x1007b489 | 0 | 1 | 410×502 |
| 95 | 132 | aod_set | 0x1007b969 | 2 | 1 | 410×502 |
| 96 | 135 | aod_start_time | 0x1007c029 | 2 | 1 | 410×502 |
| 97 | 136 | aod_stop_time | 0x1007c8e1 | 2 | 1 | 410×502 |
| 98 | 134 | aod_time_set | 0x1007cfd5 | 2 | 1 | 410×502 |
| 99 | 137 | breath_train | 0x1007d771 | 1 | 1 | 410×502 |
| 100 | 142 | voice_assistant | 0x1007e641 | 1 | 1 | 410×502 |
| 101 | 34 | aod_clock | 0x1007f171 | 0 | 1 | 410×502 |
| 102 | 138 | pair_prompt_view | 0x1007f5dd | 2 | 1 | 410×502 |
| 103 | 148 | calc_view | 0x1007fdbd | 2 | 1 | 410×502 |
| 104 | 41 | clocksel_subview_5 | 0x10080359 | 2 | 1 | 410×502 |
| 105 | 40 | clocksel_subview_4 | 0x10080359 | 2 | 1 | 410×502 |
| 106 | 39 | clocksel_subview_3 | 0x10080359 | 2 | 1 | 410×502 |
| 107 | 38 | clocksel_subview_2 | 0x10080359 | 2 | 1 | 410×502 |
| 108 | 37 | clocksel_subview_1 | 0x10080359 | 2 | 1 | 410×502 |
| 109 | 36 | clocksel_subview_0 | 0x10080359 | 2 | 1 | 410×502 |
