#!/usr/bin/env python3
"""Pack muse-charm image into a WP2A package (abi_minor 0, <=16 KiB)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "../../cmf-watch-sdk/src"))
from wp2apps import package  # noqa: E402

image = (HERE / "../build/muse-charm.bin").read_bytes()
elf = (HERE / "../build/app-fa-target/thumbv7em-none-eabi/release/muse-charm").read_bytes()
entry = package.check_elf(image, elf)
minor = package.abi_minor(image, elf)
relocs = package.relocations(elf)
assert len(image) <= 16 * 1024, f"image {len(image)} exceeds WP1 16 KiB allowance"
assert minor == 0, f"package abi_minor {minor} rejected by WP1 validator"
data = package.pack(image, name="musecharm", version=1, entry=entry,
                    relocs=relocs, abi_minor=minor)
(HERE / "../build/muse-charm.wp2app").write_bytes(data)
p = package.parse(data)
print(f"muse-charm: image={len(image)}B entry={entry} relocs={len(relocs)} "
      f"package={len(data)}B kind={p.kind} abi={p.abi} "
      f"abi_minor={p.abi_minor} name={p.name}")
