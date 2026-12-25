/* Stock WP1 (CMF Watch Pro 1st gen, fw 11.0.0.57) pinned addresses.
 * Every address below was identified by disassembly of
 * emulator-work/fixtures/app.bin (mapped at 0x10000000) on 2026-12-25;
 * evidence is recorded in ../REVERSE.md.  These are valid ONLY for that
 * exact stock build (sha256 c1575158...80f1, + UI-preview patch in the
 * emulator fixture).  Emulator work only; nothing here is verified on
 * physical hardware.
 */
#ifndef STOCK_H
#define STOCK_H

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef signed char i8;
typedef short i16;
typedef int i32;
typedef unsigned int usize;
#define NULL ((void *)0)

/* ---- heap (notes-stock-app.md SS4; malloc(size,tag), free NULL-safe) ---- */
#define STOCK_MALLOC ((void *(*)(u32, const char *))0x1013de53u)
#define STOCK_FREE   ((void (*)(void *))0x1013de57u)
/* memset 0x10132722, memcpy 0x1013271a (label code call sites) */
#define STOCK_MEMSET ((void *(*)(void *, int, u32))0x10132723u)
#define STOCK_MEMCPY ((void *(*)(void *, const void *, u32))0x1013271bu)

/* ---- view manager ---- */
/* view_data lookup: 0x10114268(id) -> ctx+0x1c or NULL.
 * view_data[0] is the lv_disp_t* (every stock handler passes it to
 * lv_disp_get_scr_act), view_data[3] (+0xc) is the private pointer. */
#define STOCK_VIEW_DATA ((void **(*)(u16))0x10114269u)
/* Post layout message: 0x10148226(id) -> view_post_message(id, 3, 0, 0)
 * via 0x1010e694.  test_longview/clocksel cmd2 handlers tail-call this;
 * without it (or a scene preload) the view is created but never
 * "inflated", cmd3 never arrives, and keys are dropped
 * ("view 148 not inflated" in UART, M1 first run). */
#define STOCK_VIEW_LAYOUT ((int (*)(u16))0x10148227u)

/* ---- LVGL (assert-string xrefs + disassembly, see REVERSE.md) ---- */
#define LV_DISP_GET_SCR_ACT ((void *(*)(void *))0x100bbac9u)   /* disp -> scr */
#define LV_OBJ_CREATE       ((void *(*)(void *))0x100bd6adu)   /* parent */
#define LV_IMG_CREATE       ((void *(*)(void *))0x100cccf1u)   /* parent */
#define LV_LABEL_CREATE     ((void *(*)(void *))0x100cd531u)   /* parent */
#define LV_LABEL_SET_TEXT   ((void (*)(void *, const char *))0x100cdcbdu)
#define LV_IMG_SET_SRC      ((void (*)(void *, const void *))0x100ccd09u)
#define LV_OBJ_SET_POS      ((void (*)(void *, i32, i32))0x10137787u)
#define LV_OBJ_SET_SIZE     ((void (*)(void *, i32, i32))0x101377fdu)
#define LV_OBJ_ADD_FLAG     ((void (*)(void *, u32))0x10136e77u)
#define LV_OBJ_CLEAR_FLAG   ((void (*)(void *, u32))0x10136edbu)
#define LV_OBJ_ADD_EVENT_CB ((void (*)(void *, void *, u8, void *))0x100bbd91u)
#define LV_OBJ_INVALIDATE   ((void (*)(void *))0x10137ad1u)
#define LV_OBJ_DEL          ((void (*)(void *))0x10138d67u)
#define LV_TIMER_CREATE     ((void *(*)(void *, u32, void *))0x100cac89u)
#define LV_TIMER_DEL        ((void (*)(void *))0x100cacc9u)
/* style setters (obj, value, selector); test_longview call pattern */
#define LV_OBJ_SET_STYLE_BG_OPA   ((void (*)(void *, u8, u32))0x10138bc5u)
#define LV_OBJ_SET_STYLE_BG_COLOR ((void (*)(void *, u16, u32))0x10138ba5u)
/* lv_event_t layout (vendor): +0 target, +4 current_target, +8 code u8,
 * +0xc user_data, +0x10 param (indev for pointer events).
 * Getters: code 0x10136448, user_data 0x10136450, param 0x1013644c. */
#define LV_EVENT_GET_CODE      ((u8 (*)(void *))0x10136449u)
#define LV_EVENT_GET_USER_DATA ((void *(*)(void *))0x10136451u)
#define LV_EVENT_GET_PARAM     ((void *(*)(void *))0x1013644du)
/* lv_indev_get_point(indev, &{i32 x,y}) = 0x10136766: copies
 * indev+8/+0xc.  Verified empirically at M2: raw param dump showed
 * [driver_ptr, 1, x, y, x, y, ...] for taps (300,400) and (60,450);
 * the +0x28/+0x2c candidate 0x101367c6 read (0,0). */
#define LV_INDEV_GET_POINT ((void (*)(void *, i32 *))0x10136767u)

#define LV_EVENT_PRESSED  1
#define LV_EVENT_CLICKED  7
#define LV_EVENT_RELEASED 8
#define LV_OBJ_FLAG_CLICKABLE      0x0002u
#define LV_OBJ_FLAG_SCROLLABLE     0x0010u
#define LV_OBJ_FLAG_SCROLL_ELASTIC 0x0020u
#define LV_OBJ_FLAG_SCROLL_MOMENTUM 0x0040u
#define LV_OBJ_FLAG_GESTURE_BUBBLE 0x4000u

/* ---- Zephyr / Actions OS wrappers ---- */
/* os_thread_create(buf, buf_size, entry, p1, p2, p3, prio, options, delay_ms)
 * buf holds a 0x118-byte k_thread struct followed by the stack
 * (wrapper at 0x1013149e subtracts 0x118 and calls k_thread_create
 * 0x10121efc).  Returns thread id/pointer, NULL-ish 0 on failure
 * (service spawn checks == 0). */
#define OS_THREAD_CREATE \
    ((void *(*)(void *, u32, void *, void *, void *, void *, i32, u32, i32)) \
     0x1013149fu)
/* os_sleep(ms): timeout-converting wrapper 0x101314e8 -> k_sleep. */
#define OS_SLEEP_MS ((i32 (*)(i32))0x101314e9u)
/* ui_mem_alloc(type,size,tag)/ui_mem_free(type,ptr): dispatcher over
 * table 0x10157290 (3 types x 0x1c: name,init,alloc,realloc,free,dump,
 * is_in).  Type 0 = framebuffer pool: 10 blocks x 0x64800 B
 * (alloc 0x1010e938, free 0x1010e9c4); type 1 = LVGL 128 KiB pool
 * (lv_mem_alloc 0x100ca1bc calls it with type 1); type 2 = resource.
 * Stock malloc heap cannot serve 411,640 B (proven: loader error -60
 * in M2 first run), so the FB must come from type 0. */
#define UI_MEM_ALLOC ((void *(*)(i32, u32, const char *))0x1010e865u)
#define UI_MEM_FREE ((void (*)(i32, void *))0x1010e885u)
#define UI_MEM_TYPE_FB 0
/* lv_tick_get(): 0x1013be64 -> ms counter 0x100a4aa4. */
#define LV_TICK_GET ((u32 (*)(void))0x1013be65u)

/* FAT12 app volume XIP base in the emulator model:
 * NOR 0x1200000 -> guest 0x10000000 + (0x1200000 - 0x10000). */
#define WP1_FAT_XIP_BASE 0x111f0000u

/* Context the shim hands to the loader run entry (our own contract). */
struct shim_ctx {
    u32 magic;              /* 'SHM1' */
    u16 view_id;
    u16 pad;
    void **view_data;
    void *disp;             /* view_data[0] */
    void *(*malloc_fn)(u32, const char *);
    void (*free_fn)(void *);
    void *log_fn;           /* reserved, currently NULL */
    u32 fat_base;           /* WP1_FAT_XIP_BASE */
};
#define SHIM_CTX_MAGIC 0x314d4853u /* "SHM1" LE */

static inline void mem_zero(void *p, u32 n)
{
    u8 *b = (u8 *)p;
    while (n--) *b++ = 0;
}
static inline void mem_copy(void *dst, const void *src, u32 n)
{
    u8 *d = (u8 *)dst;
    const u8 *s = (const u8 *)src;
    while (n--) *d++ = *s++;
}
static inline u16 rd16(const u8 *p) { return (u16)(p[0] | (p[1] << 8)); }
static inline u32 rd32(const u8 *p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) |
           ((u32)p[3] << 24);
}

#endif
