#!/usr/bin/env python3
"""Host (phone-side) Persian text renderer for Muse on WP1.

Renders Persian text with Vazirmatn, correctly shaped (joined letters)
and RTL-ordered via Pillow + libraqm (HarfBuzz shaping + FriBidi),
word-wraps to a pixel width, and emits a compact A4 alpha-mask bitmap
record (MUB1) that the watch loader blits over any background colour.
A set of records can be bundled into a MUD1 container (installed in the
emulator NOR app volume as W1DAT.BIN; the same record bytes are what a
future BLE channel would deliver one by one).  See FORMAT.md.

Usage:
  render_fa.py --demo                 # build out/W1DAT.BIN + manifest + preview
  render_fa.py "متن فارسی" [-o out.mub] [--width 308] [--size 26] [--bold]
                                       [--fg FFFFFF] [--preview out.png]
"""
import argparse
import json
import struct
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

HERE = Path(__file__).resolve().parent
FONTS = HERE / "fonts"
OUT = HERE / "out"

REC_MAGIC = b"MUB1"
CONT_MAGIC = b"MUD1"
FMT_A4 = 1          # 4-bit alpha, high nibble first, stride = ceil(w/2)
FMT_PAL_RLE = 4     # palette (<=16 RGB565, idx0=transparent) + (count,idx) RLE
REC_HEADER = 24     # see FORMAT.md
BLE_RATES = (10_000, 30_000, 80_000)  # effective bytes/s scenarios


def rgb565(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def load_font(size, bold=False):
    if not features.check("raqm"):
        raise SystemExit("Pillow built without libraqm: cannot shape Persian")
    name = "Vazirmatn-Bold.ttf" if bold else "Vazirmatn-Regular.ttf"
    return ImageFont.truetype(str(FONTS / name), size,
                              layout_engine=ImageFont.Layout.RAQM)


def text_w(draw, text, font):
    return draw.textlength(text, font=font, direction="rtl", language="fa")


def wrap(draw, text, font, max_w):
    """Greedy word wrap on shaped widths. Words longer than max_w are
    kept whole on their own line (caller sees w > max_w in manifest)."""
    lines = []
    for para in text.split("\n"):
        lines += _wrap_para(draw, para, font, max_w)
    return lines


def _wrap_para(draw, text, font, max_w):
    lines, cur = [], ""
    for word in text.split():
        cand = f"{cur} {word}".strip()
        if cur and text_w(draw, cand, font) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def render_mask(text, max_w=308, size=26, bold=False):
    """Return (PIL 'L' alpha image, list-of-lines). Lines are drawn
    right-aligned (RTL) inside a tight-cropped canvas."""
    font = load_font(size, bold)
    probe = ImageDraw.Draw(Image.new("L", (8, 8)))
    lines = wrap(probe, text, font, max_w)
    widths = [text_w(probe, ln, font) for ln in lines]
    pad = 2
    w = int(max(widths) + 0.999) + 2 * pad
    pitch = round(size * 1.5)
    ascent, descent = font.getmetrics()
    canvas = Image.new("L", (w, pitch * (len(lines) - 1) + ascent + descent), 0)
    d = ImageDraw.Draw(canvas)
    for i, ln in enumerate(lines):
        # anchor 'ra': right edge at x, ascender top at y.  RAQM shapes
        # and bidi-orders the run; the glyphs land joined, RTL.
        d.text((w - pad, i * pitch), ln, font=font, fill=255,
               direction="rtl", language="fa", anchor="ra")
    bbox = canvas.getbbox()
    if bbox is None:
        raise ValueError(f"text rendered empty: {text!r}")
    # keep 1px breathing room so blit never clips antialiasing
    x0 = max(0, bbox[0] - 1); y0 = max(0, bbox[1] - 1)
    x1 = min(w, bbox[2] + 1); y1 = min(canvas.height, bbox[3] + 1)
    return canvas.crop((x0, y0, x1, y1)), lines


def pack_a4(mask):
    w, h = mask.size
    px = mask.load()
    stride = (w + 1) // 2
    out = bytearray(stride * h)
    for y in range(h):
        row = y * stride
        for x in range(w):
            a = (px[x, y] + 8) // 17          # 0..255 -> 0..15
            if x & 1:
                out[row + x // 2] |= a
            else:
                out[row + x // 2] |= a << 4
    return bytes(out)


def packbits(data):
    """Reference RLE size only (not used on the wire in v1)."""
    out = bytearray()
    i = 0
    while i < len(data):
        run = 1
        while i + run < len(data) and data[i + run] == data[i] and run < 128:
            run += 1
        if run >= 3:
            out += bytes([257 - run, data[i]])
            i += run
        else:
            start = i
            i += run
            while i < len(data) and i - start < 128:
                r = 1
                while i + r < len(data) and data[i + r] == data[i] and r < 3:
                    r += 1
                if r >= 3:
                    break
                i += r
            lit = data[start:i]
            out.append(len(lit) - 1)
            out += lit
    return bytes(out)


def make_record(text, max_w=308, size=26, bold=False, fg=(255, 255, 255)):
    mask, lines = render_mask(text, max_w, size, bold)
    payload = pack_a4(mask)
    w, h = mask.size
    header = struct.pack("<4sBBBBHHHHII", REC_MAGIC, 1, FMT_A4, 1, 0,
                         w, h, rgb565(*fg), 0, len(payload),
                         zlib.crc32(payload) & 0xFFFFFFFF)
    assert len(header) == REC_HEADER
    return header + payload, mask, lines


def make_record_pal(pimg):
    """P-mode image (palette = avatar.PALETTE, idx0 transparent) ->
    MUB1 fmt4 record: payload = u8 npal, npal*u16le RGB565 palette,
    then (count u8, index u8) RLE pairs over row-major pixels."""
    import avatar as avatar_mod
    w, h = pimg.size
    indices = pimg.tobytes()
    assert len(indices) == w * h and max(indices) < len(avatar_mod.PALETTE)
    payload = bytearray([len(avatar_mod.PALETTE)])
    for rgb in avatar_mod.PALETTE:
        payload += struct.pack("<H", rgb565(*rgb))
    i = 0
    while i < len(indices):
        run = 1
        while i + run < len(indices) and indices[i + run] == indices[i] \
                and run < 255:
            run += 1
        payload += bytes([run, indices[i]])
        i += run
    header = struct.pack("<4sBBBBHHHHII", REC_MAGIC, 1, FMT_PAL_RLE, 2, 0,
                         w, h, 0, 0, len(payload),
                         zlib.crc32(bytes(payload)) & 0xFFFFFFFF)
    return header + bytes(payload)


def size_report_pal(name, record, pimg):
    w, h = pimg.size
    payload = record[REC_HEADER:]
    return {
        "name": name, "kind": "avatar-pal-rle", "w": w, "h": h,
        "record_bytes": len(record),
        "payload_rle_bytes": len(payload),
        "raw_indexed8_bytes": w * h,
        "raw_pal4_bytes": w * h // 2,
        "rgb565_equivalent_bytes": REC_HEADER + w * h * 2,
        "payload_zlib9_of_indexed_bytes": len(zlib.compress(pimg.tobytes(), 9)),
        "ble_seconds_raw_record": {
            f"{r//1000}KB/s": round(len(record) / r, 3) for r in BLE_RATES},
    }


def make_container(records):
    header_len = 8 + 4 * len(records)
    offsets, pos = [], header_len
    body = bytearray()
    for rec in records:
        offsets.append(pos)
        body += rec
        pad = (-len(rec)) % 4
        body += b"\0" * pad
        pos += len(rec) + pad
    head = struct.pack("<4sHH", CONT_MAGIC, 1, len(records))
    head += b"".join(struct.pack("<I", o) for o in offsets)
    return head + bytes(body)


def size_report(name, text, record, mask, lines):
    w, h = mask.size
    payload = record[REC_HEADER:]
    rep = {
        "name": name, "text": text, "lines": lines, "w": w, "h": h,
        "record_bytes": len(record),
        "payload_a4_bytes": len(payload),
        "payload_zlib9_bytes": len(zlib.compress(payload, 9)),
        "payload_packbits_bytes": len(packbits(payload)),
        "rgb565_equivalent_bytes": REC_HEADER + w * h * 2,
        "a8_equivalent_bytes": REC_HEADER + w * h,
        "ble_seconds_raw_record": {
            f"{r//1000}KB/s": round(len(record) / r, 3) for r in BLE_RATES},
    }
    return rep


# Bubbles demo (Milestone A v1, kept as artifact; Charm supersedes).
DEMO = [
    ("header",  "میوز",                                          200,   30,   True,  (255, 180, 0)),
    ("user",    "ساعت چند باید راه بیفتم؟",                      308,   26,   False, (255, 255, 255)),
    ("muse",    "ساعت ۱۹:۳۰ رویداد شروع میشه؛ ۱۸:۴۵ راه بیفت تا سر وقت برسی.",
                                                                 308,   26,   False, (255, 255, 255)),
    ("mic",     "صحبت کن",                                       300,   28,   True,  (255, 255, 255)),
    ("rec",     "دارم گوش میدم…",                                300,   28,   True,  (255, 255, 255)),
    ("play",    "دارم جواب میدم…",                               300,   28,   True,  (255, 255, 255)),
    ("status",  "دکمه رو بزن و حرف بزن",                         340,   22,   False, (173, 173, 173)),
]

# Charm demo: record order is a contract with reverse/app-charm/src/main.rs.
# 0..9 avatar frames, 10..15 state captions, 16..20 history/notes/hint.
CHARM_TEXT = [
    ("cap_idle",   "بزن و صحبت کن",              340, 28, True,  (255, 255, 255)),
    ("cap_listen", "گوش میدم…",                  340, 28, True,  (53, 196, 220)),
    ("cap_think",  "دارم فکر می‌کنم…",           340, 28, True,  (255, 180, 0)),
    ("cap_speak",  "ساعت ۱۹:۳۰ شروع میشه",       360, 26, True,  (46, 204, 113)),
    ("cap_muted",  "صدا قطعه",                   340, 28, True,  (230, 59, 46)),
    ("cap_error",  "آفلاینم، دوباره تلاش کن",    360, 26, True,  (230, 59, 46)),
    ("hist_title", "تاریخچه",                    300, 32, True,  (255, 180, 0)),
    ("hist_body",  "ساعت چند راه بیفتم؟\n۱۹:۳۰ شروع، ۱۸:۴۵ راه بیفت\n"
                   "ایده پست کانال چیه؟\nاز ساعت بنویس، کوتاه و خودمونی",
                                                 356, 24, False, (255, 255, 255)),
    ("notes_title", "یادداشت‌ها",                300, 32, True,  (255, 180, 0)),
    ("notes_body", "پست کانال ساعت ۲۱:۰۰\nتماس با حسن درباره ایونت\n"
                   "خرید قهوه و زنجبیل\nشارژ ساعت یادت نره",
                                                 356, 24, False, (255, 255, 255)),
    ("hint",       "برای برگشت بزن",             340, 22, False, (173, 173, 173)),
]


def _finish(records, reports, preview_items, tag):
    OUT.mkdir(exist_ok=True)
    container = make_container(records)
    (OUT / "W1DAT.BIN").write_bytes(container)
    total = {
        "container_bytes": len(container),
        "records_bytes": sum(len(r) for r in records),
        "rgb565_equivalent_bytes": sum(r["rgb565_equivalent_bytes"]
                                       for r in reports),
        "ble_seconds_container": {
            f"{r//1000}KB/s": round(len(container) / r, 3)
            for r in BLE_RATES},
    }
    manifest = {"set": tag, "items": reports, "total": total}
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    # preview sheet
    label_font = ImageFont.load_default()
    cols = 3 if tag == "charm" else 1
    cell_w = max(im.width for _, im in preview_items) + 16
    rows = (len(preview_items) + cols - 1) // cols
    cell_h = max(im.height for _, im in preview_items) + 24
    sheet = Image.new("RGB", (cell_w * cols, cell_h * rows), (10, 12, 18))
    d = ImageDraw.Draw(sheet)
    for i, ((name, im), rep) in enumerate(zip(preview_items, reports)):
        x = (i % cols) * cell_w + 8
        y = (i // cols) * cell_h + 4
        d.text((x, y), f"{name} {rep['w']}x{rep['h']} {rep['record_bytes']}B",
               font=label_font, fill=(140, 150, 170))
        sheet.paste(im, (x + (cell_w - 16 - im.width) // 2, y + 16),
                    im if im.mode == "RGBA" else None)
    sheet.save(OUT / "preview.png")
    for r in reports:
        extra = (f"zlib={r['payload_zlib9_bytes']}B" if "payload_zlib9_bytes" in r
                 else f"raw8={r['raw_indexed8_bytes']}B")
        print(f"{r['name']:12s} {r['w']:3d}x{r['h']:<3d} "
              f"record={r['record_bytes']:6d}B {extra} "
              f"rgb565={r['rgb565_equivalent_bytes']:6d}B")
    print(f"container W1DAT.BIN ({tag}) = {len(container)} B; BLE: " +
          ", ".join(f"{k} {v}s"
                    for k, v in total["ble_seconds_container"].items()))
    return manifest


def build_demo():
    """Charm set (default): avatar frames + Persian captions/lists."""
    import avatar as avatar_mod
    records, reports, preview = [], [], []
    for name in avatar_mod.FRAMES:
        pimg = avatar_mod.draw_avatar(name)
        rec = make_record_pal(pimg)
        records.append(rec)
        reports.append(size_report_pal(f"avatar_{name}", rec, pimg))
        preview.append((f"avatar_{name}", pimg.convert("RGBA")))
    for name, text, max_w, size, bold, fg in CHARM_TEXT:
        rec, mask, lines = make_record(text, max_w, size, bold, fg)
        records.append(rec)
        rep = size_report(name, text, rec, mask, lines)
        rep["kind"] = "text-a4"
        reports.append(rep)
        tint = Image.new("RGBA", mask.size, fg + (255,))
        tint.putalpha(mask)
        preview.append((name, tint))
    return _finish(records, reports, preview, "charm")


def build_bubbles():
    records, reports, preview = [], [], []
    for name, text, max_w, size, bold, fg in DEMO:
        rec, mask, lines = make_record(text, max_w, size, bold, fg)
        records.append(rec)
        rep = size_report(name, text, rec, mask, lines)
        rep["kind"] = "text-a4"
        reports.append(rep)
        tint = Image.new("RGBA", mask.size, fg + (255,))
        tint.putalpha(mask)
        preview.append((name, tint))
    return _finish(records, reports, preview, "bubbles")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("text", nargs="?", help="Persian text to render")
    ap.add_argument("--demo", action="store_true", help="build Charm W1DAT.BIN")
    ap.add_argument("--bubbles", action="store_true",
                    help="build old bubbles W1DAT.BIN")
    ap.add_argument("-o", "--out", help="output .mub path")
    ap.add_argument("--width", type=int, default=308)
    ap.add_argument("--size", type=int, default=26)
    ap.add_argument("--bold", action="store_true")
    ap.add_argument("--fg", default="FFFFFF", help="RRGGBB")
    ap.add_argument("--preview", help="also write a preview PNG")
    args = ap.parse_args()
    if args.demo:
        build_demo()
        return
    if args.bubbles:
        build_bubbles()
        return
    if not args.text:
        ap.error("give text or --demo")
    fg = tuple(int(args.fg[i:i + 2], 16) for i in (0, 2, 4))
    rec, mask, lines = make_record(args.text, args.width, args.size,
                                   args.bold, fg)
    out = Path(args.out) if args.out else OUT / "bubble.mub"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(rec)
    if args.preview:
        img = Image.new("RGB", (mask.width + 32, mask.height + 32), (18, 20, 28))
        img.paste(Image.new("RGB", mask.size, fg), (16, 16), mask)
        img.save(args.preview)
    print(json.dumps(size_report("bubble", args.text, rec, mask, lines),
                     ensure_ascii=False, indent=2))
    print(f"wrote {out} ({len(rec)} B)")


if __name__ == "__main__":
    main()
