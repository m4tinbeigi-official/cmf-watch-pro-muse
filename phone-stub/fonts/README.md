# Vazirmatn font — source & license

- `Vazirmatn[wght].ttf` — official variable font, downloaded
  2026-12-25 from the Google Fonts repository:
  `https://raw.githubusercontent.com/google/fonts/main/ofl/vazirmatn/Vazirmatn%5Bwght%5D.ttf`
  sha256 `696249a2c74b39ffdef55de4df2809c5b639d3ff80d618d8160a095d2fd49dca`
- `Vazirmatn-Regular.ttf` / `Vazirmatn-Bold.ttf` — static instances
  (wght 400/700) produced locally with fontTools varLib instancer
  for deterministic Pillow rendering.
- `Vazirmatn-Arabic.ttf` — converted with fontTools/brotli from the
  reference subset woff2 in the tracker Space project
  (`vazirmatn-arabic.woff2`, read-only). Kept for provenance; NOT
  used for rendering: the Arabic subset lacks `:` , `…` and Latin,
  and merging subsets fails on the variable-font tables. The full
  official font above covers Persian digits, `؟ ، ؛ : …` and Latin.
- License: SIL Open Font License 1.1 — see `OFL.txt` (downloaded
  from the same directory). Copyright 2015 The Vazirmatn Project
  Authors (https://github.com/rastikerdar/vazirmatn).
