#!/usr/bin/env python3
"""Inject one extra file (e.g. W1DAT.BIN) into the WP1 NOR app volume.

The upstream installer (install-nor.mjs) writes only W1Axx.BIN apps +
W1LOAD.BIN and preserves other files.  This adds/replaces one 8.3 file
in the same FAT12 volume afterwards: allocates free clusters, updates
both FAT copies, writes a root entry, then re-reads the file through
the cluster chain and asserts byte equality.  Nothing outside the app
volume is touched.  Emulator NOR images only; no physical watch.

Usage: inject-fat.py <nor-in> <nor-out> <file> <NAME8.3 e.g. W1DAT.BIN>
"""
import struct
import sys
from pathlib import Path


def app_volume(nor):
    """Locate the 'udisk' app volume via the ACPT partition table
    (same checks as upstream wp1AppVolume, minimal version)."""
    table = nor[0x1000:0x1000 + 744]
    assert table[:4] == b"ACPT", "no ACPT partition table"
    count = struct.unpack_from("<H", table, 8)[0]
    for i in range(count):
        at = 16 + i * 24
        name = table[at:at + 8].split(b"\0")[0]
        start, size = struct.unpack_from("<II", table, at + 12)
        if name == b"udisk" and table[at + 9] == 40:
            assert start == 0x1200000 and size % 1048576 == 0
            return start, size
    raise AssertionError("udisk app volume not found")


class Fat12:
    def __init__(self, vol):
        self.v = vol
        bps = struct.unpack_from("<H", vol, 11)[0]
        spc = vol[13]
        reserved = struct.unpack_from("<H", vol, 14)[0]
        self.fats = vol[16]
        self.root_entries = struct.unpack_from("<H", vol, 17)[0]
        fat_secs = struct.unpack_from("<H", vol, 22)[0]
        assert bps == 512 and spc and vol[510:512] == b"\x55\xaa"
        self.fat_off = reserved * bps
        self.fat_bytes = fat_secs * bps
        self.root_off = self.fat_off + self.fats * self.fat_bytes
        self.data_off = self.root_off + self.root_entries * 32
        self.cluster_bytes = spc * bps
        self.clusters = (len(vol) - self.data_off) // self.cluster_bytes

    def fat_get(self, idx):
        w = struct.unpack_from("<H", self.v,
                               self.fat_off + idx * 3 // 2)[0]
        return (w >> 4) if idx & 1 else (w & 0xFFF)

    def fat_set(self, idx, val):
        for copy in range(self.fats):
            at = self.fat_off + copy * self.fat_bytes + idx * 3 // 2
            w = struct.unpack_from("<H", self.v, at)[0]
            w = ((w & 0x000F) | (val << 4)) if idx & 1 else \
                ((w & 0xF000) | val)
            struct.pack_into("<H", self.v, at, w)

    def cluster_at(self, idx):
        return self.data_off + (idx - 2) * self.cluster_bytes

    def root(self):
        for i in range(self.root_entries):
            off = self.root_off + i * 32
            first = self.v[off]
            if first == 0x00:
                yield off, None
                return
            if first == 0xE5:
                yield off, None
                continue
            name = bytes(self.v[off:off + 11])
            cluster, size = struct.unpack_from("<HI", self.v, off + 26)
            yield off, (name, cluster, size)

    def free_chain(self, first):
        seen = set()
        while 2 <= first < 0xFF8 and first not in seen:
            seen.add(first)
            nxt = self.fat_get(first)
            self.fat_set(first, 0)
            first = nxt

    def read_file(self, first, size):
        out = bytearray()
        seen = set()
        while len(out) < size:
            assert 2 <= first < 0xFF8 and first not in seen, "bad chain"
            seen.add(first)
            at = self.cluster_at(first)
            out += self.v[at:at + self.cluster_bytes]
            first = self.fat_get(first)
        return bytes(out[:size])

    def write_file(self, name11, payload):
        assert len(name11) == 11
        slot = None
        for off, entry in self.root():
            if entry and entry[0] == name11:
                self.free_chain(entry[1])
                slot = off
                break
            if entry is None and slot is None:
                slot = off
        assert slot is not None, "root directory full"
        needed = max(1, (len(payload) + self.cluster_bytes - 1)
                     // self.cluster_bytes)
        free = [c for c in range(2, self.clusters + 2)
                if self.fat_get(c) == 0][:needed]
        assert len(free) == needed, "not enough free clusters"
        for i, c in enumerate(free):
            self.fat_set(c, free[i + 1] if i + 1 < needed else 0xFFF)
            at = self.cluster_at(c)
            self.v[at:at + self.cluster_bytes] = bytes(self.cluster_bytes)
            chunk = payload[i * self.cluster_bytes:
                            (i + 1) * self.cluster_bytes]
            self.v[at:at + len(chunk)] = chunk
        self.v[slot:slot + 32] = bytes(32)
        self.v[slot:slot + 11] = name11
        self.v[slot + 11] = 0x20  # archive
        struct.pack_into("<HI", self.v, slot + 26, free[0], len(payload))
        # verify by reading back through the chain
        assert self.read_file(free[0], len(payload)) == payload
        return free[0], needed


def name11(name):
    base, _, ext = name.partition(".")
    return (base.upper().ljust(8) + ext.upper().ljust(3)).encode()


def main():
    nor_in, nor_out, file_path, name = sys.argv[1:5]
    nor = bytearray(Path(nor_in).read_bytes())
    payload = Path(file_path).read_bytes()
    start, size = app_volume(nor)
    vol = bytearray(nor[start:start + size])
    fat = Fat12(vol)
    print(f"app volume @{start:#x} size {size}, cluster "
          f"{fat.cluster_bytes} B, root entries {fat.root_entries}")
    for off, entry in fat.root():
        if entry:
            print(f"  existing {entry[0].decode()} size {entry[2]} "
                  f"cluster {entry[1]}")
    cluster, needed = fat.write_file(name11(name), payload)
    print(f"injected {name} ({len(payload)} B) at cluster {cluster}, "
          f"{needed} clusters; read-back OK")
    nor[start:start + size] = vol
    Path(nor_out).write_bytes(nor)
    print(f"wrote {nor_out} ({len(nor)} B)")


if __name__ == "__main__":
    main()
