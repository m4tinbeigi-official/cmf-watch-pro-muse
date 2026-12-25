/* W1LD loader for WP1 (CMF Watch Pro 1st gen), emulator build.
 *
 * Loaded by the shim from W1LOAD.BIN (FAT12 app volume), relocated to a
 * malloc'd image.  Entries (W1LD prefix, our contract):
 *   run(struct shim_ctx*) -> 0 ok / negative stage code
 *   stop(void) -> 0 clean (shim may free loader image),
 *                 1 app thread parked/hung (shim must leak loader image)
 *   key(int)   -> 1 side button, 2 pause, 3 resume
 *
 * Full build: creates a 410x502 RGB565 framebuffer shown via lv_img,
 * loads W1A00.BIN (WP2A kind 0, abi_minor 0, <=16 KiB code), builds the
 * 72-byte ABI-1.0 Api table (unsupported ops return -95), and runs the
 * app on its own Zephyr thread (os_thread_create, 0x118 struct + 8 KiB
 * stack, prio 12; UI service is prio 3, vendor 13).
 * Private Api extension (table abi_minor=1; package header abi_minor
 * stays 0, which is what the WP1 validator/loader check): appended
 * after the original 72-byte table, old offsets unchanged --
 *   +72 blit_a4(x,y,w,h,data,fg)     A4 alpha mask from app memory
 *   +76 data_blit(index,x,y,fg)      blit record from W1DAT.BIN
 *                                    (fmt1 A4 text / fmt4 palette-RLE
 *                                    image, streamed from FAT/XIP)
 *   +80 data_info(index,&w,&h)       record dimensions
 * W1DAT.BIN is a MUD1 container of MUB1 A4 records (phone-stub/
 * FORMAT.md), lazily read from the FAT app volume on first use.
 * Old apps ignore abi_minor and never touch the new fields.
 *
 * Api calls run on the app thread and touch only FB memory / the event
 * queue / a dirty flag; a 20 ms LVGL timer on the UI thread invalidates
 * the img object when dirty.  Touch comes from LVGL PRESSED/RELEASED
 * callbacks on the img object.
 *
 * Host-channel transport: emulator PSRAM mailbox by default.
 * LOADER_BLE_TRANSPORT build swaps send/recv/init to the unproven
 * stock-stack GATT shim (channel/ble/ble_shim.c, see BLE.md and
 * COMPANION.md); frames are identical either way.  The BLE variant is
 * compile/package-checked only -- never run in the emulator (no BLE
 * peer) and never flashed without rollback evidence + explicit go.
 *
 * LOADER_PROOF_ONLY build (M2): draws a proof screen with live touch
 * coordinates instead of loading/running an app.
 *
 * Globals live in .bss, materialised as zeros in the package image, so
 * every fresh load starts zeroed (relaunch-safe).
 */
#include "../common/pkg.h"
#include "../common/runtime.h"
#include "font8x8.h"

#ifdef LOADER_BLE_TRANSPORT
/* Single-TU include: build.py compiles loader.c only, and the shim's
 * statics must live in the relocated loader image (.bss materialised
 * as zeros, so RX ring / registration state start clean per launch;
 * ble_shim_init leaks its service structures on purpose -- the stock
 * stack has no unregister, see BLE.md). */
#include "../../channel/ble/ble_shim.c"
#endif

#define FB_W 410
#define FB_H 502
#define FB_BYTES (FB_W * FB_H * 2)

/* 32-byte W1LD prefix placeholder; build.py fills magic/version/entries. */
__attribute__((section(".prefix"), used))
static const u8 w1ld_prefix[32] = {0};

struct app_event {
    u8 kind;
    u8 pad;
    i16 x;
    i16 y;
    i16 delta;
};
#define EV_TOUCH_DOWN 1
#define EV_TOUCH_UP   2
#define EV_TOUCH_MOVE 3
#define LV_EVENT_PRESSING 2 /* LVGL8: PRESSED=1 PRESSING=2 RELEASED=8 */
#define EV_BUTTON     4
#define EV_PAUSE      5
#define EV_RESUME     6

struct api_table {
    u16 abi;
    u16 abi_minor;
    u16 width;
    u16 height;
    void *fill_rect;    /* +8  */
    void *draw_text;    /* +12 */
    void *present;      /* +16 */
    void *next_event;   /* +20 */
    void *motor;        /* +24 */
    void *millis;       /* +28 */
    void *exit_fn;      /* +32 */
    void *send_msg;     /* +36 host channel (mailbox/BLE frames) */
    void *recv_msg;     /* +40 */
    void *load_data;    /* +44 */
    void *save_data;    /* +48 */
    void *get_time;     /* +52 */
    void *get_battery;  /* +56 */
    void *screen_on;    /* +60 */
    void *lv_submit;    /* +64 */
    void *own_back;     /* +68 */
    void *blit_a4;      /* +72, private extension (table minor 1) */
    void *data_blit;    /* +76 */
    void *data_info;    /* +80 */
    void *store_read;   /* +84 retained store (queue/settings) */
    void *store_write;  /* +88 */
};  /* 92 bytes; first 72 unchanged from ABI 1.0 */

struct img_dsc {
    u32 header;         /* cf | w<<10 | h<<21, cf=4 TRUE_COLOR */
    u32 data_size;
    const u8 *data;
};

struct loader_state {
    struct shim_ctx *ctx;
    u16 *fb;
    void *img;
    void *timer;
    struct img_dsc dsc;
    volatile u8 dirty;
    volatile u8 paused;
    volatile u8 done;
    volatile u8 exit_parked;
    volatile i32 exit_code;
    u8 *app_img;
    u32 *data_offsets;  /* W1DAT.BIN record offsets (small malloc);
                         * record payloads are streamed from FAT/XIP,
                         * never loaded whole (container can be >150 KB,
                         * stock small heap cannot hold it) */
    u32 data_size;      /* W1DAT.BIN file size */
    u16 data_first;     /* first FAT cluster of W1DAT.BIN */
    u16 data_count;
    u8 data_tried;
    void *thread_buf;
    int app_started;
    struct api_table api;
    /* SPSC event ring: UI thread pushes, app thread pops */
    struct app_event queue[16];
    volatile u8 q_head; /* pop index */
    volatile u8 q_tail; /* push index */
    /* proof mode */
    i32 touch_x, touch_y, touch_code, touch_count;
    u32 raw[10];
};
static struct loader_state S;

/* ---------------- framebuffer drawing (app thread) ---------------- */

static void fb_fill_rect(i16 x, i16 y, u16 w, u16 h, u16 color)
{
    if (!S.fb)
        return;
    i32 x0 = x, y0 = y, x1 = (i32)x + w, y1 = (i32)y + h;
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > FB_W) x1 = FB_W;
    if (y1 > FB_H) y1 = FB_H;
    for (i32 yy = y0; yy < y1; yy++) {
        u16 *row = S.fb + yy * FB_W;
        for (i32 xx = x0; xx < x1; xx++)
            row[xx] = color;
    }
}

static void fb_draw_glyph(i32 x, i32 y, u8 ch, u16 color)
{
    if (ch < 0x20 || ch > 0x7e)
        ch = '?';
    const u8 *glyph = font8x8[ch - 0x20];
    for (int row = 0; row < 8; row++) {
        u8 bits = glyph[row];
        for (int col = 0; col < 8; col++) {
            if (!(bits & (1u << col)))
                continue;
            /* 2x scale: 16x16 cell */
            for (int dy = 0; dy < 2; dy++) {
                i32 yy = y + row * 2 + dy;
                if (yy < 0 || yy >= FB_H)
                    continue;
                u16 *fbrow = S.fb + yy * FB_W;
                for (int dx = 0; dx < 2; dx++) {
                    i32 xx = x + col * 2 + dx;
                    if (xx >= 0 && xx < FB_W)
                        fbrow[xx] = color;
                }
            }
        }
    }
}

static void fb_draw_text(i16 x, i16 y, const u8 *text, usize len, u16 color)
{
    if (!S.fb || !text)
        return;
    if (len > 128)
        len = 128;
    i32 cx = x;
    usize i = 0;
    while (i < len) {
        u8 ch = text[i++];
        if (ch >= 0x80) {
            /* consume UTF-8 continuation bytes, one '?' cell */
            while (i < len && (text[i] & 0xc0) == 0x80)
                i++;
            ch = '?';
        }
        fb_draw_glyph(cx, y, ch, color);
        cx += 16;
    }
}

static void fb_text(i32 x, i32 y, const char *s, u16 color)
{
    u32 n = 0;
    while (s[n])
        n++;
    fb_draw_text((i16)x, (i16)y, (const u8 *)s, n, color);
}


/* ---------------- A4 bitmap blit + W1DAT.BIN records ---------------- */

/* Blend fg (RGB565) over the framebuffer through a 4-bit alpha mask:
 * row-major, high nibble first, stride = ceil(w/2).  This is how
 * phone-rendered Persian (Vazirmatn, shaped RTL on the host) reaches
 * the screen: the watch never shapes text itself. */
static i32 fb_blit_a4(i16 x, i16 y, u16 w, u16 h, const u8 *data, u16 fg)
{
    if (!S.fb || !data || w == 0 || h == 0 || w > FB_W || h > FB_H)
        return -1;
    u32 stride = ((u32)w + 1u) / 2u;
    u32 fr = (fg >> 11) & 31u, fg6 = (fg >> 5) & 63u, fb5 = fg & 31u;
    for (i32 yy = 0; yy < h; yy++) {
        i32 dy = (i32)y + yy;
        if (dy < 0 || dy >= FB_H)
            continue;
        const u8 *row = data + (u32)yy * stride;
        u16 *fbrow = S.fb + dy * FB_W;
        for (i32 xx = 0; xx < w; xx++) {
            i32 dx = (i32)x + xx;
            if (dx < 0 || dx >= FB_W)
                continue;
            u8 byte = row[xx >> 1];
            u32 a = (xx & 1) ? (byte & 15u) : (byte >> 4);
            if (a == 0)
                continue;
            if (a == 15) {
                fbrow[dx] = fg;
                continue;
            }
            u32 bg = fbrow[dx];
            u32 ia = 15u - a;
            u32 r = (fr * a + ((bg >> 11) & 31u) * ia) / 15u;
            u32 g = (fg6 * a + ((bg >> 5) & 63u) * ia) / 15u;
            u32 b = (fb5 * a + (bg & 31u) * ia) / 15u;
            fbrow[dx] = (u16)((r << 11) | (g << 5) | b);
        }
    }
    return 0;
}

/* MUD1 container: 'MUD1', u16 ver=1, u16 count, u32 offsets[count],
 * then MUB1 records (24-byte header + payload; fmt1 A4 text mask,
 * fmt4 palette+RLE image).  See phone-stub/FORMAT.md.
 * Payloads are streamed byte-wise through the FAT cluster chain from
 * XIP; only the offset table is malloc'd. */

struct fat_reader {
    struct fat_vol vol;
    u16 first;
    u32 size;
    u32 pos;
    u16 cluster;        /* cluster holding pos */
    u32 cluster_pos;    /* file offset of cluster start */
};
static struct fat_reader DR;

static i32 dr_seek(u32 pos)
{
    if (pos > DR.size)
        return -1;
    DR.pos = pos;
    DR.cluster = DR.first;
    DR.cluster_pos = 0;
    while (pos >= DR.cluster_pos + DR.vol.cluster_bytes) {
        u16 next = fat_next(&DR.vol, DR.cluster);
        if (next < 2 || next >= 0xff8)
            return -1;
        DR.cluster = next;
        DR.cluster_pos += DR.vol.cluster_bytes;
    }
    return 0;
}

static i32 dr_next(void)
{
    if (DR.pos >= DR.size)
        return -1;
    if (DR.pos >= DR.cluster_pos + DR.vol.cluster_bytes) {
        u16 next = fat_next(&DR.vol, DR.cluster);
        if (next < 2 || next >= 0xff8)
            return -1;
        DR.cluster = next;
        DR.cluster_pos += DR.vol.cluster_bytes;
    }
    const u8 *src = DR.vol.base + DR.vol.data_off +
                    (u32)(DR.cluster - 2) * DR.vol.cluster_bytes +
                    (DR.pos - DR.cluster_pos);
    DR.pos++;
    return *src;
}

static i32 dr_read(u8 *dst, u32 n)
{
    for (u32 i = 0; i < n; i++) {
        i32 b = dr_next();
        if (b < 0)
            return -1;
        dst[i] = (u8)b;
    }
    return 0;
}

static i32 data_load(void)
{
    if (S.data_offsets)
        return 0;
    if (S.data_tried)
        return -2;
    S.data_tried = 1;
    if (fat_parse(S.ctx->fat_base, &DR.vol))
        return -3;
    u16 first;
    u32 size;
    if (fat_find(&DR.vol, "W1DAT   BIN", &first, &size) || size < 8)
        return -3;
    DR.first = first;
    DR.size = size;
    u8 head[8];
    if (dr_seek(0) || dr_read(head, 8))
        return -4;
    if (head[0] != 'M' || head[1] != 'U' || head[2] != 'D' ||
        head[3] != '1' || rd16(head + 4) != 1)
        return -4;
    u16 count = rd16(head + 6);
    if (count == 0 || count > 64 || 8u + 4u * count > size)
        return -5;
    u32 *offsets = (u32 *)S.ctx->malloc_fn(4u * count, "w1dat_off");
    if (!offsets)
        return -5;
    for (u16 i = 0; i < count; i++) {
        u8 b[4];
        if (dr_read(b, 4)) {
            S.ctx->free_fn(offsets);
            return -5;
        }
        offsets[i] = rd32(b);
        if (offsets[i] + 24u > size) {
            S.ctx->free_fn(offsets);
            return -5;
        }
    }
    S.data_offsets = offsets;
    S.data_size = size;
    S.data_first = first;
    S.data_count = count;
    return 0;
}

struct data_rec {
    u8 fmt;
    u16 w, h, fg;
    u32 payload_off;
    u32 payload_len;
    u32 crc;
};

/* Parse + validate a record header; reader left at payload start.
 * CRC is verified in api_data_blit (streaming), not here. */
static i32 data_record(u16 index, struct data_rec *rec)
{
    i32 rc = data_load();
    if (rc)
        return rc;
    if (index >= S.data_count)
        return -6;
    u32 off = S.data_offsets[index];
    u8 head[24];
    if (dr_seek(off) || dr_read(head, 24))
        return -7;
    if (head[0] != 'M' || head[1] != 'U' || head[2] != 'B' ||
        head[3] != '1' || head[4] != 1 ||
        (head[5] != 1 && head[5] != 4))  /* ver1; fmt1 A4, fmt4 pal-RLE */
        return -8;
    rec->fmt = head[5];
    rec->w = rd16(head + 8);
    rec->h = rd16(head + 10);
    rec->fg = rd16(head + 12);
    rec->payload_len = rd32(head + 16);
    rec->crc = rd32(head + 20);
    rec->payload_off = off + 24u;
    if (rec->w == 0 || rec->h == 0 || rec->w > FB_W || rec->h > FB_H ||
        rec->payload_off + rec->payload_len > S.data_size)
        return -9;
    if (rec->fmt == 1 &&
        rec->payload_len != (((u32)rec->w + 1u) / 2u) * rec->h)
        return -9;
    if (rec->fmt == 4 && rec->payload_len < 3u)
        return -9;
    return 0;
}

static i32 api_data_info(u16 index, u16 *w, u16 *h)
{
    struct data_rec rec;
    i32 rc = data_record(index, &rec);
    if (rc)
        return rc;
    if (w) *w = rec.w;
    if (h) *h = rec.h;
    return 0;
}

static i32 data_crc_ok(const struct data_rec *rec)
{
    if (dr_seek(rec->payload_off))
        return -10;
    u32 crc = 0xffffffffu;
    for (u32 i = 0; i < rec->payload_len; i++) {
        i32 b = dr_next();
        if (b < 0)
            return -10;
        crc ^= (u8)b;
        for (int k = 0; k < 8; k++)
            crc = (crc >> 1) ^ (0xedb88320u & (u32)-(i32)(crc & 1u));
    }
    return ((crc ^ 0xffffffffu) == rec->crc) ? 0 : -10;
}

/* Stream-decode an A4 mask record over the framebuffer. */
static i32 data_blit_a4(const struct data_rec *rec, i16 x, i16 y, u16 fg)
{
    if (dr_seek(rec->payload_off))
        return -11;
    u32 fr = (fg >> 11) & 31u, fg6 = (fg >> 5) & 63u, fb5 = fg & 31u;
    u32 stride = ((u32)rec->w + 1u) / 2u;
    for (i32 yy = 0; yy < rec->h; yy++) {
        i32 dy = (i32)y + yy;
        for (u32 bx = 0; bx < stride; bx++) {
            i32 byte = dr_next();
            if (byte < 0)
                return -11;
            if (dy < 0 || dy >= FB_H)
                continue;
            u16 *fbrow = S.fb + dy * FB_W;
            for (int half = 0; half < 2; half++) {
                i32 xx = (i32)(bx * 2) + half;
                if (xx >= rec->w)
                    break;
                i32 dx = (i32)x + xx;
                if (dx < 0 || dx >= FB_W)
                    continue;
                u32 a = half ? ((u32)byte & 15u) : ((u32)byte >> 4);
                if (a == 0)
                    continue;
                if (a == 15) {
                    fbrow[dx] = fg;
                    continue;
                }
                u32 bg = fbrow[dx];
                u32 ia = 15u - a;
                u32 r = (fr * a + ((bg >> 11) & 31u) * ia) / 15u;
                u32 g = (fg6 * a + ((bg >> 5) & 63u) * ia) / 15u;
                u32 b = (fb5 * a + (bg & 31u) * ia) / 15u;
                fbrow[dx] = (u16)((r << 11) | (g << 5) | b);
            }
        }
    }
    return 0;
}

/* Stream-decode a palette+RLE record: u8 npal, npal*u16le palette
 * (index 0 transparent), then (count, index) pairs, row-major. */
static i32 data_blit_pal(const struct data_rec *rec, i16 x, i16 y)
{
    if (dr_seek(rec->payload_off))
        return -12;
    i32 npal = dr_next();
    if (npal < 1 || npal > 16)
        return -12;
    u16 pal[16];
    for (i32 i = 0; i < npal; i++) {
        i32 lo = dr_next(), hi = dr_next();
        if (lo < 0 || hi < 0)
            return -12;
        pal[i] = (u16)(lo | (hi << 8));
    }
    u32 total = (u32)rec->w * rec->h;
    u32 done = 0;
    u32 budget = rec->payload_len - 1u - 2u * (u32)npal;
    while (done < total) {
        if (budget < 2)
            return -13;
        i32 count = dr_next(), idx = dr_next();
        budget -= 2;
        if (count <= 0 || idx < 0 || idx >= npal ||
            done + (u32)count > total)
            return -13;
        if (idx != 0) {
            u16 color = pal[idx];
            for (i32 i = 0; i < count; i++) {
                u32 p = done + (u32)i;
                i32 dx = (i32)x + (i32)(p % rec->w);
                i32 dy = (i32)y + (i32)(p / rec->w);
                if (dx >= 0 && dx < FB_W && dy >= 0 && dy < FB_H)
                    S.fb[dy * FB_W + dx] = color;
            }
        }
        done += (u32)count;
    }
    return 0;
}

/* fg == 0 uses the record's own foreground colour (A4 records;
 * ignored for palette records). */
static i32 api_data_blit(u16 index, i16 x, i16 y, u16 fg)
{
    if (!S.fb)
        return -1;
    struct data_rec rec;
    i32 rc = data_record(index, &rec);
    if (rc)
        return rc;
    rc = data_crc_ok(&rec);
    if (rc)
        return rc;
    if (rec.fmt == 4)
        return data_blit_pal(&rec, x, y);
    return data_blit_a4(&rec, x, y, fg ? fg : rec.fg);
}

/* ---------------- event queue ---------------- */

static void queue_push(u8 kind, i16 x, i16 y)
{
    u8 tail = S.q_tail;
    u8 next = (u8)((tail + 1) & 15);
    if (next == S.q_head)
        return; /* full: drop */
    S.queue[tail].kind = kind;
    S.queue[tail].pad = 0;
    S.queue[tail].x = x;
    S.queue[tail].y = y;
    S.queue[tail].delta = 0;
    S.q_tail = next;
}

static int api_next_event(struct app_event *ev, u32 timeout_ms)
{
    u32 start = LV_TICK_GET();
    for (;;) {
        if (S.q_head != S.q_tail) {
            *ev = S.queue[S.q_head];
            S.q_head = (u8)((S.q_head + 1) & 15);
            return 1;
        }
        if (timeout_ms != 0xffffffffu) {
            u32 elapsed = LV_TICK_GET() - start;
            if (elapsed >= timeout_ms)
                return 0;
            u32 remain = timeout_ms - elapsed;
            OS_SLEEP_MS(remain < 5 ? (i32)remain : 5);
        } else {
            OS_SLEEP_MS(5);
        }
    }
}

/* ---------------- host channel (emulator mailbox transport) ----------------
 *
 * Wire frames are <=128 B host messages (the planned BLE GATT framing;
 * see channel/ in the project root).  In the emulator the transport is
 * a shared-memory mailbox at the top of PSRAM: guest uses the uncached
 * alias 0x1c7e0000, the host phone stub reads/writes the same backing
 * at 0x187e0000 through the QEMU gdb stub (RSP memory access works
 * while the guest runs; verified).  On hardware only this transport
 * shim changes (BLE GATT characteristics); frames stay identical.
 *
 * Mailbox layout (all u32 LE):
 *   +0  magic 'MCH1'        +4  version u16=1, slot_size u16=132
 *   +8  guest_epoch         +12 host_epoch
 *   +16 w2h_write (guest)   +20 w2h_read (host)
 *   +24 h2w_write (host)    +28 h2w_read (guest)
 *   +32 guest_ready         +36 host_ready
 *   +0x1000 w2h slots: 32 x {u32 len, u8 frame[128]}
 *   +0x3000 h2w slots: 32 x {u32 len, u8 frame[128]}
 * Producer writes the slot, barriers, then bumps its write counter;
 * consumer copies the slot, barriers, then bumps its read counter.
 * Counters are monotonic; slot index = counter & 31.  Loader init
 * zeroes counters and bumps guest_epoch so the host resyncs after
 * every app (re)launch. */
#define MB_BASE 0x1c7e0000u
#define MB_MAGIC 0x3148434du /* 'MCH1' LE */
#define MB_SLOTS 32u
#define MB_SLOT_SIZE 132u
#define MB_W2H_OFF 0x1000u
#define MB_H2W_OFF 0x3000u
#define MB_FRAME_MAX 128u

static volatile u32 *mb_word(u32 off)
{
    return (volatile u32 *)(MB_BASE + off);
}

static void mb_barrier(void)
{
    __asm__ volatile("dmb" ::: "memory");
}

static void mb_init(void)
{
    u32 epoch = 1;
    if (*mb_word(0) == MB_MAGIC)
        epoch = *mb_word(8) + 1;
    *mb_word(0) = 0;
    *mb_word(32) = 0;
    mb_barrier();
    *mb_word(4) = 1u | (MB_SLOT_SIZE << 16);
    *mb_word(8) = epoch;
    *mb_word(12) = 0;
    *mb_word(16) = 0;
    *mb_word(20) = 0;
    *mb_word(24) = 0;
    *mb_word(28) = 0;
    *mb_word(36) = 0;
    mb_barrier();
    *mb_word(0) = MB_MAGIC;
    mb_barrier();
    *mb_word(32) = 1;
    mb_barrier();
}

/* send_msg(buf, len) -> len, or negative.  Blocks while the ring is
 * full (host not draining) up to ~3 s, then -2. */
static i32 api_send_msg(const u8 *buf, u32 len)
{
    if (!buf || len == 0 || len > MB_FRAME_MAX)
        return -1;
#ifdef LOADER_BLE_TRANSPORT
    /* One frame = one notification.  -12 is stock TX-pool
     * backpressure: retry briefly, mirroring the mailbox ring-full
     * wait.  Not connected (-128) / MTU too small (-27) return at
     * once so the app's HELLO/reconnect logic sees the link state. */
    u32 waited = 0;
    for (;;) {
        i32 rc = ble_shim_send(buf, (u16)len);
        if (rc == 0)
            return (i32)len;
        if (rc != -12 || waited >= 3000)
            return rc;
        OS_SLEEP_MS(5);
        waited += 5;
    }
#else
    if (*mb_word(0) != MB_MAGIC)
        return -3;
    u32 write = *mb_word(16);
    u32 waited = 0;
    while (write - *mb_word(20) >= MB_SLOTS) {
        if (waited >= 3000)
            return -2;
        OS_SLEEP_MS(5);
        waited += 5;
    }
    volatile u8 *slot = (volatile u8 *)(MB_BASE + MB_W2H_OFF +
                                         (write & (MB_SLOTS - 1)) * MB_SLOT_SIZE);
    for (u32 i = 0; i < len; i++)
        slot[4 + i] = buf[i];
    *(volatile u32 *)slot = len;
    mb_barrier();
    *mb_word(16) = write + 1;
    mb_barrier();
    return (i32)len;
#endif
}

/* recv_msg(buf, cap, timeout_ms) -> frame len, 0 on timeout,
 * negative on error.  timeout 0 = poll once. */
static i32 api_recv_msg(u8 *buf, u32 cap, u32 timeout_ms)
{
    if (!buf || cap == 0)
        return -1;
#ifdef LOADER_BLE_TRANSPORT
    /* Poll the shim RX ring (filled by the GATT write callback in BT
     * RX context).  Same contract as mailbox: len | 0 timeout | <0. */
    u32 waited = 0;
    for (;;) {
        i32 rc = ble_shim_recv(buf, (u16)(cap > MB_FRAME_MAX ?
                                          MB_FRAME_MAX : cap));
        if (rc != 0)
            return rc;
        if (waited >= timeout_ms)
            return 0;
        OS_SLEEP_MS(5);
        waited += 5;
    }
#else
    if (*mb_word(0) != MB_MAGIC)
        return -3;
    u32 waited = 0;
    for (;;) {
        u32 read = *mb_word(28);
        if (*mb_word(24) != read) {
            volatile u8 *slot = (volatile u8 *)(MB_BASE + MB_H2W_OFF +
                                                 (read & (MB_SLOTS - 1)) * MB_SLOT_SIZE);
            u32 len = *(volatile u32 *)slot;
            if (len == 0 || len > MB_FRAME_MAX || len > cap) {
                *mb_word(28) = read + 1; /* drop malformed slot */
                mb_barrier();
                return -4;
            }
            for (u32 i = 0; i < len; i++)
                buf[i] = slot[4 + i];
            mb_barrier();
            *mb_word(28) = read + 1;
            mb_barrier();
            return (i32)len;
        }
        if (waited >= timeout_ms)
            return 0;
        OS_SLEEP_MS(5);
        waited += 5;
    }
#endif
}

/* ---------------- retained store (queue + settings) ----------------
 *
 * Stock FS write is not safely reachable: whether the FAT app volume
 * mounts at /NOR:/ for fs_open is unproven (notes-stock-app.md) and
 * no FS/KV entry points are pinned.  A PSRAM retained blob was tried
 * first and FAILED: the mailbox region is clobbered between app
 * launches (guest_epoch resets to 1 on relaunch, parity run
 * 2026-12-25), so PSRAM does not survive exit/relaunch here.
 *
 * What works in the emulator: a preallocated file W1STOR.BIN (4 KiB,
 * injected at build time) in the NOR app volume.  The loader locates
 * its first cluster via the same read-only FAT parse as W1DAT.BIN,
 * then reads/writes the blob inside that file's own clusters through
 * the uncached XIP alias (fat_base + 0x4000000).  Emulator NOR is
 * RAM-backed, so guest writes persist across app exit/relaunch and
 * stub disconnect; they do NOT persist across QEMU restart (the NOR
 * image file on the host is never touched -- no host-file faking),
 * and on physical hardware XIP writes would not program flash: real
 * persistence still needs the stock FS/KV write path.  FAT metadata
 * is never modified; writes are bounded to <=64 B at file offset 0.
 * Layout: +0 magic 'MRT1', +4 len u32 (<=64), +8 byte-sum cksum,
 * +16 data[64].  App owns the blob format. */
#define STORE_MAGIC 0x3154524du /* 'MRT1' LE */
#define STORE_MAX 64u
static volatile u8 *store_base; /* uncached XIP addr of W1STOR.BIN */
static u8 store_tried;

static volatile u8 *store_resolve(void)
{
    if (store_base || store_tried)
        return store_base;
    store_tried = 1;
    struct fat_vol vol;
    if (!S.ctx || fat_parse(S.ctx->fat_base, &vol))
        return NULL;
    u16 first;
    u32 size;
    if (fat_find(&vol, "W1STOR  BIN", &first, &size) ||
        first < 2 || size < 128)
        return NULL;
    u32 off = vol.data_off + (u32)(first - 2) * vol.cluster_bytes;
    store_base = (volatile u8 *)(S.ctx->fat_base + 0x4000000u + off);
    return store_base;
}

static u32 store_word(volatile u8 *b, u32 off)
{
    return (u32)b[off] | ((u32)b[off + 1] << 8) |
           ((u32)b[off + 2] << 16) | ((u32)b[off + 3] << 24);
}

static void store_put_word(volatile u8 *b, u32 off, u32 v)
{
    b[off] = (u8)v;
    b[off + 1] = (u8)(v >> 8);
    b[off + 2] = (u8)(v >> 16);
    b[off + 3] = (u8)(v >> 24);
}

static i32 api_store_read(u8 *buf, u32 cap)
{
    if (!buf || !cap)
        return -1;
    volatile u8 *b = store_resolve();
    if (!b || store_word(b, 0) != STORE_MAGIC)
        return 0;
    u32 len = store_word(b, 4);
    if (len > STORE_MAX || len > cap)
        return -2;
    u32 sum = 0;
    for (u32 i = 0; i < len; i++) {
        buf[i] = b[16 + i];
        sum += buf[i];
    }
    if (sum != store_word(b, 8))
        return -3;
    return (i32)len;
}

static i32 api_store_write(const u8 *buf, u32 len)
{
    if (!buf || len > STORE_MAX)
        return -1;
    volatile u8 *b = store_resolve();
    if (!b)
        return -2;
    u32 sum = 0;
    for (u32 i = 0; i < len; i++) {
        b[16 + i] = buf[i];
        sum += buf[i];
    }
    store_put_word(b, 4, len);
    store_put_word(b, 8, sum);
    mb_barrier();
    store_put_word(b, 0, STORE_MAGIC);
    mb_barrier();
    return (i32)len;
}

/* ---------------- Api table functions ---------------- */

static void api_present(void) { S.dirty = 1; }
static i32 api_stub95(void) { return -95; }
static u32 api_millis(void) { return LV_TICK_GET(); }

static void api_exit(i32 code)
{
    S.exit_code = code;
    S.exit_parked = 1;
    S.done = 1;
    /* Park: stop() sees done+exit_parked and leaks thread buf / app /
     * loader image instead of freeing code/stack under a live thread.
     * (Prototype exits by returning, which takes the clean path.) */
    for (;;)
        OS_SLEEP_MS(1000);
}

static i32 api_own_back(i32 on)
{
    if (on)
        api_exit(-95);
    return -95;
}

static void build_api(void)
{
    struct api_table *a = &S.api;
    mem_zero(a, sizeof(*a));
    a->abi = 1;
    a->abi_minor = 2;   /* +84/+88 retained store added (minor 2) */   /* private extension below; package header
                         * abi_minor stays 0 (validator requirement).
                         * Old apps check only abi==1 and ignore this. */
    a->width = FB_W;
    a->height = FB_H;
    a->fill_rect = (void *)fb_fill_rect;
    a->draw_text = (void *)fb_draw_text;
    a->present = (void *)api_present;
    a->next_event = (void *)api_next_event;
    a->motor = (void *)api_stub95;
    a->millis = (void *)api_millis;
    a->exit_fn = (void *)api_exit;
    a->send_msg = (void *)api_send_msg;
    a->recv_msg = (void *)api_recv_msg;
    a->load_data = (void *)api_stub95;
    a->save_data = (void *)api_stub95;
    a->get_time = (void *)api_stub95;
    a->get_battery = (void *)api_stub95;
    a->screen_on = (void *)api_stub95;
    a->lv_submit = (void *)api_stub95;
    a->own_back = (void *)api_own_back;
    a->blit_a4 = (void *)fb_blit_a4;
    a->data_blit = (void *)api_data_blit;
    a->data_info = (void *)api_data_info;
    a->store_read = (void *)api_store_read;
    a->store_write = (void *)api_store_write;
}

/* ---------------- LVGL glue (UI thread) ---------------- */

static void timer_cb(void *timer)
{
    (void)timer;
    if (S.dirty && S.img) {
        S.dirty = 0;
        LV_OBJ_INVALIDATE(S.img);
    }
}

#ifdef LOADER_PROOF_ONLY
static void proof_draw(void)
{
    fb_fill_rect(0, 0, FB_W, FB_H, 0x001f);       /* blue */
    fb_fill_rect(0, 0, FB_W, 64, 0x07ff);         /* cyan header */
    fb_text(16, 16, "W1LD LOADER M2", 0x0000);
    fb_text(16, 96, "loader.pkg from FAT", 0xffff);
    fb_text(16, 128, "lv_img framebuffer OK", 0xffff);
    fb_text(16, 176, "tap anywhere:", 0xffe0);
    /* coordinates line, redrawn on touch (clear strip first) */
    fb_fill_rect(16, 208, 380, 48, 0x001f);
    char buf[40];
    int n = 0;
    const char *labels[4] = {"x=", " y=", " c=", " n="};
    i32 vals[4] = {S.touch_x, S.touch_y, S.touch_code, S.touch_count};
    for (int k = 0; k < 4; k++) {
        const char *s = labels[k];
        while (*s && n < 38) buf[n++] = *s++;
        i32 v = vals[k];
        char tmp[12];
        int m = 0;
        if (v == 0) tmp[m++] = '0';
        while (v > 0 && m < 11) { tmp[m++] = (char)('0' + v % 10); v /= 10; }
        while (m > 0 && n < 38) buf[n++] = tmp[--m];
    }
    buf[n] = 0;
    fb_text(16, 208, buf, 0xffff);
    fb_fill_rect(16, 240, 380, 144, 0x001f);
    for (int r = 0; r < 5; r++) {
        char hb[24]; int m = 0;
        for (int k = 0; k < 2; k++) {
            u32 v = S.raw[r * 2 + k];
            for (int sh = 28; sh >= 0; sh -= 4) {
                int dgt = (v >> sh) & 15;
                hb[m++] = (char)(dgt < 10 ? '0' + dgt : 'a' + dgt - 10);
            }
            hb[m++] = ' ';
        }
        hb[m] = 0;
        fb_text(16, 240 + r * 28, hb, 0x07ff);
    }
    fb_fill_rect(S.touch_x - 8, S.touch_y - 8, 16, 16, 0xf81f);
    S.dirty = 1;
}
#endif

static void touch_cb(void *event)
{
    u8 code = LV_EVENT_GET_CODE(event);
    void *indev = LV_EVENT_GET_PARAM(event);
    i32 pt[2] = {-1, -1};
    if (indev)
        LV_INDEV_GET_POINT(indev, pt);
    i32 x = pt[0], y = pt[1];
    if (x < 0) x = 0;
    if (x >= FB_W) x = FB_W - 1;
    if (y < 0) y = 0;
    if (y >= FB_H) y = FB_H - 1;
#ifdef LOADER_PROOF_ONLY
    S.touch_count++;
    if (code == LV_EVENT_PRESSED && indev) {
        const u32 *w = (const u32 *)indev;
        for (int i = 0; i < 10; i++) S.raw[i] = w[i];
        S.touch_x = x;
        S.touch_y = y;
        S.touch_code = code;
    }
    proof_draw();
#else
    if (code == LV_EVENT_PRESSED)
        queue_push(EV_TOUCH_DOWN, (i16)x, (i16)y);
    else if (code == LV_EVENT_PRESSING)
        queue_push(EV_TOUCH_MOVE, (i16)x, (i16)y);
    else if (code == LV_EVENT_RELEASED)
        queue_push(EV_TOUCH_UP, (i16)x, (i16)y);
#endif
}

static int create_display(void)
{
    struct shim_ctx *ctx = S.ctx;
    S.fb = (u16 *)UI_MEM_ALLOC(UI_MEM_TYPE_FB, FB_BYTES, "w1_fb");
    if (!S.fb)
        return -60;
    for (u32 i = 0; i < FB_W * FB_H; i++)
        S.fb[i] = 0x0000;
    void *scr = LV_DISP_GET_SCR_ACT(ctx->disp);
    if (!scr)
        return -61;
    S.img = LV_IMG_CREATE(scr);
    if (!S.img)
        return -62;
    S.dsc.header = 4u | ((u32)FB_W << 10) | ((u32)FB_H << 21);
    S.dsc.data_size = FB_BYTES;
    S.dsc.data = (const u8 *)S.fb;
    LV_OBJ_SET_POS(S.img, 0, 0);
    LV_IMG_SET_SRC(S.img, &S.dsc);
    LV_OBJ_SET_SIZE(S.img, FB_W, FB_H);
    LV_OBJ_ADD_FLAG(S.img, LV_OBJ_FLAG_CLICKABLE);
    LV_OBJ_CLEAR_FLAG(S.img, LV_OBJ_FLAG_SCROLLABLE |
                             LV_OBJ_FLAG_SCROLL_ELASTIC |
                             LV_OBJ_FLAG_SCROLL_MOMENTUM |
                             LV_OBJ_FLAG_GESTURE_BUBBLE);
    LV_OBJ_ADD_EVENT_CB(S.img, (void *)touch_cb, LV_EVENT_PRESSED, NULL);
    LV_OBJ_ADD_EVENT_CB(S.img, (void *)touch_cb, LV_EVENT_PRESSING, NULL);
    LV_OBJ_ADD_EVENT_CB(S.img, (void *)touch_cb, LV_EVENT_RELEASED, NULL);
    S.timer = LV_TIMER_CREATE((void *)timer_cb, 20, NULL);
    if (!S.timer)
        return -63;
    S.dirty = 1;
    return 0;
}

static void destroy_display(void)
{
    if (S.timer) {
        LV_TIMER_DEL(S.timer);
        S.timer = NULL;
    }
    if (S.img) {
        LV_OBJ_DEL(S.img);
        S.img = NULL;
    }
}

/* ---------------- app thread ---------------- */

static void app_thread(void *entry, void *api, void *unused)
{
    (void)unused;
    i32 rc = ((i32 (*)(void *))entry)(api);
    S.exit_code = rc;
    S.done = 1;
    /* Returning terminates the Zephyr thread; stop() waits for done
     * plus a grace sleep before freeing the thread buffer. */
}

/* ---------------- entries ---------------- */

int loader_run(struct shim_ctx *ctx)
{
    if (!ctx || ctx->magic != SHIM_CTX_MAGIC)
        return -1;
    S.ctx = ctx;
#ifdef LOADER_BLE_TRANSPORT
    /* Register our GATT service once per boot (shim guards re-entry;
     * stock stack has no unregister).  Failure is non-fatal here:
     * send/recv surface negative codes and the app shows OFFLINE. */
    (void)ble_shim_init();
#else
    mb_init();
#endif
    int rc = create_display();
    if (rc) {
        destroy_display();
        if (S.fb) { UI_MEM_FREE(UI_MEM_TYPE_FB, S.fb); S.fb = NULL; }
        return rc;
    }
#ifdef LOADER_PROOF_ONLY
    S.touch_x = 205;
    S.touch_y = 300;
    proof_draw();
    return 0;
#else
    u32 pkg_size = 0;
    int err = 0;
    u8 *pkg = fat_read_file(ctx->fat_base, "W1A00   BIN",
                            64u + 44048u + 44048u,
                            ctx->malloc_fn, ctx->free_fn, "w1a00_pkg",
                            &pkg_size, &err);
    if (!pkg) {
        fb_text(16, 16, "W1A00.BIN missing", 0xffff);
        S.dirty = 1;
        return err;
    }
    struct wp2a_info info;
    rc = wp2a_validate(pkg, pkg_size, 0, 44048u, &info);
    if (!rc && info.image_size > 16384u) {
        /* icon-bearing image: require WP2I prefix + entry past it */
        const u8 *img = pkg + 64;
        if (!(img[0] == 'W' && img[1] == 'P' && img[2] == '2' &&
              img[3] == 'I' && info.entry >= 27664u))
            rc = -64;
    }
    if (rc) {
        ctx->free_fn(pkg);
        fb_text(16, 16, "app package invalid", 0xffff);
        S.dirty = 1;
        return rc;
    }
    S.app_img = (u8 *)wp2a_load_image(pkg, &info, ctx->malloc_fn, "w1_app");
    ctx->free_fn(pkg);
    if (!S.app_img)
        return -65;
    build_api();
    u32 buf_size = 0x118u + 8192u;
    S.thread_buf = pkg_aalloc(ctx->malloc_fn, buf_size, "w1_thread");
    if (!S.thread_buf)
        return -66;
    mem_zero(S.thread_buf, buf_size);
    void *entry = (void *)(S.app_img + info.entry + 1u);
    void *tid = OS_THREAD_CREATE(S.thread_buf, buf_size,
                                 (void *)app_thread, entry, &S.api, NULL,
                                 12, 0, 0);
    if (!tid)
        return -67;
    S.app_started = 1;
    return 0;
#endif
}

int loader_stop(void)
{
    struct shim_ctx *ctx = S.ctx;
    if (!ctx)
        return 0;
#ifndef LOADER_PROOF_ONLY
    if (S.app_started && !S.done) {
        queue_push(EV_BUTTON, 0, 0);
        for (int i = 0; i < 200 && !S.done; i++)
            OS_SLEEP_MS(5);         /* up to ~1 s, UI thread yields */
    }
    if (S.app_started && S.done && !S.exit_parked)
        OS_SLEEP_MS(30);            /* let thread termination finish */
    int clean = !S.app_started || (S.done && !S.exit_parked);
    destroy_display();
    if (!clean)
        return 1; /* leak FB/app/stack/loader: live thread may use them */
    if (S.data_offsets) { ctx->free_fn(S.data_offsets); S.data_offsets = NULL; }
    if (S.thread_buf) { pkg_afree(ctx->free_fn, S.thread_buf); S.thread_buf = NULL; }
    if (S.app_img) { pkg_afree(ctx->free_fn, S.app_img); S.app_img = NULL; }
    if (S.fb) { UI_MEM_FREE(UI_MEM_TYPE_FB, S.fb); S.fb = NULL; }
    S.app_started = 0;
    return 0;
#else
    destroy_display();
    if (S.fb) { UI_MEM_FREE(UI_MEM_TYPE_FB, S.fb); S.fb = NULL; }
    return 0;
#endif
}

int loader_key(int code)
{
#ifndef LOADER_PROOF_ONLY
    if (!S.app_started || S.done)
        return 0;
    if (code == 1) {
        queue_push(EV_BUTTON, 0, 0);
    } else if (code == 2 && !S.paused) {
        S.paused = 1;
        queue_push(EV_PAUSE, 0, 0);
    } else if (code == 3 && S.paused) {
        S.paused = 0;
        queue_push(EV_RESUME, 0, 0);
    }
#else
    (void)code;
#endif
    return 0;
}
