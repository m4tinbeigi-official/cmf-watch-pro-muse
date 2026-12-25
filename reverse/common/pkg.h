/* FAT12 (XIP, read-only) + WP2A package validation/loading.
 * Shared by the shim (loads W1LOAD.BIN) and the loader (loads W1A00.BIN).
 * Format facts: notes-formats-api.md SS1-2 (wp1-app-storage.mjs,
 * wp2apps/package.py).  Header-only; include once per TU.
 */
#ifndef PKG_H
#define PKG_H
#include "stock.h"

/* ---------- CRC32 (IEEE, reflected) ---------- */
static u32 pkg_crc32(const u8 *p, u32 n)
{
    u32 crc = 0xffffffffu;
    while (n--) {
        crc ^= *p++;
        for (int k = 0; k < 8; k++)
            crc = (crc >> 1) ^ (0xedb88320u & (u32)-(i32)(crc & 1u));
    }
    return crc ^ 0xffffffffu;
}

/* ---------- FAT12 volume at XIP base ---------- */
struct fat_vol {
    const u8 *base;
    u32 fat_off;      /* byte offset of first FAT */
    u32 root_off;     /* byte offset of root directory */
    u32 data_off;     /* byte offset of cluster 2 */
    u32 cluster_bytes;
    u16 root_entries;
};

static int fat_parse(u32 base_addr, struct fat_vol *v)
{
    const u8 *b = (const u8 *)base_addr;
    u16 bps = rd16(b + 11);
    u8 spc = b[13];
    u16 reserved = rd16(b + 14);
    u8 fats = b[16];
    u16 root_entries = rd16(b + 17);
    u16 fat_secs = rd16(b + 22);
    if (bps != 512 || spc == 0 || (spc & (spc - 1)) != 0 || spc > 128)
        return -1;
    if (reserved == 0 || fats == 0 || fats > 2 || root_entries == 0 ||
        root_entries > 512 || fat_secs == 0)
        return -2;
    if (b[510] != 0x55 || b[511] != 0xaa)
        return -3;
    v->base = b;
    v->fat_off = (u32)reserved * bps;
    v->root_off = v->fat_off + (u32)fats * fat_secs * bps;
    v->data_off = v->root_off + (u32)root_entries * 32u;
    v->cluster_bytes = (u32)spc * bps;
    v->root_entries = root_entries;
    return 0;
}

/* name11: 11-byte space-padded 8.3 name, e.g. "W1LOAD  BIN". */
static int fat_find(const struct fat_vol *v, const char *name11,
                    u16 *first_cluster, u32 *size)
{
    for (u32 i = 0; i < v->root_entries; i++) {
        const u8 *e = v->base + v->root_off + i * 32u;
        if (e[0] == 0x00)
            break;
        if (e[0] == 0xe5)
            continue;
        int match = 1;
        for (int k = 0; k < 11; k++)
            if (e[k] != (u8)name11[k]) { match = 0; break; }
        if (!match)
            continue;
        *first_cluster = rd16(e + 26);
        *size = rd32(e + 28);
        return 0;
    }
    return -1;
}

static u16 fat_next(const struct fat_vol *v, u16 cluster)
{
    u32 off = v->fat_off + (u32)cluster + (cluster >> 1);
    u16 w = rd16(v->base + off);
    return (cluster & 1) ? (u16)(w >> 4) : (u16)(w & 0x0fff);
}

/* Copy the whole file into dst (size bytes).  Follows the cluster chain;
 * refuses cycles/runaway chains. */
static int fat_read(const struct fat_vol *v, u16 first_cluster, u32 size,
                    u8 *dst)
{
    u32 done = 0;
    u16 cluster = first_cluster;
    u32 guard = 0;
    while (done < size) {
        if (cluster < 2 || cluster >= 0xff8)
            return -1;
        if (++guard > 8192)
            return -2;
        const u8 *src = v->base + v->data_off +
                        (u32)(cluster - 2) * v->cluster_bytes;
        u32 chunk = v->cluster_bytes;
        if (chunk > size - done)
            chunk = size - done;
        mem_copy(dst + done, src, chunk);
        done += chunk;
        if (done < size)
            cluster = fat_next(v, cluster);
    }
    return 0;
}

/* ---------- WP2A envelope ---------- */
struct wp2a_info {
    u8 kind;
    u8 abi_minor;
    u32 image_size;
    u32 entry;        /* even, image-relative */
    u32 reloc_count;
};

/* Validate a complete package in memory.  max_image bounds image_size.
 * Returns 0 or a negative stage code (for on-screen diagnostics). */
static int wp2a_validate(const u8 *pkg, u32 pkg_size, u8 want_kind,
                         u32 max_image, struct wp2a_info *info)
{
    if (pkg_size < 64)
        return -10;
    if (pkg[0] != 'W' || pkg[1] != 'P' || pkg[2] != '2' || pkg[3] != 'A')
        return -11;
    if (rd16(pkg + 4) != 1)
        return -12;                     /* abi */
    if (pkg[6] != want_kind)
        return -13;                     /* kind */
    if (pkg[7] != 0)
        return -14;                     /* abi_minor must be 0 on WP1 */
    for (int i = 56; i < 64; i++)
        if (pkg[i] != 0)
            return -15;                 /* reserved */
    info->kind = pkg[6];
    info->abi_minor = pkg[7];
    info->image_size = rd32(pkg + 36);
    info->entry = rd32(pkg + 40);
    info->reloc_count = rd32(pkg + 44);
    if (info->image_size == 0 || info->image_size > max_image)
        return -16;
    if (info->entry >= info->image_size || (info->entry & 1u))
        return -17;
    if (info->reloc_count > info->image_size / 4u)
        return -18;
    if (pkg_size != 64u + info->image_size + 4u * info->reloc_count)
        return -19;
    if (pkg_crc32(pkg, 52) != rd32(pkg + 52))
        return -20;                     /* header crc */
    if (pkg_crc32(pkg + 64, info->image_size + 4u * info->reloc_count) !=
        rd32(pkg + 48))
        return -21;                     /* body crc */
    const u8 *relocs = pkg + 64 + info->image_size;
    u32 prev = 0;
    for (u32 i = 0; i < info->reloc_count; i++) {
        u32 off = rd32(relocs + 4u * i);
        if (off + 4u > info->image_size)
            return -22;
        if (i && off <= prev)
            return -23;                 /* strictly increasing */
        prev = off;
    }
    return 0;
}

/* Aligned allocation with the raw pointer stashed at aligned-4.
 * Returns 8-byte-aligned pointer or NULL.  Free with pkg_afree(). */
static void *pkg_aalloc(void *(*malloc_fn)(u32, const char *), u32 size,
                        const char *tag)
{
    u8 *raw = (u8 *)malloc_fn(size + 16u, tag);
    if (!raw)
        return NULL;
    u32 aligned = ((u32)raw + 16u) & ~7u;
    *(u32 *)(aligned - 4u) = (u32)raw;
    return (void *)aligned;
}
static void pkg_afree(void (*free_fn)(void *), void *p)
{
    if (p)
        free_fn((void *)(*(u32 *)((u32)p - 4u)));
}

/* Copy image out of the package into a fresh aligned allocation and
 * apply relocations (+= load base).  Caller frees with pkg_afree(). */
static void *wp2a_load_image(const u8 *pkg, const struct wp2a_info *info,
                             void *(*malloc_fn)(u32, const char *),
                             const char *tag)
{
    u8 *img = (u8 *)pkg_aalloc(malloc_fn, info->image_size, tag);
    if (!img)
        return NULL;
    mem_copy(img, pkg + 64, info->image_size);
    const u8 *relocs = pkg + 64 + info->image_size;
    for (u32 i = 0; i < info->reloc_count; i++) {
        u32 off = rd32(relocs + 4u * i);
        *(u32 *)(img + off) += (u32)img;
    }
#if defined(__arm__)
    __asm__ volatile("dsb\nisb" ::: "memory");
#endif
    return img;
}

/* Find + read a whole FAT file into a malloc'd buffer (free with free_fn,
 * plain allocation, not pkg_afree).  Returns NULL and sets *err. */
static u8 *fat_read_file(u32 fat_base, const char *name11, u32 max_size,
                         void *(*malloc_fn)(u32, const char *),
                         void (*free_fn)(void *), const char *tag,
                         u32 *out_size, int *err)
{
    struct fat_vol vol;
    int rc = fat_parse(fat_base, &vol);
    if (rc) { *err = -30 + rc; return NULL; }
    u16 cluster;
    u32 size;
    if (fat_find(&vol, name11, &cluster, &size)) { *err = -40; return NULL; }
    if (size == 0 || size > max_size) { *err = -41; return NULL; }
    u8 *buf = (u8 *)malloc_fn(size, tag);
    if (!buf) { *err = -42; return NULL; }
    if (fat_read(&vol, cluster, size, buf)) {
        free_fn(buf);
        *err = -43;
        return NULL;
    }
    *out_size = size;
    *err = 0;
    return buf;
}

#endif
