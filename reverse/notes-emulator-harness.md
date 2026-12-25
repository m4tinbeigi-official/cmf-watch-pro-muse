# WP1 emulator patch-test harness — notes

Date: 2026-12-25. Emulator only; no physical watch contact. Cloned repos
untouched (`git status` clean in both), fixtures unmodified (sha256 still
`206717b2…3038` app.bin, `c673d64c…93c7` nor.bin). All screenshots below were
viewed before being described. Machine source references:
`cmf-watch-utils/emulator/wp1/wp1-startup-probe.c` + `wp1-web-bridge.h`
(read-only), cross-checked against live `info mtree`.

## TL;DR — the loop works

```sh
cd ~/workspace/cmf-watch-pro-muse/reverse
./run-wp1.sh --out shots/default-run          # stock: face -> press -> App List, ~9 s
python3 make-patch-proof.py                   # build patched app/nor proof images
./run-wp1.py --app app-patched.bin --nor nor-patched.bin \
    --out shots/patch-proof \
    --step 'waitframe 40 60' --step 'wait 2' --step 'shot 01-face' \
    --step 'press' --step 'wait 2' --step 'shot 02-applist-patched'
# -> shots/patch-proof/02-applist-patched.png shows first App List row
#    "MuseTest" (was "Exercise"); uart0.log has "PATCHED_app: launcher"
```

Patching `app.bin` alone is sufficient for app code (QEMU overwrites the NOR
app region with it at startup); patching NOR resources also works but SDFS
checksums must be rebuilt or boot stalls at the logo (details §5).

## 1. How -bios / -kernel / -L interact (wp1_probe_init)

- `-bios nor.bin` must be **exactly 32 MiB** (`0x2000000`) or QEMU exits
  ("Cannot load exact-size synthetic NOR fixture"). Copied into the NOR
  backing RAM region; the file itself is never written.
- `-kernel app.bin` must be `0x208..0x1a0000` bytes. If present it is
  `memcpy`'d over **NOR backing + 0x10000**, i.e. it replaces the `fw0_sys`
  partition wholesale. So the app embedded in nor.bin is irrelevant when
  `-kernel` is given — verified: stock nor + patched app boots patched
  (`shots/app-only/`, UART `PATCHED_app: launcher`, App List still shows
  stock "Exercise").
- `-L <dir>` must contain `probe-rom.bin`, **exactly 64 KiB**, loaded at
  guest `0x00000000` (compatibility ROM). run-wp1.py symlinks it into the
  output dir.
- CPU: Cortex-M4, 64 IRQs, `init-nsvtor = 0x10000200`. The guest executes
  **XIP from the NOR backing RAM** through the alias at `0x10000000`
  (app file offset *N* = guest `0x10000000+N`); there is no load-to-RAM copy
  by QEMU (the guest copies its own data/BSS to SRAM/PSRAM). NOR backing is
  plain RAM in the emulator, so guest SPI-flash program/erase writes land in
  it and persist for the process lifetime only; use bridge `snapshot` (§3)
  to dump it. Reset does **not** reload the initial app over guest writes.
- **QEMU auto-patch (important):** at init, if probe-rom word @0x68b0 is a
  Thumb hook in ROM and app bytes @0xb40d0 match the stock battery-capacity
  entry, QEMU overwrites app+0xb40d0 with `ldr pc,[pc,#0]` + hook address
  (capacity trampoline into ROM) and **recomputes both ACTH checksums in
  RAM**. Consequence: a stale-checksum app.bin still boots in this emulator
  (§5), and in-RAM header bytes differ from the file (seen via gdb:
  checksums `dcbbd82c…` vs file `e2310e3e 740910fc`). If a patch touches
  0xb40d0..0xb40d9 the trampoline (and auto-checksum) silently won't apply.

### Memory map (source + live `info mtree` agree)

| Guest range | Size | What |
|---|---|---|
| `0x00000000` | 64 KiB | probe-rom.bin (compatibility ROM) |
| `0x01000000` | 0x1b800 | startup SRAM (initial SP 0x01002d40) |
| `0x01040000` | 0x28000 | DSP external |
| `0x01068000` | 0x4000 | heap SRAM (BT/DSP mailboxes) |
| `0x0106c000` | 0x4000 | DSP shared tail |
| `0x01070000` | 0x1d04 | sensor work |
| `0x01075000` | 0x5520 | sensor SRAM |
| `0x01100000` | 0x18000 | DSP DTCM |
| `0x01140000` | 0x4000 | DSP PTCM |
| `0x01200000` | 0x7038 | BT table |
| `0x10000000` | 0x1ff0000 | **XIP alias of NOR+0x10000** (app at 0x10000000, vectors 0x10000200) |
| `0x14000000` | 0x1ff0000 | NOR uncached alias (same backing) |
| `0x18000000` | 8 MiB | PSRAM |
| `0x1c000000` | 8 MiB | PSRAM uncached alias |
| `0x20000000` | 0x2001000 | NOR backing direct (NOR offset *N* = 0x20000000+N; +0x2000000 = SPI status byte) |
| `0x23000000` | 410·502·4 | debug framebuffer (pre-panel pixels, u32) |
| `0x23100000` | 410·502·4 | debug visible panel (post blanking/brightness) |
| `0x40000000` | 1 MiB | SoC registers (custom MMIO model) |
| `0x40038000` | 0x14 | UART0 console (overlap, prio 1) |
| `0x40050420` | 16 | USB PHY (disconnected) |
| `0xe0000000` | — | NVIC/SysTick |

NOR offset → XIP guest address (offset ≥ 0x10000): `0x10000000 + (off - 0x10000)`.

### Synthetic NOR partitions (ACPT table @ NOR 0x1000; from wp1/prepare.py)

`fw0_para` 0x1000/0x1000 · `fw0_sys` (app) 0x10000/0x1a0000 ·
`fw0_sdfs` 0x1b0000/0x8000 · `nvram_fa` 0x1b8000,0x1b9000 · `nvram_us`
0x1bb000 · `res_a` 0x200000/0x400000 (SDFS, 49 files) · `font`
0x600000/0x500000 (SDFS) · `res_b` 0xb00000/0x80000 · `sdfs_k`
0xb80000/0x80000 · `dstorage` 0xc00000/0x200000 · `runtimel`
0xe00000/0x200000 · `fw0_temp` (AOTA) 0x1000000/0x200000 ·
app volume (udisk, when formatted) 0x1200000/4 MiB.
This is a synthetic fixture layout, **not** the physical partition table.

### app.bin ACTH header (512 B header, vectors at +0x200)

`+0x00` magic `ACTHHTCA` · `+0x08` entry 0x100a491d · `+0x0c` 0x62 ·
`+0x14` entry again · `+0x18` body size 0x19b4a0 (file = 512+size+480
trailing) · `+0x1c` body checksum · `+0x20` header checksum · `+0x24`
u16 header size 0x200. Vector table @+0x200: SP 0x01002d40, reset
0x100a491d, NMI 0x1013238d, faults 0x100a48f1…
Checksum rule (emu/preview.py, QEMU trampoline patch): with
`sum32` = wrapping sum of LE u32 words,
`u32@0x1c = 0xffffffff - sum32(app[512:512+size])`, then zero `u32@0x20`
and set `u32@0x20 = 0xffffffff - sum32(app[:512])`. Valid ⇔ header sum32
== 0xffffffff and (body sum32 + u32@0x1c) == 0xffffffff.

### The hosted app.bin 4-halfword UI-preview patch

Fixture app.bin = stock 11.0.0.57 app + `wp1_ui_preview`
(`src/cmf_watch_utils/emu/preview.py`, pinned to stock sha256
`c1575158…80f1`) + rebuilt ACTH checksums. NOR-embedded app is the
unpatched stock (diff vs fixture app.bin is exactly these 4 halfwords +
checksum bytes). The halfwords flip conditional branches to unconditional /
NOP so the launcher cache (face + quick settings + notifications + widgets)
is entered instead of setup/pairing:

| app offset | stock | patched | effect |
|---|---|---|---|
| 0x49196 | `45d1` (bne) | `45e0` (b) | |
| 0x491d0 | `2dd1` (bne) | `2de0` (b) | |
| 0x4b90a | `13b1` (cbz) | `00bf` (nop) | |
| 0x78002 | `3fb9` (cbnz) | `07e0` (b) | |

Verified behaviorally: `app-stock-from-nor.bin` (extracted NOR app) boots to
the language picker (English/Español, `shots/stock-from-nor/01-stock-app.png`);
fixture app.bin boots straight to the watch face. **Any patch built on the
fixture app.bin inherits this bypass; a patch built on true stock will sit
in setup** — keep that in mind when comparing screens.

## 2. Frame bridge

Env `QEMU_WP1_FRAME=<path>`: every 33 ms (real time) the bridge presents
the panel and, only if the FNV-1a hash changed, rewrites the file as binary
PPM `P6\n410 502\n255\n` + RGB888 (617,475 B). Panel pixels are the
framebuffer scaled by brightness, and **all-black when the panel is
off/asleep** regardless of framebuffer content — a black frame means
"blanked", not "guest drew black". `speaker.pcm` may appear beside the
frame file. Color count is a usable screen heuristic: boot logo ≈9–17,
watch face 63, App List 140, quick settings 152, blank 1. But mid-render
frames pass through intermediate counts (saw 43–52 en route to the face),
so `waitframe 40` + `wait 2` before shooting, not waitframe alone.

## 3. Input bridge

Env `QEMU_WP1_INPUT=<path>`: append newline-terminated ASCII lines; bridge
polls every 33 ms real time, max 128 lines/poll, lines <256 B, invalid
lines silently ignored. `<path>.ack` is rewritten each poll with the
consumed **byte offset** — wait for ack ≥ file size to know a line was
consumed. Semantics that matter:

- After a touch **transition** (down↔up) the next line is deferred until
  +50 ms *guest* time; after a button transition +80 ms guest time
  (stock on/off-key polls every 20 ms with a 3-sample filter — shorter
  pulses can be missed; hold button ≥0.25 s real, tap ≥0.15 s).
- Unpaced swipe moves in one poll batch collapse to the final position
  (no velocity). Pace moves ~60 ms apart, ack-waiting each (run-wp1.py
  `swipe` does this; 12 moves over ~0.9 s works).
- A swipe release after motion is deferred one extra poll
  (`web_deferred_release`); ack-waiting absorbs this.
- If the file shrinks, offset resets to 0 (truncation is safe).

Commands (wp1-web-bridge.h):

| Line | Meaning |
|---|---|
| `touch X Y DOWN` | X 0..409, Y 0..501, DOWN 0/1 → CST820 touch regs + GPIO IRQ |
| `button DOWN` | side/power key 0/1 → PMU IRQ, wake source |
| `time EPOCH TZSEC` | set RTC regs to UTC(EPOCH+TZSEC); verified: face showed 08:33 PM FRI 25 for 2026-12-25 20:33:54 +03:30 (`shots/bridge/01-face-time-power.png`) |
| `power PCT CHARGER` | battery % 0..100 + charger 0/1 (via capacity trampoline); verified 42% in quick settings (`shots/bridge/02-quicksettings.png`) |
| `sensor NAME VALUE` | accel-*-mg, battery-mv, charger-present, charge-current-ma, ntc-adc, mic-amplitude, soc-temperature-adc, optical-*, gps-* |
| `snapshot TOKEN` | dump virtual NOR to `storage.nor` (+ empty `storage.nand`, `storage.ack` = "TOKEN ok") beside the input file. Verified: 32 MiB dump, 3,285 B differ from fixture nor (guest nvram/settings + in-RAM app patches). Reusable as a later `-bios` to persist settings; `-kernel` still overwrites the app region each boot. |

Other env: `QEMU_WP1_MOTOR_LOG=<path>` (vibration log),
`QEMU_WP1_UART_LOG` (needs a `wp1-web-uart` ringbuf chardev — not tested;
use `-chardev file,id=wp1-console,path=uart0.log` instead, which the
machine picks up by id), `QEMU_WP1_AUDIODEV`, `QEMU_WP1_VERIFIED_ACT_BANK`.

## 4. Boot timing, sleep/wake, navigation (all verified by screenshot)

Host/guest speed varies run to run (icount shift=3, align=off): face
typically at 4–6 s real, once only guest-3.9 s at 7.5 s real. **Never
script fixed sleeps for boot; use `waitframe 40` + `wait 2`, or
`uartwait`.** UART `default_app: launcher` appears ~guest 1.2 s.

- Idle: guest `launcher early-suspend` at guest 11.3 s; frame black
  (1 color) by 20 s real (`shots/sleep/`). Screen timeout is short —
  interact promptly or keep awake.
- Keep awake: `tap 205 250` (face center) every ~7 s real resets the
  timer with no navigation (`shots/awake/04-still-awake.png`, still face
  at 32 s). Press also works but toggles screens.
- Wake: `press` while asleep wakes **to the watch face** (press consumed
  as wake); a second `press` opens the App List (`shots/sleep/05,06`).
- From watch face (`shots/nav/contact.png`, 10 frames):
  - `press` → **App List** (Exercise / Exercise Records / Heart Rate…);
    `press` again → back to face. In list, `swipe 205 400 205 120`
    scrolls (Heart Rate / Blood Oxygen / Activity / Sleep).
  - `swipe 205 400 205 100` (up) → "NO NOTIFICATIONS"; press → face.
  - `swipe 205 100 205 400` (down) → quick settings (77% default,
    date, toggles); press → face.
  - `swipe 350 250 60 250` (left) → Activity widget;
    `swipe 60 250 350 250` (right) → back to face.
- Default RTC at reset: 2026-12-09 00:00 (WED 09, 12:00 AM on face),
  battery 77% displayed.

Canonical recipe (face → App List screenshot, ~9 s total):

```
waitframe 40 60 / wait 2 / shot face / press / wait 2 / shot applist
```

## 5. Patch-loop proof and checksum failure modes

`make-patch-proof.py` builds (all same-length, reversible):
`app-patched.bin` (UART string `default_app: %s` @0x15b69e →
`PATCHED_app: %s`, ACTH checksums rebuilt; 15 B diff),
`app-patched-nochecksum.bin` (same, stale checksums),
`nor-patched.bin` (language-pack `Exercise` @NOR 0x5e3aef → `MuseTest`,
SDFS checksums rebuilt; 19 B diff). UI strings live in NOR resources, not
app.bin (no `Exercise`/`Settings`/`Steps` strings in app.bin; they are in
`bt_watch.eng` inside res_a SDFS).

Results:
1. **Patched app + patched NOR** (`shots/patch-proof/`): face normal,
   App List first row reads **"MuseTest"**, UART `[1332] PATCHED_app:
   launcher`, `/NOR:A check ok`. ✅ screenshot proof.
2. **Patched app + stock NOR** (`shots/app-only/`): boots, `PATCHED_app`
   in UART, App List stock. → app.bin alone suffices; NOR need not
   contain the patched app.
3. **Stale-ACTH-checksum app + stock NOR** (`shots/app-nochecksum/`):
   **also boots fine** and prints `PATCHED_app`. Nothing in this emulator
   verifies ACTH checksums before execution (CPU starts directly at the
   vector table; QEMU's capacity-trampoline patch recomputes them in RAM
   anyway). Still always rebuild them: upstream validators
   (`validateWp1Image`, boot-image.mjs) reject stale checksums, a patch
   touching 0xb40d0 disables the auto-fix, and physical OTA/bootloader
   behavior is a different, unverified world.
4. **NOR string patch without SDFS checksum fix**: guest UART
   `check fail:0x9e929046!=0xa590824d`, `/NOR:A check fail`, UI never
   leaves the boot logo (9-color frame), no launcher. SDFS checksums
   **are** enforced by the guest. Fix = recompute three sum32s in order:
   file-entry checksum (entry+28), SDFS body checksum (hdr+28 over
   `start..end`), SDFS table checksum (hdr+24 over the entry table —
   last, since it covers the entry checksum). `make-patch-proof.py`
   does this generically for the containing file. SDFS format:
   `sdfs.bin` magic, count @+12, end @+16, table chk @+24, body chk @+28,
   32 B entries @+32 (name[12], offset, size, …, chk @+28), data start
   align64(32+32·count); sum32 ignores a trailing partial word.

## 6. Debugger options (all tested headless)

No gdb/gdb-multiarch/arm gdb in this VM (`/usr/bin/gdbus` only). The QEMU
stub itself works fully; `gdb-probe.py` speaks raw RSP:

```sh
./run-wp1.py --gdb 12345 --gdb-stop --monitor --out shots/gdb --step 'wait 120' &
python3 gdb-probe.py 12345
```

Verified: `qSupported`, stop reason `T05`, `g` registers at reset
(sp=0x01002d40, lr=0xffffffff, pc=0x100a491c, xpsr=0x41000000),
`m10000000,20` reads ACTH magic, `m10000200,20` vector table, Thumb
software breakpoint `Z0,100a491c,2` + `c` hits, `s` single-steps
(pc 0x100a491c→0x100a491e, r0=0x20), memory write/readback/restore in
PSRAM. Quirk: RSP detach `D` returned `E22` and left the VM
`paused (debug)`; HMP `cont` resumed it to the watch face. If a real
gdb-multiarch is installed later: `target remote :12345`,
`set architecture armv7e-m` (untested here — no gdb to test with).

HMP monitor (`--monitor` → unix socket `<out>/monitor.sock`, or
`-monitor stdio` manually): verified `info status`, `info registers`
(full Cortex-M + FPU), `xp /4wx 0x10000200`, `info mtree` (map in §1),
`cont`. Note the socket echoes input with ANSI redraws — parse loosely.

`-d` logging works (`-d help` lists items): `-d guest_errors,unimp -D log`
→ 131 KB to face, includes the machine's `WP1 GPIO …` unimp traces (also
touch/button/power events — useful input confirmation). `-d in_asm` →
1.7 MB for 5 s boot but **raw `OBJD-T:` bytes only, no disassembly**
(no capstone in this build); addresses are still useful for coverage.
`cpu`/`exec` not run (help warns "lots of logs"; expect GBs on boot).

## 7. run-wp1.py / run-wp1.sh

```
run-wp1.py [--app P] [--nor P] [--rom P] [--qemu P] [--out DIR]
           [--timeout SEC] [--script FILE] [--step '...']...
           [--gdb PORT [--gdb-stop]] [--monitor] [--qemu-arg ARG]...
```
Defaults: stock fixtures + runtime from `../emulator-work/`, LD_LIBRARY_PATH
set to the local libfdt extraction, `-icount shift=3,align=off`, UART to
`<out>/uart0.log`, frame/input/motor in `<out>/`. Inputs opened read-only
by QEMU; fixtures never modified. No script ⇒ face shot, press, App List
shot. SIGTERM clean stop (rc=0 observed), hard `--timeout` cap.
Steps: `wait`, `shot NAME` (PNG via Pillow), `waitframe [COLORS] [T]`,
`touch X Y D`, `tap X Y [HOLD]`, `swipe X1 Y1 X2 Y2 [N] [DELAY]`,
`button D`, `press [HOLD]`, `time`, `power`, `sensor`, `raw LINE…`,
`uartwait REGEX [T]`. Every input line ack-waits (§3).

## 8. Artifacts

- `run-wp1.py`, `run-wp1.sh` — harness (§7). `gdb-probe.py` — RSP probe (§6).
- `make-patch-proof.py` + `app-patched.bin`, `app-patched-nochecksum.bin`,
  `nor-patched.bin` (32 MiB), `app-stock-from-nor.bin` (unpatched stock
  app extracted from NOR; boots to language picker).
- `shots/stock-boot/` face→App List · `shots/nav/` 10-frame navigation +
  `contact.png` · `shots/sleep/` idle-blank + wake · `shots/awake/`
  tap-keepalive · `shots/patch-proof/` MuseTest proof ·
  `shots/app-only/`, `shots/app-nochecksum/`, `shots/stock-from-nor/` ·
  `shots/bridge/` time/power/snapshot · `shots/gdb/` + `gdb-run.log` ·
  `shots/dlog/`, `shots/dlog-asm/` (debug.log deleted, regenerable) ·
  `shots/default-run/`. Each run dir keeps PNGs, `uart0.log`, `qemu.log`,
  `input.txt(.ack)`, `motor.log`.

## Caveats

- Emulator ≠ hardware: synthetic NOR layout, no physical bootloader,
  ACTH checksums unenforced here, capacity trampoline + UI-preview
  patches are emulator-only. Nothing here validates a physical OTA.
- Frame color-count heuristics and host timings are run-dependent;
  prefer `uartwait` + generous waits in regression scripts.
- Guest writes to NOR (settings, OTA staging) vanish at process exit
  unless `snapshot` is taken; a snapshot NOR reused as `-bios` carries
  the in-RAM patched app region, but `-kernel` overwrites it anyway.
