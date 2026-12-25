#!/usr/bin/env python3
"""Original elderly-scientist avatar frames for Muse Charm UI (WP1).

Drawn with PIL at 2x, downscaled, quantised to a fixed 16-colour
palette (index 0 = transparent).  Flat colours + row RLE make each
340x380 frame a few KB (see FORMAT.md) -- pre-installed in W1DAT.BIN,
no BLE streaming needed for the face itself.

Generic character by design: spiky pale hair, glasses, lab coat.
Not traced from any existing character artwork.
"""
import math

from PIL import Image, ImageDraw

W, H = 340, 380
SS = 2  # supersample factor

# index: name -> RGB.  Index 0 is transparent in the wire format.
PALETTE = [
    (0, 0, 0),          # 0 transparent
    (242, 196, 155),    # 1 skin
    (217, 158, 111),    # 2 skin shadow
    (191, 227, 234),    # 3 hair (pale cyan-grey)
    (143, 184, 196),    # 4 hair shadow
    (244, 246, 248),    # 5 lab coat
    (201, 210, 217),    # 6 coat shadow
    (31, 138, 140),     # 7 shirt teal
    (27, 36, 48),       # 8 dark (eyes, glasses, outline)
    (255, 255, 255),    # 9 white (eye white, teeth)
    (255, 180, 0),      # 10 amber accent
    (230, 59, 46),      # 11 red
    (46, 204, 113),     # 12 green
    (53, 196, 220),     # 13 cyan
    (122, 46, 46),      # 14 mouth
    (138, 148, 166),    # 15 grey
]
(SKIN, SKIN_SH, HAIR, HAIR_SH, COAT, COAT_SH, SHIRT, DARK, WHITE,
 AMBER, RED, GREEN, CYAN, MOUTH, GREY) = range(1, 16)


def _quantize(img):
    """RGBA -> P-mode image using PALETTE, index 0 transparent."""
    pal_img = Image.new("P", (1, 1))
    flat = []
    for rgb in PALETTE:
        flat += list(rgb)
    flat += [0] * (768 - len(flat))
    pal_img.putpalette(flat)
    alpha = img.split()[3]
    q = img.convert("RGB").quantize(palette=pal_img, dither=Image.NONE)
    # quantize may pick index 0 for near-black; remap those to DARK,
    # then stamp transparency from alpha.
    px = q.load()
    apx = alpha.load()
    for y in range(H):
        for x in range(W):
            if apx[x, y] < 128:
                px[x, y] = 0
            elif px[x, y] == 0:
                px[x, y] = DARK
    q.putpalette(flat)
    return q


def draw_avatar(variant):
    """variant: idle|blink|listen_a|listen_b|think_a|think_b|
    speak_a|speak_b|muted|error  -> P-mode 340x380 image."""
    img = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def C(idx):
        return PALETTE[idx] + (255,)

    def box(x0, y0, x1, y1):
        return [x0 * SS, y0 * SS, x1 * SS, y1 * SS]

    def pts(seq):
        return [(x * SS, y * SS) for x, y in seq]

    hair = GREY if variant == "error" else HAIR
    hair_sh = GREY if variant == "error" else HAIR_SH

    # ---- state accessories behind head ----
    if variant in ("listen_a", "listen_b"):
        r = 118 if variant == "listen_a" else 132
        for side in (-1, 1):
            cx = 170 + side * 6
            d.arc(box(cx - r, 150 - r, cx + r, 150 + r),
                  start=115 if side < 0 else -65,
                  end=245 if side < 0 else 65, fill=C(CYAN), width=6 * SS)
        if variant == "listen_b":  # waveform bars low on both sides
            for i, bh in enumerate((14, 26, 18)):
                d.rounded_rectangle(box(18 + i * 14, 300 - bh, 28 + i * 14, 300),
                                    radius=5 * SS, fill=C(CYAN))
                d.rounded_rectangle(box(312 - i * 14, 300 - bh, 322 - i * 14, 300),
                                    radius=5 * SS, fill=C(CYAN))
    if variant in ("speak_a", "speak_b"):
        col = GREEN if variant == "speak_a" else AMBER
        r = 96 if variant == "speak_a" else 84
        for side in (-1, 1):
            cx = 170
            d.arc(box(cx - r, 226 - r, cx + r, 226 + r),
                  start=140 if side < 0 else -40,
                  end=220 if side < 0 else 40, fill=C(col), width=6 * SS)

    # ---- lab coat + shirt ----
    d.polygon(pts([(52, 380), (70, 296), (116, 262), (224, 262),
                   (270, 296), (288, 380)]), fill=C(COAT))
    d.polygon(pts([(136, 266), (204, 266), (170, 336)]), fill=C(SHIRT))
    d.polygon(pts([(116, 262), (140, 264), (170, 336), (150, 380),
                   (118, 380), (104, 300)]), fill=C(COAT_SH))
    d.polygon(pts([(224, 262), (200, 264), (170, 336), (190, 380),
                   (222, 380), (236, 300)]), fill=C(COAT_SH))
    # pocket + pen + buttons
    d.rounded_rectangle(box(222, 322, 258, 356), radius=4 * SS,
                        outline=C(COAT_SH), width=3 * SS)
    d.rectangle(box(246, 308, 253, 330), fill=C(AMBER))
    for by in (348, 366):
        d.ellipse(box(163, by - 4, 177, by + 4), fill=C(DARK))

    # ---- neck, ears, head ----
    d.rectangle(box(150, 232, 190, 276), fill=C(SKIN_SH))
    d.ellipse(box(84, 162, 114, 212), fill=C(SKIN))
    d.ellipse(box(226, 162, 256, 212), fill=C(SKIN))
    d.ellipse(box(94, 54, 246, 254), fill=C(SKIN))

    # ---- spiky hair: zigzag band over the top/sides of the head ----
    spikes = []
    n = 13
    for i in range(n + 1):
        t = i / n
        ang = math.pi * (1.08 - 1.16 * t)      # left side -> right side
        cx, cy = 170, 146
        rx, ry = 84, 98
        tip = 26 if i % 2 == 0 else 6
        spikes.append((cx + (rx + tip) * math.cos(ang),
                       cy - (ry + tip) * math.sin(ang) + 8))
    inner = []
    for i in range(n, -1, -1):
        t = i / n
        ang = math.pi * (1.08 - 1.16 * t)
        inner.append((170 + 76 * math.cos(ang),
                      146 - 88 * math.sin(ang) + 26))
    d.polygon(pts(spikes + inner), fill=C(hair))
    # side tufts
    d.polygon(pts([(92, 128), (70, 176), (96, 168), (84, 206), (104, 196),
                   (102, 140)]), fill=C(hair))
    d.polygon(pts([(248, 128), (270, 176), (244, 168), (256, 206),
                   (236, 196), (238, 140)]), fill=C(hair))
    # hair shading strokes
    for hx, hy in ((128, 62), (170, 50), (212, 62)):
        d.line(pts([(hx - 12, hy + 16), (hx, hy), (hx + 12, hy + 16)]),
               fill=C(hair_sh), width=4 * SS)

    # forehead wrinkles
    for wy in (112, 124):
        d.arc(box(132, wy - 14, 208, wy + 14), start=20, end=160,
              fill=C(SKIN_SH), width=3 * SS)

    # ---- eyebrows ----
    brow_y = {"listen_a": 118, "listen_b": 118, "muted": 128,
              "error": 128}.get(variant, 124)
    tilt = 6 if variant in ("muted", "error") else 0
    if variant in ("think_a", "think_b"):  # one raised
        d.line(pts([(112, brow_y - 6), (162, brow_y - 10)]),
               fill=C(hair_sh), width=8 * SS)
        d.line(pts([(178, brow_y + 2), (228, brow_y - 2)]),
               fill=C(hair_sh), width=8 * SS)
    else:
        d.line(pts([(112, brow_y + tilt), (162, brow_y - tilt)]),
               fill=C(hair_sh), width=8 * SS)
        d.line(pts([(178, brow_y - tilt), (228, brow_y + tilt)]),
               fill=C(hair_sh), width=8 * SS)

    # ---- eyes + glasses ----
    eye_c = [(137, 156), (203, 156)]
    pupil_off = {
        "think_a": (-7, -8), "think_b": (7, -8),
        "listen_a": (0, 0), "listen_b": (0, 0),
    }.get(variant, (0, 0))
    for ex, ey in eye_c:
        if variant == "blink":
            d.arc(box(ex - 17, ey - 12, ex + 17, ey + 12), start=15,
                  end=165, fill=C(DARK), width=5 * SS)
        elif variant == "error":
            for sgn in (-1, 1):
                d.line(pts([(ex - 11, ey - 11 * sgn), (ex + 11, ey + 11 * sgn)]),
                       fill=C(DARK), width=6 * SS)
        else:
            d.ellipse(box(ex - 18, ey - 16, ex + 18, ey + 16), fill=C(WHITE))
            pr = 9 if variant.startswith("listen") else 7
            px_, py_ = ex + pupil_off[0], ey + pupil_off[1]
            d.ellipse(box(px_ - pr, py_ - pr, px_ + pr, py_ + pr),
                      fill=C(DARK))
            d.ellipse(box(px_ - 3, py_ - 6, px_ + 2, py_ - 1), fill=C(WHITE))
            if variant == "muted":  # heavy eyelid
                d.chord(box(ex - 18, ey - 16, ex + 18, ey + 16), start=180,
                        end=360, fill=C(SKIN_SH))
    for ex, ey in eye_c:
        d.ellipse(box(ex - 31, ey - 31, ex + 31, ey + 31),
                  outline=C(DARK), width=5 * SS)
    d.line(pts([(168, 150), (172, 150)]), fill=C(DARK), width=5 * SS)
    d.line(pts([(106, 148), (92, 142)]), fill=C(DARK), width=5 * SS)
    d.line(pts([(234, 148), (248, 142)]), fill=C(DARK), width=5 * SS)

    # ---- nose + cheek lines ----
    d.ellipse(box(157, 172, 183, 206), fill=C(SKIN))
    d.arc(box(157, 172, 183, 206), start=300, end=240, fill=C(SKIN_SH),
          width=4 * SS)
    d.arc(box(112, 188, 146, 226), start=300, end=80, fill=C(SKIN_SH),
          width=3 * SS)
    d.arc(box(194, 188, 228, 226), start=100, end=240, fill=C(SKIN_SH),
          width=3 * SS)

    # ---- mouth ----
    if variant == "speak_a":       # open, teeth + tongue
        d.ellipse(box(144, 206, 196, 246), fill=C(MOUTH))
        d.rectangle(box(150, 208, 190, 220), fill=C(WHITE))
        d.ellipse(box(156, 228, 184, 246), fill=C(RED))
    elif variant.startswith("listen"):   # small attentive 'o'
        d.ellipse(box(160, 216, 180, 236), fill=C(MOUTH))
    elif variant.startswith("think"):    # pursed, offset
        d.line(pts([(152, 230), (182, 226)]), fill=C(MOUTH), width=6 * SS)
    elif variant == "muted":
        d.line(pts([(148, 228), (192, 228)]), fill=C(MOUTH), width=6 * SS)
    elif variant == "error":       # frown
        d.arc(box(146, 214, 194, 252), start=200, end=340, fill=C(MOUTH),
              width=6 * SS)
    else:                          # idle/blink/speak_b smile
        d.arc(box(144, 202, 196, 242), start=25, end=155, fill=C(MOUTH),
              width=6 * SS)

    # ---- badges / thinking dots ----
    if variant.startswith("think"):
        sizes = (6, 9, 13) if variant == "think_a" else (13, 9, 6)
        for i, r in enumerate(sizes):
            cx, cy = 242 + i * 28, 96 - i * 20
            d.ellipse(box(cx - r, cy - r, cx + r, cy + r), fill=C(AMBER))
    if variant == "muted":
        d.ellipse(box(262, 22, 318, 78), outline=C(RED), width=7 * SS)
        d.line(pts([(272, 68), (308, 32)]), fill=C(RED), width=7 * SS)
    if variant == "error":
        d.ellipse(box(262, 22, 318, 78), fill=C(RED))
        for sgn in (-1, 1):
            d.line(pts([(278, 50 - 12 * sgn), (302, 50 + 12 * sgn)]),
                   fill=C(WHITE), width=7 * SS)

    img = img.resize((W, H), Image.LANCZOS)
    return _quantize(img)


FRAMES = ["idle", "blink", "listen_a", "listen_b", "think_a", "think_b",
          "speak_a", "speak_b", "muted", "error"]

if __name__ == "__main__":
    sheet = Image.new("RGB", (W * 5, H * 2), (10, 12, 18))
    for i, name in enumerate(FRAMES):
        fr = draw_avatar(name).convert("RGBA")
        sheet.paste(fr, ((i % 5) * W, (i // 5) * H), fr)
    sheet.save("out/avatar-sheet.png")
    print("wrote out/avatar-sheet.png", sheet.size)
