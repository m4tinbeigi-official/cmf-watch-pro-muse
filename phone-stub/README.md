# phone-stub — host-side renderer for Muse on WP1

Stands in for the future phone companion: renders Persian text
(Vazirmatn, shaped RTL) and avatar frames to compact bitmap records
the watch loader blits. Format: `FORMAT.md`. Font: `fonts/README.md`.

```sh
python3 render_fa.py --demo      # Charm set -> out/W1DAT.BIN + manifest.json + preview.png
python3 render_fa.py --bubbles   # superseded chat-bubbles set (artifact)
python3 render_fa.py "ساعت چند باید راه بیفتم؟" --preview out/single.png
python3 avatar.py                # avatar contact sheet -> out/avatar-sheet.png
```

Requires Pillow built with libraqm (HarfBuzz+FriBidi) — checked at
runtime; without it Persian shaping would be wrong, so it refuses.
`avatar.py` draws the original elderly-scientist character frames
(340×380, 16-colour palette); `render_fa.py` packs them as
palette+RLE records and text as A4 alpha-mask records into the
`MUD1` container installed in the emulator NOR as `W1DAT.BIN`.
