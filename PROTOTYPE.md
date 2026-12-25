# Stage 1 prototype — Muse UI for CMF Watch Pro (1st gen, WP1)

Date: 2026-12-25. Local workspace only; no physical watch was contacted
(no BLE scan/pair/OTA/flash). Cloned repos were not modified
(`git status` clean in both; build output redirected under `prototype/build/`).

## What exists now

- `prototype/muse-wp1/` — Rust canvas app, own minimal runtime (see below),
  `app.ld` adapted from cmf-watch-sdk (MIT) with LENGTH cut to 0x4000 so the
  WP1 16 KiB allowance is enforced at link time.
- `prototype/build.sh` — reproducible build + pack + verify.
- `prototype/build/muse.wp2app` — packaged app, 2,166 B
  (sha256 423d27d8dcfde2fb3dd9273f89fc8924adfda29a96d50a42277aa1bad2fb61e6).
  Image 1,962 B of the 16 KiB allowance, entry 0, 35 relocations,
  kind 0 (app), ABI 1, **abi_minor 0**, name `muse`, no icon.
- `prototype/preview.py` + `preview.png` / `preview_2x.png` /
  `preview-streaming.png` — host preview renders (410×502) mirroring the
  exact layout constants and draw logic in `muse-wp1/src/main.rs`.
- `prototype/build/hello.wp2app` — unmodified SDK example, toolchain proof.

UI: dark background, "Muse" header (+WP1 tag, accent rule), user bubble,
Muse bubble with fake-streamed answer (3 chars / 60 ms tick, tap bubble to
complete instantly), status line, 3 preset prompt buttons with accent
selection border; tap a button to ask, side button (BUTTON event) returns 0
to exit, PAUSE waits for RESUME/BUTTON. English placeholder text only.

## How WP1 apps are built (findings)

- WP1 experimental runner (cmf-watch-utils `apps.md`, emulator web README):
  WP2A envelope, app kind 0, **canvas API minor 0**, 410×502, rectangles +
  legacy 16px-cell text (8×8 font at 2x, ASCII/Cyrillic), touch, elapsed
  ms, exit. Unsupported: phone messaging, filesystem, audio, vibration,
  battery, wall clock, LVGL, widgets. 16 app slots, 16 KiB code per app,
  optional 96px icon. Snake/Tic Tac Toe canvas ports exist upstream but
  their sources are **not** in either cloned repo.
- Package format (`cmf-watch-sdk/src/wp2apps/package.py`): 64 B header
  `<4sHBB24sIIIIII8s`, magic `WP2A`, ABI 1, kind, abi_minor, name,
  version, image size, entry, reloc count, body CRC32, header CRC32,
  reserved; then image, then u32 relocation table. Image linked at 0,
  Thumb entry, `--emit-relocs`, `-C target-feature=+no-movt`.
- **Key blocker found and worked around:** the current SDK crate
  `cmf-wp2-app` stamps `WP2_ABI_MINOR = 3` and its `__start` returns -2 if
  the loader table is older; the WP1 loader rejects newer-minor packages.
  So an app built the documented WP2 way (e.g. `hello`, below) cannot run
  on WP1. The prototype therefore carries its own runtime declaring only
  the append-only ABI-1.0 Api prefix (`abi, abi_minor, width, height,
  fill_rect, draw_text, present, next_event, motor, millis, exit`, field
  order from `sdk/cmf-wp2-app/src/lib.rs`) and a `WP2_ABI_MINOR = 0`
  symbol for the packager. Assumption to confirm in the emulator: the WP1
  loader's table really is this prefix layout, and BUTTON is delivered
  for the side button.

## Toolchain (this VM)

Installed into the user environment with the owner's approval:
rustup minimal profile, `rustc 1.101.0 (4fe83d837 2026-12-22)`,
`cargo 1.101.0`, target `thumbv7em-none-eabi`. Already present:
`llvm-objcopy-23`, clang 23, Python 3.12.3 + Pillow 10.2.0.
Not present and not needed for packaging: `uv`, `nix-shell`, `resvg`
(the documented `scripts/build-app` needs them; `build.sh` replaces it
with cargo + llvm-objcopy + `wp2apps.package` imported read-only).

## Exact commands run

```sh
curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal \
  --default-toolchain stable --target thumbv7em-none-eabi

# 1) existing example, unmodified (toolchain proof)
cd cmf-watch-sdk/sdk
CARGO_TARGET_DIR=../../prototype/build/hello-target cargo build --release -p hello
llvm-objcopy-23 -O binary --set-section-flags .data=alloc,load,contents \
  ../../prototype/build/hello-target/thumbv7em-none-eabi/release/hello \
  ../../prototype/build/hello.bin
# packed via wp2apps.package: image=1848B entry=8 abi_minor=3 relocs=19
# package=1988B  -> builds and packs fine, but abi_minor 3 = WP1-incompatible

# 2) Muse prototype
cd prototype && ./build.sh
# image=1962B entry=0 relocs=35 package=2166B kind=0 abi=1 abi_minor=0 name=muse

# 3) host preview
cd prototype && python3 preview.py
```

## Verification actually performed

- **Built:** `hello` example unmodified (release, thumbv7em-none-eabi) and
  the Muse prototype; both objcopied to flat images linked at 0.
- **Packaged/parsed:** both packed with the repo's own `wp2apps.package`;
  `package.parse` round-trip passed (header + body CRCs, bounds, reloc
  order). Prototype asserts in `build.sh`: image ≤ 16 KiB, abi_minor == 0.
- **Preview-rendered:** `preview.png` (prompt 1, answer complete) and
  `preview-streaming.png` (prompt 2, mid-stream) at exact 410×502 from the
  same constants/logic; visually checked — no text overflow of bubbles or
  buttons. Glyph shapes differ from the watch font (DejaVu Sans Mono in
  16px cells vs the watch's 8×8-at-2x), so spacing looks wider here.
- **NOT emulated:** the app has never run in the WP1 emulator or on any
  watch. Launch/touch/exit/relaunch behavior is unverified.

## Why emulator execution was not achieved

The WP1 emulator is opt-in and heavyweight in this VM: it needs a custom
QEMU build (`emulator/build.py --experimental-wp1`) with a local Actions
SDK source tree (`--sdk-root`, not in the clone), an ARM bare-metal GCC
for the compatibility ROM, the stock 11.0.0.57 firmware fixtures (clone
has only 132-byte Git LFS pointers; no `fixtures/` or `runtime/`), and
the matching patched WP1 app + W1LD loader files (not in either repo).
Browser route additionally needs Docker + Emscripten qemu-wasm build.
None of docker/qemu-system-arm/arm-none-eabi-gcc is installed here.
That is a multi-hour toolchain project of its own, so Stage 1 stopped at
built + packaged + preview-rendered, per plan.

## Next concrete step toward phone messaging

Get the app running in the WP1 browser emulator (hosted preview accepts
local app packages in its Apps preset, but still needs the matching
patched firmware + W1LD loader files, which must be obtained/built from
upstream) and confirm the Api-prefix assumption + BUTTON/touch events.
Only then design the messaging channel: WP1 has none today, so the loader
patch must grow a host-message path (WP2's ABI 1.1 `send_msg`/`recv_msg`,
128 B messages, is the model) over the existing BLE shell/AT channel,
with the phone companion rendering Persian answers to bitmaps and
streaming them in chunks the 16 KiB app can blit via rectangles
(canvas has no bitmap call at minor 0 — pixel-run rects or a new loader
service will be needed; budget that into the loader design).
