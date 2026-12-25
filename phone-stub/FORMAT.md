# Bitmap wire format — Muse on WP1 (Milestone A)

The watch never shapes text and never decodes a font. The phone/host
renders everything to bitmaps; the loader blits them. Two record
formats share one envelope. The same record bytes are (a) bundled in
`W1DAT.BIN` in the NOR app volume today, and (b) what a future BLE
channel delivers one record at a time — no format change needed.

## Record envelope `MUB1` (24-byte header, little-endian)

| off | field | notes |
|---:|---|---|
| 0 | magic `MUB1` | |
| 4 | u8 version = 1 | |
| 5 | u8 format | 1 = A4 text mask, 4 = palette+RLE image |
| 6 | u8 flags | bit0: RTL text; bit1: has transparency |
| 7 | u8 reserved = 0 | |
| 8 | u16 w, u16 h | ≤ 410×502 |
| 12 | u16 fg RGB565 | A4 default colour (0 for palette records) |
| 14 | u16 reserved = 0 | |
| 16 | u32 payload_len | |
| 20 | u32 crc32(payload) | IEEE, verified by loader before blit |

## Format 1 — A4 alpha mask (Persian text)

Payload: row-major 4-bit alpha, high nibble first,
stride = ceil(w/2), payload_len = stride·h. The loader blends the
record's fg colour (or a caller override) over the framebuffer, so
one mask works on any background. Why A4: 0.5 B/px is 4× smaller than
RGB565 and 2× smaller than A8; 16 alpha levels are visually plenty
for text antialiasing at 410 px. RGB565 would also bake in the
background colour.

Text is shaped on the host: Pillow + libraqm (HarfBuzz shaping +
FriBidi bidi), Vazirmatn, `direction="rtl", language="fa"`,
word-wrapped on shaped widths, lines right-aligned, tight-cropped.

## Format 4 — palette + RLE (avatar frames)

Payload: u8 npal (≤16), npal×u16le RGB565 palette (index 0 =
transparent, skipped), then `(count u8, index u8)` RLE pairs over
row-major pixels, counts split at 255. Flat-colour cartoon frames
compress ~14× vs raw indexed-8 and ~27× vs RGB565. The loader
stream-decodes from FAT/XIP through the cluster chain — the whole
container is never malloc'd (stock small heap cannot hold it; only
the ≤256 B offset table is allocated).

## Container `MUD1` (`W1DAT.BIN`)

`MUD1`, u16 version=1, u16 count, u32 offsets[count] (from container
start), then records, each 4-byte aligned. Installed next to
`W1A00.BIN`/`W1LOAD.BIN` in the 4 MiB FAT12 app volume
(`reverse/inject-fat.py`); loader reads it lazily on first
`data_blit`/`data_info`.

## Loader Api extension (private, table abi_minor 1)

Appended after the original 72-byte ABI-1.0 table; old offsets
unchanged, old apps unaffected (verified: prototype app runs on the
new loader). Package-header `abi_minor` stays **0** — both the
upstream validator (`validateWp1App`) and our loader's
`wp2a_validate` reject anything else.

| offset | entry | signature |
|---:|---|---|
| +72 | `blit_a4` | `(x,y,w,h,data,fg) -> i32` mask from app memory (future BLE chunks) |
| +76 | `data_blit` | `(index,x,y,fg) -> i32` record from W1DAT.BIN; fg=0 → record fg (A4 only) |
| +80 | `data_info` | `(index,&w,&h) -> i32` |

## Measured sizes (2026-12-25, `out/manifest.json`)

Avatar frames 340×380, 10 frames (idle, blink, listen×2, think×2,
speak×2, muted, error):

| | per frame | 10 frames |
|---|---:|---:|
| PAL-RLE record (wire) | 8,427–11,313 B (avg 9,492) | 94,920 B |
| raw indexed-8 | 129,200 B | 1,292,000 B |
| raw palette-4 | 64,600 B | 646,000 B |
| RGB565 | 258,424 B | 2,584,240 B |

Persian text records (A4): captions 1,416–3,984 B; history block
317×134 = 21,330 B (zlib-9 of payload would be 3,699 B — compression
is a future wire option, loader v1 is raw); notes block 17,042 B.
Whole Charm container: **157,384 B** (RGB565 equivalent 2,832,158 B).
Bubbles set (superseded UI, kept as artifact): container 30,820 B;
user bubble 262×29 = 3,823 B, Muse bubble 289×105 = 15,249 B —
alone nearly the whole 16 KiB app allowance, which is why bitmaps
live in the NOR data file, not the app image (app image is 1,780 B).

## BLE transfer math (effective rate, raw records, no overhead)

| payload | 10 KB/s | 30 KB/s | 80 KB/s |
|---|---:|---:|---:|
| one avatar frame (~9.5 KB) | 0.95 s | 0.32 s | 0.12 s |
| one caption (~3 KB) | 0.30 s | 0.10 s | 0.04 s |
| answer subtitle (~4 KB) | 0.40 s | 0.13 s | 0.05 s |
| history block (21.3 KB) | 2.13 s | 0.71 s | 0.27 s |
| whole Charm container (157 KB) | 15.7 s | 5.2 s | 2.0 s |

Conclusion: **pre-install avatar frames** (and static captions) in
the NOR data file — streaming animation frames over BLE tops out at
~3 fps even at 30 KB/s. BLE only needs to carry per-reply caption /
subtitle records (~4 KB, ≤0.4 s worst case), optionally zlib/RLE
compressed later (~4× smaller for text). A one-time container sync
(2–16 s) is feasible for asset updates.
