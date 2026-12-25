#!/usr/bin/env bash
# Build + pack the WP1 Muse Persian app. Emulator only; no watch contact.
# Mirrors ../../prototype/build.sh; output ../build/muse-fa.wp2app.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.cargo/bin:$PATH"
OBJCOPY=$(command -v llvm-objcopy || command -v llvm-objcopy-23)
mkdir -p ../build
CARGO_TARGET_DIR="$PWD/../build/app-fa-target" cargo build --release
ELF=../build/app-fa-target/thumbv7em-none-eabi/release/muse-fa
"$OBJCOPY" -O binary --set-section-flags .data=alloc,load,contents "$ELF" ../build/muse-fa.bin
python3 pack.py
ls -la ../build/muse-fa.bin ../build/muse-fa.wp2app
