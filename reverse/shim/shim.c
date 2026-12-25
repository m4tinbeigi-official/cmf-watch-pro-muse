/* WP1 patched-app shim: appended to stock app.bin at file 0x19b880
 * (guest 0x1019b880), calc_view handler hijacked to shim_handler.
 *
 * Contract (notes-stock-app.md SS4): int handler(u16 id, int cmd,
 * void *view_data); cmd2 preload, cmd3 create/layout, cmd4 delete,
 * cmd5 focus, cmd7 enter, cmd8 exit, 0x81/0x82 refresh.
 * view_data[0] = lv_disp_t*, view_data[3] (+0xc) = private pointer.
 *
 * Full build: on cmd3, load W1LOAD.BIN from the FAT12 app volume
 * (XIP 0x111f0000), validate WP2A kind1 + W1LD prefix, relocate, and
 * call loader entry#1 run(&shim_ctx).  cmd8 -> loader key(2=pause),
 * cmd7 -> key(3=resume), cmd4 -> loader stop() then free.
 * (Task text said stop on cmd5/cmd8 too; stock disassembly shows
 * cmd5=focus and cmd8=exit-with-private-alive, cmd4=delete, so stop
 * is cmd4-only.  See REVERSE.md.)
 *
 * M1_PROOF build: draws a proof screen + live cmd log instead of
 * loading the loader.  No writable globals: all state lives in a
 * malloc'd ctx stored at view_data[3], so the shim works from XIP.
 */
#include "../common/pkg.h"

#define CTX_MAGIC 0x314d4853u /* "SHM1" */

struct shim_state {
    u32 magic;
    void *obj;          /* proof/error root object, if drawn */
    void *label;
    char text[160];
    u32 text_len;
    /* full build */
    u8 *loader_img;     /* pkg_afree allocation */
    int (*loader_stop)(void);
    int (*loader_key)(int);
    struct shim_ctx sctx;
};

/* ---- tiny text builder (no printf in XIP shim) ---- */
static void text_reset(struct shim_state *st, const char *s)
{
    st->text_len = 0;
    while (*s && st->text_len < sizeof(st->text) - 1)
        st->text[st->text_len++] = *s++;
    st->text[st->text_len] = 0;
}
static void text_add(struct shim_state *st, const char *s)
{
    while (*s && st->text_len < sizeof(st->text) - 1)
        st->text[st->text_len++] = *s++;
    st->text[st->text_len] = 0;
}
static void text_add_int(struct shim_state *st, int v)
{
    char tmp[12];
    int n = 0;
    if (v == 0) { text_add(st, "0"); return; }
    if (v < 0) { text_add(st, "-"); v = -v; }
    while (v && n < (int)sizeof(tmp)) { tmp[n++] = (char)('0' + v % 10); v /= 10; }
    while (n > 0 && st->text_len < sizeof(st->text) - 1)
        st->text[st->text_len++] = tmp[--n];
    st->text[st->text_len] = 0;
}

/* Full-screen white obj + label showing st->text, teal bars top/bottom. */
static void draw_screen(struct shim_state *st, void **vd)
{
    void *scr = LV_DISP_GET_SCR_ACT(vd[0]);
    if (!scr)
        return;
    void *obj = LV_OBJ_CREATE(scr);
    if (!obj)
        return;
    st->obj = obj;
    LV_OBJ_SET_POS(obj, 0, 0);
    LV_OBJ_SET_SIZE(obj, 410, 502);
    LV_OBJ_SET_STYLE_BG_OPA(obj, 0xff, 0);
    LV_OBJ_SET_STYLE_BG_COLOR(obj, 0xffff, 0);
    LV_OBJ_CLEAR_FLAG(obj, LV_OBJ_FLAG_SCROLLABLE |
                           LV_OBJ_FLAG_SCROLL_ELASTIC |
                           LV_OBJ_FLAG_SCROLL_MOMENTUM);
    void *bar = LV_OBJ_CREATE(obj);
    if (bar) {
        LV_OBJ_SET_POS(bar, 0, 0);
        LV_OBJ_SET_SIZE(bar, 410, 28);
        LV_OBJ_SET_STYLE_BG_OPA(bar, 0xff, 0);
        LV_OBJ_SET_STYLE_BG_COLOR(bar, 0x07ff, 0); /* cyan */
    }
    bar = LV_OBJ_CREATE(obj);
    if (bar) {
        LV_OBJ_SET_POS(bar, 0, 474);
        LV_OBJ_SET_SIZE(bar, 410, 28);
        LV_OBJ_SET_STYLE_BG_OPA(bar, 0xff, 0);
        LV_OBJ_SET_STYLE_BG_COLOR(bar, 0xf81f, 0); /* magenta */
    }
    void *label = LV_LABEL_CREATE(obj);
    if (label) {
        st->label = label;
        LV_OBJ_SET_POS(label, 24, 120);
        LV_LABEL_SET_TEXT(label, st->text);
    }
}

static void log_cmd(struct shim_state *st, int cmd)
{
    text_add(st, " ");
    text_add_int(st, cmd);
    if (st->label)
        LV_LABEL_SET_TEXT(st->label, st->text);
}

#ifndef M1_PROOF
static const u8 w1ld_tag[8] = {0xc1, 0x57, 0x51, 0x58,
                               0xe9, 0xc7, 0x41, 0xdf};

/* Load + validate + relocate W1LOAD.BIN and call its run entry.
 * Returns 0 on success (loader running), negative stage code else. */
static int start_loader(struct shim_state *st, u16 view_id, void **vd)
{
    u32 pkg_size = 0;
    int err = 0;
    u8 *pkg = fat_read_file(WP1_FAT_XIP_BASE, "W1LOAD  BIN",
                            64u + 131072u + 131072u,
                            STOCK_MALLOC, STOCK_FREE, "w1load_pkg",
                            &pkg_size, &err);
    if (!pkg)
        return err;
    struct wp2a_info info;
    int rc = wp2a_validate(pkg, pkg_size, 1, 131072u, &info);
    if (rc) { STOCK_FREE(pkg); return rc; }
    const u8 *img = pkg + 64;
    /* W1LD prefix (notes-formats-api.md SS1.2) */
    if (img[0] != 'W' || img[1] != '1' || img[2] != 'L' || img[3] != 'D' ||
        rd16(img + 4) != 1 || rd16(img + 6) != 410 ||
        rd16(img + 8) != 502 || rd16(img + 10) != 0)
        rc = -50;
    for (int i = 0; !rc && i < 8; i++)
        if (img[12 + i] != w1ld_tag[i])
            rc = -51;
    u32 run_off = rd32(img + 20);
    u32 stop_off = rd32(img + 24);
    u32 key_off = rd32(img + 28);
    if (!rc && (run_off != (info.entry | 1u) ||
                !(run_off & 1u) || run_off < 33 || run_off >= info.image_size ||
                !(stop_off & 1u) || stop_off < 33 || stop_off >= info.image_size ||
                !(key_off & 1u) || key_off < 33 || key_off >= info.image_size))
        rc = -52;
    if (!rc && info.reloc_count &&
        rd32(pkg + 64 + info.image_size) < 32u)
        rc = -53; /* reloc into prefix would corrupt entries */
    if (rc) { STOCK_FREE(pkg); return rc; }

    u8 *loaded = (u8 *)wp2a_load_image(pkg, &info, STOCK_MALLOC, "w1loader");
    STOCK_FREE(pkg);
    if (!loaded)
        return -54;
    st->loader_img = loaded;
    st->loader_stop = (int (*)(void))(loaded + (stop_off & ~1u) + 1u);
    st->loader_key = (int (*)(int))(loaded + (key_off & ~1u) + 1u);
    st->sctx.magic = SHIM_CTX_MAGIC;
    st->sctx.view_id = view_id;
    st->sctx.pad = 0;
    st->sctx.view_data = vd;
    st->sctx.disp = vd[0];
    st->sctx.malloc_fn = STOCK_MALLOC;
    st->sctx.free_fn = STOCK_FREE;
    st->sctx.log_fn = NULL;
    st->sctx.fat_base = WP1_FAT_XIP_BASE;
    int (*run)(struct shim_ctx *) =
        (int (*)(struct shim_ctx *))(loaded + (run_off & ~1u) + 1u);
    rc = run(&st->sctx);
    if (rc) {
        /* Loader failed during start; it must have cleaned up after
         * itself, so the image is safe to free. */
        pkg_afree(STOCK_FREE, loaded);
        st->loader_img = NULL;
        st->loader_stop = NULL;
        st->loader_key = NULL;
        return rc;
    }
    return 0;
}
#endif /* !M1_PROOF */

__attribute__((section(".text.entry"), used))
int shim_handler(u16 view_id, int cmd, void *view_data)
{
    if (cmd == 2)
        /* Preload: no scene resources, but layout must be requested
         * explicitly or cmd3 never arrives (view stays uninflated). */
        return STOCK_VIEW_LAYOUT(view_id);
    void **vd = (void **)view_data;
    if (!vd)
        vd = STOCK_VIEW_DATA(view_id);
    if (!vd)
        return 0;
    struct shim_state *st = (struct shim_state *)vd[3];
    if (st && st->magic != CTX_MAGIC)
        st = NULL;

    if (cmd == 3) {
        if (st)
            return 0; /* already created (refresh path) */
        st = (struct shim_state *)STOCK_MALLOC(sizeof(*st), "muse_shim");
        if (!st)
            return -12;
        mem_zero(st, sizeof(*st));
        st->magic = CTX_MAGIC;
        vd[3] = st;
#ifdef M1_PROOF
        text_reset(st, "MUSE SHIM M1\ncalc hijack OK\ncmds:");
        log_cmd(st, cmd);
        draw_screen(st, vd);
        if (st->label)
            LV_LABEL_SET_TEXT(st->label, st->text);
#else
        int rc = start_loader(st, view_id, vd);
        if (rc) {
            text_reset(st, "MUSE loader error ");
            text_add_int(st, rc);
            text_add(st, "\npress side button");
            draw_screen(st, vd);
        }
#endif
        return 0;
    }
    if (!st)
        return 0;

    if (cmd == 4) { /* delete: stock pattern deletes root obj here */
#ifndef M1_PROOF
        if (st->loader_img && st->loader_stop) {
            int rc = st->loader_stop();
            if (rc == 0)
                pkg_afree(STOCK_FREE, st->loader_img);
            /* rc != 0: app thread parked in loader code; leak the
             * loader image deliberately rather than freeing code
             * that a live thread will wake up in. */
            st->loader_img = NULL;
        }
#endif
        if (st->obj)
            LV_OBJ_DEL(st->obj);
        vd[3] = NULL;
        STOCK_FREE(st);
        return 0;
    }
#ifndef M1_PROOF
    if (st->loader_img && st->loader_key) {
        if (cmd == 8)
            st->loader_key(2);      /* pause */
        else if (cmd == 7)
            st->loader_key(3);      /* resume */
    }
#endif
    log_cmd(st, cmd);
    return 0;
}

/* Compiler runtime helpers (no libc in XIP).  Volatile loops so clang
 * does not turn them back into calls to themselves. */
void *memcpy(void *dst, const void *src, usize n)
{
    volatile u8 *d = (volatile u8 *)dst;
    const volatile u8 *s = (const volatile u8 *)src;
    while (n--) *d++ = *s++;
    return dst;
}
void *memset(void *dst, int c, usize n)
{
    volatile u8 *d = (volatile u8 *)dst;
    while (n--) *d++ = (u8)c;
    return dst;
}
void *memmove(void *dst, const void *src, usize n)
{
    volatile u8 *d = (volatile u8 *)dst;
    const volatile u8 *s = (const volatile u8 *)src;
    if (d < s) {
        while (n--) *d++ = *s++;
    } else {
        d += n; s += n;
        while (n--) *--d = *--s;
    }
    return dst;
}
void __aeabi_memcpy(void *dst, const void *src, usize n) { memcpy(dst, src, n); }
void __aeabi_memcpy4(void *dst, const void *src, usize n) { memcpy(dst, src, n); }
void __aeabi_memcpy8(void *dst, const void *src, usize n) { memcpy(dst, src, n); }
void __aeabi_memset(void *dst, usize n, int c) { memset(dst, c, n); }
void __aeabi_memset4(void *dst, usize n, int c) { memset(dst, c, n); }
void __aeabi_memset8(void *dst, usize n, int c) { memset(dst, c, n); }
void __aeabi_memclr(void *dst, usize n) { memset(dst, 0, n); }
void __aeabi_memclr4(void *dst, usize n) { memset(dst, 0, n); }
void __aeabi_memclr8(void *dst, usize n) { memset(dst, 0, n); }
