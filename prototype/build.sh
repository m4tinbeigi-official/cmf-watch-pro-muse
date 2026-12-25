#!/usr/bin/env bash
# Build + pack the WP1 Muse prototype. Local only; no watch contact.
# Requires: cargo (rustup, thumbv7em-none-eabi), llvm-objcopy, python3.
# Packaging reuses cmf-watch-sdk's wp2apps.package (MIT) read-only.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.cargo/bin:$PATH"
OBJCOPY=$(command -v llvm-objcopy || command -v llvm-objcopy-23)
mkdir -p build
(cd muse-wp1 && CARGO_TARGET_DIR="$PWD/../build/muse-target" cargo build --release)
ELF=build/muse-target/thumbv7em-none-eabi/release/muse-wp1
"$OBJCOPY" -O binary --set-section-flags .data=alloc,load,contents "$ELF" build/muse-wp1.bin
python3 - <<'EOF'
import sys
sys.path.insert(0, '../cmf-watch-sdk/src')
from wp2apps import package

image = open('build/muse-wp1.bin', 'rb').read()
elf = open('build/muse-target/thumbv7em-none-eabi/release/muse-wp1', 'rb').read()
entry = package.check_elf(image, elf)
minor = package.abi_minor(image, elf)
relocs = package.relocations(elf)
assert len(image) <= 16 * 1024, f'image {len(image)} exceeds WP1 16 KiB allowance'
assert minor == 0, f'abi_minor {minor} would be rejected by the WP1 loader'
data = package.pack(image, name='muse', version=1, entry=entry,
                    relocs=relocs, abi_minor=minor)
open('build/muse.wp2app', 'wb').write(data)
p = package.parse(data)  # round-trip: header/body CRCs, bounds
print(f'image={len(image)}B entry={entry} relocs={len(relocs)} '
      f'package={len(data)}B kind={p.kind} abi={p.abi} abi_minor={p.abi_minor} name={p.name}')
EOF
ls -la build/muse-wp1.bin build/muse.wp2app
