#!/usr/bin/env python3
"""Host-side preview render of the WP1 Muse prototype.

Mirrors the layout constants and draw() logic in muse-wp1/src/main.rs
(rectangles + 16px-cell text) so the exact 410x502 layout can be eyeballed
without the WP1 emulator. This is a preview, NOT emulator execution:
glyph shapes differ from the watch's legacy 8x8-at-2x font.
"""
from PIL import Image, ImageDraw, ImageFont

W, H = 410, 502
BG, PANEL, USER_BG, CLAUDE_BG = 0x0861, 0x10A2, 0x245F, 0x2945
ACCENT, TEXT, MUTED, BTN_BG = 0xFD20, 0xFFFF, 0xAD55, 0x18C3
HEADER_H = 56
USER_X, USER_Y, USER_W, USER_H = 70, 76, 324, 64
CLAUDE_X, CLAUDE_Y, CLAUDE_W, CLAUDE_H = 16, 156, 324, 150
STATUS_Y = 318
BTN_X, BTN_W, BTN_H = 16, 378, 44
BTN_Y = [344, 396, 448]

PROMPTS = [
    ("1  Event tonight?", ["What time is the", "event tonight?"],
     ["The event starts at", "19:30. Leave by", "18:45 to arrive",
      "with time to spare."]),
    ("2  Channel post idea", ["Give me a channel", "post idea"],
     ["Post the CMF watch", "hack: Muse UI on a", "410x502 canvas,",
      "16 KiB, no phone app", "yet."]),
    ("3  Tehran weather", ["Tehran weather", "tomorrow?"],
     ["Sunny, 24C high,", "9C low. Light wind", "from the west in",
      "the afternoon."]),
]

FONT = ImageFont.truetype(
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 16)


def rgb(c):
    return (((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63,
            (c & 31) * 255 // 31)


def render(selected, revealed, streaming):
    img = Image.new("RGB", (W, H), rgb(BG))
    d = ImageDraw.Draw(img)

    def rect(x, y, w, h, c):
        d.rectangle([x, y, x + w - 1, y + h - 1], fill=rgb(c))

    def text(x, y, s, c):
        for i, ch in enumerate(s):  # one glyph per 16px cell, as on watch
            d.text((x + 16 * i + 2, y), ch, font=FONT, fill=rgb(c))

    label, ask, answer = PROMPTS[selected]
    rect(0, 0, W, HEADER_H, PANEL)
    rect(0, HEADER_H, W, 3, ACCENT)
    text(16, 8, "Muse", TEXT)
    text(346, 8, "WP1", MUTED)
    text(16, 32, "on-watch prototype", MUTED)
    rect(USER_X, USER_Y, USER_W, USER_H, USER_BG)
    text(USER_X + 16, USER_Y + 12, ask[0], TEXT)
    text(USER_X + 16, USER_Y + 36, ask[1], TEXT)
    rect(CLAUDE_X, CLAUDE_Y, CLAUDE_W, CLAUDE_H, CLAUDE_BG)
    text(CLAUDE_X + 16, CLAUDE_Y + 12, "Muse", ACCENT)
    left = revealed
    for i, line in enumerate(answer):
        if left == 0:
            break
        text(CLAUDE_X + 16, CLAUDE_Y + 40 + 20 * i, line[:left], TEXT)
        left = max(0, left - (len(line) + 1))
    if streaming:
        text(CLAUDE_X + 16, CLAUDE_Y + CLAUDE_H - 24, "...", ACCENT)
    text(16, STATUS_Y, "Streaming..." if streaming else "Tap a prompt", MUTED)
    for i, (lab, _, _) in enumerate(PROMPTS):
        y = BTN_Y[i]
        if i == selected:
            rect(BTN_X, y, BTN_W, BTN_H, ACCENT)
            rect(BTN_X + 2, y + 2, BTN_W - 4, BTN_H - 4, BTN_BG)
        else:
            rect(BTN_X, y, BTN_W, BTN_H, BTN_BG)
        text(BTN_X + 16, y + 14, lab, TEXT)
    return img


if __name__ == "__main__":
    full = sum(len(l) + 1 for l in PROMPTS[0][2])
    render(0, full, False).save("preview.png")
    render(0, full, False).resize((W * 2, H * 2), Image.NEAREST).save(
        "preview_2x.png")
    render(1, 34, True).save("preview-streaming.png")
    print("wrote preview.png preview_2x.png preview-streaming.png (410x502)")
