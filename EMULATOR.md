# Stage 2 — WP1 patched app + W1LD loader hunt and emulator run

Date: 2026-12-25. Emulator/workspace only; no physical watch contact of any
kind (no BLE/OTA/flash). Cloned repos untouched (`git status` clean in both).
All work under `emulator-work/`. No VPN/proxy config used; direct public
downloads only.

## Outcome in one line

The WP1 emulator itself now runs here and boots stock 11.0.0.57 to the watch
face (screenshot below), and our `muse.wp2app` passes the upstream WP1
validator and installs into the virtual NOR app volume — but the matching
**patched WP1 application (Custom Apps view 240) and the real W1LD loader
are not published anywhere checked**, and their generation source is not in
either repo. So the prototype has still **not executed** in the emulator:
there is no menu entry or loader to launch it. That pair of files is the
single missing artifact.

## 1. Ready-made files: searched, not found

- **FMC catalog** (same API the emulator page uses):
  `GET https://fmc.tools/api/collections/firmwares/records?filter=published=true && device="watch_pro"`
  → `totalItems: 0`, both with `kind="loader"` and `kind!="loader"`.
  Apps collection with `device="watch_pro"` → also 0.
- **Hosted browser emulator** `https://cmf.arnv.dev/emulator/watch-pro/`:
  page body is `data-hosted data-frames-ready` with **no `data-apps-ready`**,
  i.e. Apps files are not bundled; the Apps preset requires local uploads.
  Its fixture manifest
  (`.../assets/4367682a2b6f5bf5/fixtures/manifest.json`, sha256
  `3401a48a…e97fb`) lists only `nor.bin`, `app.bin`, `probe-rom.bin`.
  Direct checks: `fixtures/apps.bin` → 404, `fixtures/loader.pkg` → 404.
  Docs agree: "The automatic FMC apps preset currently supports Watch Pro 2.
  Watch Pro uses a separate experimental loader and requires compatible
  local files" (browser guide), and staging takes them via
  `--apps-app`/`--apps-loader` (stage-wp1.py) — inputs, not outputs.
- **GitHub releases** `fmctools/cmf-watch-utils` preview.12 (latest checked):
  assets are the QEMU runtimes (linux/windows/macos), QEMU source, ROM
  source, `cmf-emulator-wp1-rom.tar.gz`, `cmf-emulator-wp2-rom.tar.gz`,
  `SHA256SUMS`. No patched WP1 app, no loader package. Older previews
  (7–10) likewise. `cmf-watch-sdk` releases API was rate-limited (403);
  its repo contains only WP2/WP3 stub/loader code (see below).
- **Reference downloads** `https://cmf.arnv.dev/dumps/`: WP1 section offers
  only the stock 11.0.0.57 OTA (13,449,288 B, sha256 `0ae464af…362f`),
  extracted stock app/SDFS payloads and stock faces. No patched variant.
- **Web search** for `"W1LD" loader Watch Pro` and
  `"Custom Apps" "11.0.0.57"`: only the project's own docs pages.
- **Repo source audit:** searching both clones (`.py/.mjs/.md/.rs/.c/.h`)
  for `W1LD|W1A0|W1LOAD|Custom Apps|view 240` finds only:
  - docs (`site/.../devices/cmf-watch-pro/apps.md`, `firmware.md`,
    `troubleshooting.md`, `emulator/web/README.md`),
  - the browser installer/validator
    (`emulator/web/wp1-app-storage.mjs`: `validateWp1App`,
    `validateWp1Loader`, `installWp1Apps`, FAT12 volume writer),
  - its unit test with a synthetic loader fixture
    (`emulator/tests/wp1-app-storage.mjs`),
  - staging plumbing (`emulator/web/stage-wp1.py`, `wp1.mjs`).
  There is **no patch generator, no loader source, and no loader/app binary**
  for WP1 in either repo. `cmf-watch-sdk` fw/ is WP2/WP3 only
  (`wp2-stub`, `wp2-loader`, `wp3-stub`); WP1 is not a model there.
  The fmctools org has 8 public repos (fmc, cmf-watch-utils,
  firmware-wp2-badapple, cmf-watch-sdk, .github, apps, companion, figOS);
  none is a WP1 loader project by name/description.

Conclusion: upstream built the patched app + loader privately (their docs
describe behavior in detail: view 240, stock fonts/text-cache, thumbnails,
16 slots, canvas API 1.0) but has not published the files or the code that
makes them. "Build it locally" therefore means redoing that reverse
engineering ourselves: patch the stock App List handler and view table
(0x10037198, 110×24 B records), add a view, implement the W1LD loader
(FAT12 file read, WP2A parsing/relocation, canvas Api table over stock
LVGL/font/thread services, touch/button dispatch, teardown) — a multi-day
RE project, not a build step. Not attempted in this stage.

## 2. What was downloaded and verified (hashes)

Into `emulator-work/downloads/` and `emulator-work/fixtures/`:

| File | Bytes | SHA-256 | Source |
|---|---:|---|---|
| cmf-emulator-linux-x64.tar.gz | 15,620,056 | `e8b227ec…3f67b` (matches release SHA256SUMS) | github.com/fmctools/cmf-watch-utils/releases preview.12 |
| cmf-emulator-wp1-rom.tar.gz | 94,518 | `fbc5fc1f…bc31ae` (matches SHA256SUMS) | same release |
| fixtures/nor.bin | 33,554,432 | `c673d64c…93c7` (matches hosted manifest) | cmf.arnv.dev hosted emulator assets |
| fixtures/app.bin | 1,685,632 | `206717b2…3038` (matches hosted manifest) | same; this is stock app + the 4-halfword UI-preview patch, not the Apps patch |
| fixtures/probe-rom.bin | 65,536 | `daa93f3b…84c` (matches manifest; identical to release ROM) | same |

Runtime `build.json`: qemu 9.2.0, `experimental_wp1: true`. The binary
needed `libfdt.so.1`, absent in this VM; `libfdt1 1.7.0-2build1` .deb was
fetched from the Ubuntu archive and extracted under `emulator-work/deps/`
(used via `LD_LIBRARY_PATH`, nothing installed system-wide).
`qemu-system-arm --version` → 9.2.0.

## 3. Emulator actually run (stock boot verified)

Headless native run with the web-bridge env, stock fixtures:

```sh
LD_LIBRARY_PATH=emulator-work/deps/extracted/usr/lib/x86_64-linux-gnu \
QEMU_WP1_FRAME=run-capture/frame.ppm QEMU_WP1_INPUT=run-capture/input.txt \
QEMU_WP1_MOTOR_LOG=run-capture/motor.log \
runtime/qemu-system-arm -M wp1-startup-probe -L run-capture \
  -bios run-capture/nor.bin -kernel run-capture/app.bin \
  -display none -monitor none -serial none \
  -chardev file,id=wp1-console,path=run-capture/uart0.log \
  -icount shift=3,align=off
```

Observed (not assumed):
- Guest boots: UART log shows board `ats3085c_jx_watch_ext_nor_max`,
  `name:launcher plug in`, `default_app: launcher`, BT CPU ready, then
  normal suspend/deep-sleep cycles.
- Frame bridge renders 410×502; best captured frame is the stock analog
  watch face (12:00 AM, WED 09, 0 Kcal, 0 Steps):
  `emulator-work/run-capture/best.png` (63 colors; later frames go black
  as the guest sleeps). Button/touch lines appended to `input.txt` were
  consumed (`.ack` advanced); wake behavior was not separately proven.
- This proves the runtime + fixtures + frame/input plumbing work in this
  VM. It does **not** prove anything about app execution.

## 4. Prototype package vs upstream validator/installer (verified)

`emulator-work/validate-install.mjs` (Node 24, imports the repo's own
`wp1-app-storage.mjs` read-only):

```text
validateWp1App(muse.wp2app): OK 2166 bytes
validateWp1Image(hosted app.bin): OK 1685632
wp1AppVolume: { start: 18874368, size: 4194304 }
validateWp1Loader(synthetic test loader): OK (shape only, no executable code)
installWp1Apps: OK, sha256 f7f313b8…c131
FAT root entries:
  W1A00   BIN size 2166 cluster 2
  W1LOAD  BIN size 104 cluster 4
bytes changed outside app volume: 0
```

So `prototype/build/muse.wp2app` (sha256 `423d27d8…61e6`) is accepted by
the exact validator the browser emulator uses, and the installer writes it
as `W1A00.BIN` into the hosted NOR's 4 MiB app volume at 0x1200000,
touching nothing outside that volume
(`emulator-work/nor-with-muse-synthetic-loader.bin`).

Important honesty note: the `W1LOAD.BIN` above is a **synthetic test
fixture** (104 B, correct W1LD prefix/tag/entry shape, zero code), built
only to exercise the installer, mirroring upstream's own unit test. It
cannot load or run anything. Booting that NOR would show stock UI with no
Custom Apps entry, because the stock app is unpatched — not attempted, as
it would prove nothing new.

## 5. What remains unverified

- Muse app launch, rendering, touch, side-button exit, Api-prefix layout
  assumption from Stage 1 — all still unproven; no loader exists here to
  run it.
- Whether upstream's patched app/loader will ever be published.

## 6. Next concrete step

The missing artifact is exactly two files: the patched WP1
`apps.bin` (stock 11.0.0.57 app + Custom Apps view 240 patch) and the
matching real `loader.pkg` (kind-1 W1LD package with executable loader
code). Options, in order:

1. **Ask upstream** (needs owner approval to post externally): open an
   issue on fmctools/cmf-watch-utils asking whether the WP1 Apps
   application + W1LD loader (or their generation source) will be
   published, since the browser emulator accepts them but no download or
   catalog entry exists. If they share the files, we can immediately
   stage them with the already-working runtime/fixtures and run
   `muse.wp2app` (validator + installer already proven above).
2. **Build our own patch + loader** by reverse engineering the stock app
   (view table/App List handler/LVGL/font/filesystem services). This is
   the real standalone route but is a substantial RE effort; scope it as
   its own stage with the stock app.bin + emulator debugger first.
3. Phone-messaging design stays blocked until launch is verified, per plan.

## Files produced

- `emulator-work/run-capture/best.png` — stock watch-face screenshot from
  the emulator frame bridge.
- `emulator-work/validate-install.mjs` — validator/installer proof script.
- `emulator-work/nor-with-muse-synthetic-loader.bin` — hosted NOR with
  `W1A00.BIN` (Muse) + synthetic `W1LOAD.BIN` installed (test fixture only).
- `emulator-work/run_capture.py`, `run-stock/`, `run-capture/` — run
  scripts and logs (`uart0.log`, `qemu.log`).
- `emulator-work/downloads/`, `fixtures/`, `runtime/`, `wp1-rom/`, `deps/`
  — downloaded runtime/fixtures and the local libfdt extraction.
