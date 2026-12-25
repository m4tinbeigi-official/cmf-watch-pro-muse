# Milestone A — Vazirmatn Persian UI + Charm avatar (WP1 emulator)

Date: 2026-12-25. Emulator only; no physical watch contact (no
BLE/OTA/flash). Clones `cmf-watch-utils/` + `cmf-watch-sdk/` verified
clean (`git status --porcelain` empty). Deliverable UI is the
Charm-style avatar (`app-charm/`); the chat-bubbles UI (`app-fa/`,
shots `shots/muse-fa/`) was built first and kept as artifact.

## Font

Reference subset woff2 converted to TTF with fontTools/brotli
(`phone-stub/fonts/Vazirmatn-Arabic.ttf`), but the Arabic subset
lacks `:`/`…`/Latin and subset-merging fails on variable tables, so
rendering uses the official full Vazirmatn variable TTF from
google/fonts (direct download), instantiated to static Regular/Bold.
SIL OFL 1.1; details + hashes in `phone-stub/fonts/README.md`.

## Shaping stack

Pillow 10.2 + libraqm (present in this VM; HarfBuzz shaping +
FriBidi), `direction="rtl", language="fa"`, word-wrap on shaped
widths, right-aligned lines, tight crop. Proof in screenshots:
letters joined, `؟`/`…` at the left (logical end), `۱۹:۳۰`/`۱۸:۴۵`/
`۲۱:۰۰` digit order correct, ZWNJ in «می‌کنم»/«یادداشت‌ها» correct,
nothing mirrored or disconnected.

## Wire format + loader Api extension

`phone-stub/FORMAT.md` is the spec. Summary: `MUB1` records —
fmt1 A4 alpha mask (text, 0.5 B/px, blends over any bg) and fmt4
palette(≤16, idx0 transparent)+RLE (avatar) — bundled in a `MUD1`
container installed as `W1DAT.BIN` in the NOR FAT12 app volume
(`inject-fat.py`, read-back verified, 0 bytes changed outside the
volume). Loader streams records from FAT/XIP through the cluster
chain (CRC32 verified per blit); only the offset table is malloc'd,
because the 157 KB container would not fit the stock small heap.

Api table: original 72 B unchanged; appended +72 `blit_a4`
(app-memory mask, for future BLE chunks), +76 `data_blit`,
+80 `data_info`. Table `abi_minor` = 1 (private extension);
package-header `abi_minor` stays 0 (upstream validator + loader
`wp2a_validate` require it). Backward compatibility verified: the
old prototype app runs unchanged on the new loader
(`shots/muse-fa/07-oldapp-compat.png`).

Why not embed bitmaps in the app: 16 KiB code allowance; one Muse
answer bubble alone is 15,249 B as A4, avatar frames ~9.5 KB each.
App images stay tiny: muse-charm 1,780 B, muse-fa 1,097 B.
Loader image 6,216 B, pkg 6,452 B (`loader-fa.pkg`, passes upstream
`validateWp1Loader`); apps pass `validateWp1App`.

## Charm design

Home = full-screen original avatar (elderly spiky-haired scientist,
glasses, lab coat; drawn in `phone-stub/avatar.py`, PIL 2× →
quantised 16-colour palette; not traced from Rick Sanchez or any
Meta artwork), halo ring coloured by state, one Persian caption
line, mute toggle top-left. 10 frames 340×380: idle, blink,
listening×2 (cyan arcs/waveform), thinking×2 (amber dots, eyes up),
speaking×2 (mouth open/closed), muted (eyelids, slash badge),
error (grey hair, X eyes/badge). Animation via `millis()` frame
switching in-app (blink 180 ms/2.8 s, breathing bob 3 px/1.4 s,
listening 350 ms, thinking 400 ms, speaking 220 ms alternation),
redraw only on display-key change.

State machine: idle —tap avatar→ listening —tap→ thinking (1.6 s)
→ speaking (3.6 s, subtitle «ساعت ۱۹:۳۰ شروع میشه») → idle.
Tap during thinking/speaking cancels to idle. Mute corner toggles
muted (forces idle); avatar tap while muted → error/offline frame
2 s → back to muted. Captions: «بزن و صحبت کن» / «گوش میدم…» /
«دارم فکر می‌کنم…» / subtitle / «صدا قطعه» /
«آفلاینم، دوباره تلاش کن».

Gesture map: big avatar tap = start/end conversation (Charm's main
button maps to this tap target in the emulator; intercepting the
physical side button is future patch work — today BUTTON exits the
app, verified back to watch face). Corner tap (36,36, r≈34) = mute.
Swipe down = history («تاریخچه», Persian Q/A lines), swipe up =
notes/tasks («یادداشت‌ها»; no camera on WP1). Tap or swipe on a
list screen returns home. No preset prompt buttons.

Bug found+fixed during verification: mute hit-test `dy*dy` overflowed
i16, so avatar taps toggled mute; cast to i32.

## Sizes / bandwidth

Avatar frame PAL-RLE record 8,427–11,313 B (avg 9,492) vs raw
indexed-8 129,200 B, palette-4 64,600 B, RGB565 258,424 B.
10 frames = 94,920 B; text records 62,337 B; container
`W1DAT.BIN` = 157,384 B in NOR (pre-installed — preferred).
BLE if streamed: one frame 0.95/0.32/0.12 s at 10/30/80 KB/s
effective → animation streaming infeasible (~3 fps @30 KB/s);
per-reply caption ~4 KB = 0.40/0.13/0.05 s is the only thing BLE
needs to carry; whole-container sync 15.7/5.2/2.0 s for asset
updates. Full table in `phone-stub/FORMAT.md`.

## Build / run

```sh
python3 reverse/build.py charm   # render + app-charm + loader + NOR
python3 reverse/run-wp1.py --app reverse/build/app-patched-muse.bin \
  --nor reverse/build/nor-charm.bin --out reverse/shots/muse-charm \
  --script reverse/scripts/charm.txt
python3 reverse/build.py fa      # bubbles variant (artifact)
```

Artifacts: `build/muse-charm.wp2app` 1,852 B sha256 `8c61aed3…`,
`build/loader-fa.pkg` 6,452 B sha256 `18a323d8…`,
`phone-stub/out/W1DAT.BIN` 157,384 B sha256 `fbc76af3…`,
`build/nor-charm.bin` sha256 `825bbfca…`. Old targets
(`m1|shim|loader-proof|loader`) still build; note `loader.pkg` now
contains the blit extension (append-only, old app verified on it),
so its hash differs from REVERSE.md's table.

## Verification (all screenshots viewed)

Charm `shots/muse-charm/`: 02 idle, 03 listening (cyan ring/arcs,
«گوش میدم…»), 04 thinking (dots, eyes up, «دارم فکر می‌کنم…»),
05 speaking (mouth open, green ring, subtitle with ۱۹:۳۰),
06 idle-again, 07 muted (slash badge+icon, «صدا قطعه»),
08 error (X eyes/badge, «آفلاینم، دوباره تلاش کن»),
09 history, 10 notes (RTL lists, digits correct), 11 home
(blink frame caught — animation live), 12 back to stock face.
Avatar reads clearly at 410×502; states distinguishable by face,
accessory, halo colour and caption. UART: only boot `panic=0` line
(no faults; "default" filename lines aside).

Bubbles `shots/muse-fa/`: 02 idle (header «میوز», user/Muse bubbles
with ؟/؛/۱۹:۳۰/۱۸:۴۵), 03 recording (red, «دارم گوش میدم…»),
04 playing (green, «دارم جواب میدم…»), 05 idle-again byte-identical
to 02, 06 back face, 07 old prototype app on new loader.

## Unverified / blockers

Everything physical (install/OTA/flash/rollback, heap/XIP behaviour
on hardware), real BLE delivery of caption records, microphone/
speaker audio path, side-button intercept for Charm main-button
semantics, long-run animation stability, behaviour on firmware
other than 11.0.0.57. Thinking/speaking durations and captions are
scripted fakes — no phone/Muse link exists yet. Next: phone
messaging channel design (send_msg/recv_msg are still -95 stubs)
carrying MUB1 caption records to `blit_a4`.
