# Vazirmatn font assets (not committed)

Caption rendering expects, at build time:

- `Vazirmatn-Bold.ttf`
- `Vazirmatn-Regular.ttf`

in this directory. The font is Vazirmatn by Saber Rastikerdar,
SIL Open Font License 1.1 (license text: `phone-stub/fonts/OFL.txt`
in the project root). Font binaries are deliberately not committed
to this repository.

Get them either way:

1. From the project checkout (same files the emulator renderer uses):

   ```sh
   companion/tools/fetch-vazirmatn.sh
   ```

2. Or download the official release from
   https://github.com/rastikerdar/vazirmatn and copy the Bold and
   Regular TTFs here.

Without the assets the app still builds and runs; captions fall back
to the system font (Persian still shapes correctly, glyphs differ
from the emulator screenshots) and the log says so.
