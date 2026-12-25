#!/usr/bin/env python3
"""Build WP1 shim + loader, patch stock app.bin, install NOR image.

Emulator only.  Inputs (read-only): ../emulator-work/fixtures/{app,nor}.bin,
../prototype/build/muse.wp2app, upstream installer in
../cmf-watch-utils/emulator/web/wp1-app-storage.mjs (via install-nor.mjs).
Outputs under build/.  Clones are never modified.
"""
import hashlib
import struct
import subprocess
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = HERE / "build"
BUILD.mkdir(exist_ok=True)

CLANG = "clang-23"
CFLAGS = ["--target=thumbv7em-none-eabi", "-mcpu=cortex-m4", "-mthumb",
          "-Os", "-ffreestanding", "-fno-builtin", "-fno-exceptions",
          "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
          "-Wall", "-Wextra", "-Wno-unused-function"]
SHIM_BASE = 0x1019B880
SHIM_BUDGET = 0x1A0000 - 0x19B880  # 18304


def run(cmd):
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], check=True)


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def nm_symbols(elf):
    out = subprocess.run(["llvm-nm-23", str(elf)], check=True,
                         capture_output=True, text=True).stdout
    syms = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3:
            try:
                syms[parts[2]] = int(parts[0], 16)
            except ValueError:
                pass
    return syms


def build_shim(name, extra_defs):
    elf = BUILD / f"{name}.elf"
    binary = BUILD / f"{name}.bin"
    run([CLANG, *CFLAGS, *extra_defs, "-nostdlib",
         "-fuse-ld=lld-23", f"-Wl,-T,{HERE}/shim/shim.ld",
         "-o", elf, HERE / "shim/shim.c"])
    run(["llvm-objcopy-23", "-O", "binary", elf, binary])
    size = binary.stat().st_size
    syms = nm_symbols(elf)
    handler = syms["shim_handler"]
    print(f"{name}: {size} B (budget {SHIM_BUDGET}), handler {handler:#x}, "
          f"sha256 {sha256(binary)}")
    assert size <= SHIM_BUDGET, "shim over budget"
    assert SHIM_BASE <= handler < SHIM_BASE + size
    return binary, handler


def patch_app(shim_bin, handler, out_name):
    """Append shim at file 0x19b880, hijack calc_view handler, fix ACTH."""
    app = bytearray((ROOT / "emulator-work/fixtures/app.bin").read_bytes())
    assert len(app) == 0x19B880, hex(len(app))
    # verify calc_view record 103 before touching it
    rec = 0x37198 + 103 * 24
    name_ptr, old_handler = struct.unpack_from("<II", app, rec)
    view_id = struct.unpack_from("<H", app, rec + 0x10)[0]
    name = bytes(app[name_ptr - 0x10000000:]).split(b"\0")[0]
    assert name == b"calc_view" and view_id == 148, (name, view_id)
    assert old_handler == 0x1007FDBD, hex(old_handler)
    shim = Path(shim_bin).read_bytes()
    app += shim
    while len(app) % 4:
        app.append(0)
    assert len(app) <= 0x1A0000
    struct.pack_into("<I", app, rec + 4, handler | 1)
    # ACTH: body length, then body checksum, then header checksum
    body_len = len(app) - 512
    struct.pack_into("<I", app, 0x18, body_len)

    def sum32(data):
        return sum(struct.unpack(f"<{len(data)//4}I", data)) & 0xFFFFFFFF

    struct.pack_into("<I", app, 0x1C,
                     (0xFFFFFFFF - sum32(bytes(app[512:]))) & 0xFFFFFFFF)
    struct.pack_into("<I", app, 0x20, 0)
    struct.pack_into("<I", app, 0x20,
                     (0xFFFFFFFF - sum32(bytes(app[:512]))) & 0xFFFFFFFF)
    assert sum32(bytes(app[:512])) == 0xFFFFFFFF
    assert (sum32(bytes(app[512:])) +
            struct.unpack_from("<I", app, 0x1C)[0]) & 0xFFFFFFFF == 0xFFFFFFFF
    out = BUILD / out_name
    out.write_bytes(app)
    print(f"{out_name}: {len(app)} B sha256 {sha256(out)}")
    return out


# ---------------- loader ----------------

def parse_elf_relocs(elf_path):
    """Return sorted R_ARM_ABS32 offsets (against non-ABS symbols)."""
    data = Path(elf_path).read_bytes()
    assert data[:4] == b"\x7fELF" and data[4] == 1 and data[5] == 1
    e_shoff = struct.unpack_from("<I", data, 0x20)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 0x2E)
    sections = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        name, typ, flags, addr, offset, size, link, info = \
            struct.unpack_from("<IIIIIIII", data, off)
        sections.append(dict(name=name, type=typ, flags=flags, addr=addr,
                             offset=offset, size=size, link=link, info=info))
    shstr = sections[e_shstrndx]

    def sec_name(s):
        start = shstr["offset"] + s["name"]
        return data[start:data.index(b"\0", start)].decode()

    for s in sections:
        s["sname"] = sec_name(s)
    # symbol table
    symtab = next(s for s in sections if s["type"] == 2)  # SHT_SYMTAB
    symbols = []
    for i in range(symtab["size"] // 16):
        off = symtab["offset"] + i * 16
        st_name, st_value, st_size = struct.unpack_from("<III", data, off)
        st_info, st_other, st_shndx = struct.unpack_from("<BBH", data, off + 12)
        symbols.append(dict(value=st_value, shndx=st_shndx))
    relocs = []
    for s in sections:
        if s["type"] != 9:  # SHT_REL
            continue
        target = sections[s["info"]]
        if not (target["flags"] & 0x2):  # not SHF_ALLOC
            continue
        for i in range(s["size"] // 8):
            r_offset, r_info = struct.unpack_from(
                "<II", data, s["offset"] + i * 8)
            r_sym, r_type = r_info >> 8, r_info & 0xFF
            if r_type != 2:  # R_ARM_ABS32 only; PC-rel types need no fixup
                continue
            sym = symbols[r_sym]
            if sym["shndx"] == 0xFFF1:  # SHN_ABS: pinned stock address
                continue
            # Linked ET_EXEC at VMA 0: r_offset is already the image
            # offset of the word to relocate.
            relocs.append(r_offset)
    return sorted(set(relocs))


def build_loader(name, extra_defs, pkg_name):
    elf = BUILD / f"{name}.elf"
    binary = BUILD / f"{name}.bin"
    # -mno-movt: symbol addresses must materialise as literal-pool words
    # (R_ARM_ABS32 relocs), not movw/movt immediates, or the relocated
    # image would point at link-time (near-zero) addresses.
    run([CLANG, *CFLAGS, "-mno-movt", *extra_defs, "-nostdlib",
         "-fuse-ld=lld-23", f"-Wl,-T,{HERE}/loader/loader.ld",
         "-Wl,--emit-relocs", "-o", elf, HERE / "loader/loader.c"])
    # .bss must be materialised as zeros in the image (fresh copy per
    # launch => zeroed globals), same trick as the prototype packager.
    run(["llvm-objcopy-23", "-O", "binary",
         "--set-section-flags", ".bss=alloc,load,contents", elf, binary])
    image = bytearray(binary.read_bytes())
    syms = nm_symbols(elf)
    run_off, stop_off, key_off = (syms["loader_run"], syms["loader_stop"],
                                  syms["loader_key"])
    assert run_off >= 32 and stop_off >= 32 and key_off >= 32
    # W1LD prefix (32 B at image offset 0, reserved by loader.ld)
    image[0:4] = b"W1LD"
    struct.pack_into("<HHHH", image, 4, 1, 410, 502, 0)
    image[12:20] = bytes.fromhex("c1575158e9c741df")
    struct.pack_into("<III", image, 20, run_off | 1, stop_off | 1, key_off | 1)
    relocs = parse_elf_relocs(elf)
    assert relocs, "no relocs: symbol addresses not materialised as literals?"
    assert all(32 <= r and r + 4 <= len(image) for r in relocs), relocs[:5]
    for r in relocs:  # relocated words must point inside the image
        val = struct.unpack_from("<I", image, r)[0]
        assert (val & ~1) < len(image), (hex(r), hex(val))
    assert len(image) <= 131072
    # WP2A header, kind 1, abi_minor 0, entry = run offset (even)
    header = bytearray(64)
    header[0:4] = b"WP2A"
    struct.pack_into("<HBB", header, 4, 1, 1, 0)
    header[8:8 + len(b"w1loader")] = b"w1loader"
    reloc_table = b"".join(struct.pack("<I", r) for r in relocs)
    struct.pack_into("<IIII", header, 32, 1, len(image), run_off & ~1,
                     len(relocs))
    struct.pack_into("<I", header, 48,
                     zlib.crc32(bytes(image) + reloc_table) & 0xFFFFFFFF)
    struct.pack_into("<I", header, 52, zlib.crc32(bytes(header[:52])) & 0xFFFFFFFF)
    pkg = bytes(header) + bytes(image) + reloc_table
    out = BUILD / pkg_name
    out.write_bytes(pkg)
    print(f"{pkg_name}: image {len(image)} B, {len(relocs)} relocs, "
          f"entries run={run_off:#x} stop={stop_off:#x} key={key_off:#x}, "
          f"pkg {len(pkg)} B sha256 {sha256(out)}")
    return out


def install_nor(loader_pkg, out_name, app_pkg=None):
    out = BUILD / out_name
    cmd = ["node", str(HERE / "install-nor.mjs"),
           str(ROOT / "emulator-work/fixtures/nor.bin"),
           str(out), str(loader_pkg)]
    if app_pkg:
        cmd.append(str(app_pkg))
    run(cmd)
    print(f"{out_name}: {out.stat().st_size} B sha256 {sha256(out)}")
    return out


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("m1", "all"):
        shim, handler = build_shim("shim-m1", ["-DM1_PROOF"])
        patch_app(shim, handler, "app-m1.bin")
    if what in ("shim", "all"):
        shim, handler = build_shim("shim", [])
        patch_app(shim, handler, "app-patched-muse.bin")
    if what in ("loader-proof", "all"):
        pkg = build_loader("loader-proof", ["-DLOADER_PROOF_ONLY"],
                           "loader-proof.pkg")
        install_nor(pkg, "nor-m2.bin",
                    ROOT / "prototype/build/muse.wp2app")
    if what in ("loader", "all"):
        pkg = build_loader("loader", [], "loader.pkg")
        install_nor(pkg, "nor-muse.bin",
                    ROOT / "prototype/build/muse.wp2app")
    if what == "fa":
        # Milestone A: Persian bitmaps (phone-stub) + muse-fa app +
        # loader with blit extension + W1DAT.BIN injected into NOR.
        run([sys.executable, ROOT / "phone-stub/render_fa.py", "--bubbles"])
        run(["bash", HERE / "app-fa/build.sh"])
        pkg = build_loader("loader-fa", [], "loader-fa.pkg")
        base = install_nor(pkg, "nor-fa-base.bin", BUILD / "muse-fa.wp2app")
        run([sys.executable, HERE / "inject-fat.py", base,
             BUILD / "nor-fa.bin", ROOT / "phone-stub/out/W1DAT.BIN",
             "W1DAT.BIN"])
        print(f"nor-fa.bin: {(BUILD / 'nor-fa.bin').stat().st_size} B "
              f"sha256 {sha256(BUILD / 'nor-fa.bin')}")
    if what == "channel":
        # Host channel: loader with mailbox send/recv + Charm app with
        # channel protocol; same W1DAT assets as charm build.
        run([sys.executable, ROOT / "phone-stub/render_fa.py", "--demo"])
        run(["bash", HERE / "app-charm/build.sh"])
        pkg = build_loader("loader-chan", [], "loader-chan.pkg")
        base = install_nor(pkg, "nor-chan-base.bin",
                           BUILD / "muse-charm.wp2app")
        run([sys.executable, HERE / "inject-fat.py", base,
             BUILD / "nor-chan-tmp.bin", ROOT / "phone-stub/out/W1DAT.BIN",
             "W1DAT.BIN"])
        # W1STOR.BIN: preallocated 4 KiB retained-store file (queue +
        # settings); loader writes the blob into its own clusters via
        # the uncached XIP alias.  See channel/PARITY-NOTES.md.
        (BUILD / "W1STOR.BIN").write_bytes(bytes(4096))
        run([sys.executable, HERE / "inject-fat.py",
             BUILD / "nor-chan-tmp.bin", BUILD / "nor-chan.bin",
             BUILD / "W1STOR.BIN", "W1STOR.BIN"])
        print(f"nor-chan.bin: {(BUILD / 'nor-chan.bin').stat().st_size} B "
              f"sha256 {sha256(BUILD / 'nor-chan.bin')}")
    if what == "loader-ble":
        # BLE transport variant: same loader, send/recv/init swapped to
        # channel/ble/ble_shim.c (stock-stack GATT skeleton, BLE.md).
        # Compile/package check ONLY: no NOR install, never run in the
        # emulator (no BLE peer), never flashed without rollback proof
        # + separate explicit go.  Default builds keep the mailbox.
        build_loader("loader-ble", ["-DLOADER_BLE_TRANSPORT"],
                     "loader-ble.pkg")
    if what == "charm":
        # Charm UI: avatar frames + Persian captions (phone-stub),
        # muse-charm app, loader with blit extension, W1DAT.BIN in NOR.
        run([sys.executable, ROOT / "phone-stub/render_fa.py", "--demo"])
        run(["bash", HERE / "app-charm/build.sh"])
        pkg = build_loader("loader-fa", [], "loader-fa.pkg")
        base = install_nor(pkg, "nor-charm-base.bin",
                           BUILD / "muse-charm.wp2app")
        run([sys.executable, HERE / "inject-fat.py", base,
             BUILD / "nor-charm.bin", ROOT / "phone-stub/out/W1DAT.BIN",
             "W1DAT.BIN"])
        print(f"nor-charm.bin: {(BUILD / 'nor-charm.bin').stat().st_size} B "
              f"sha256 {sha256(BUILD / 'nor-charm.bin')}")


if __name__ == "__main__":
    main()

