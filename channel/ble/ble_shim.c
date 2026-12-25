/*
 * ble_shim.c — UNPROVEN skeleton. NEVER RUN on emulator or hardware.
 * See ble_shim.h and ../../BLE.md for evidence and caveats.
 *
 * Stock entry points (guest addresses, Thumb bit set):
 *   bt_gatt_service_register  0x101421b1 (wrapper -> impl 0x100fae10)
 *   bt_gatt_notify_cb         0x1014220b (wrapper -> impl 0x100fafd0)
 *   bt_gatt_get_mtu           0x101421cd (wrapper -> impl 0x10145204)
 *   bt_manager_register_service 0x100ee179 (desc = {?, svc @+4, node @+0x10})
 *   malloc(size, tag)         0x1013de53 (reverse/common/stock.h)
 * CCC read/write callbacks (stock): 0x10144ff9 / 0x100fa12d.
 * Primary-service / char-decl read callbacks (stock): 0x10145039 / 0x10145185.
 */
#include "ble_shim.h"

typedef int32_t ssize_t; /* freestanding: no sys/types.h */

/* ---- stock types (layouts proven by disassembly, BLE.md) ---- */

struct bt_uuid {
    uint8_t type;          /* 0=16-bit, 1=32-bit, 2=128-bit */
    uint8_t val[16];       /* val16 @+2, val32 @+4, val128 @+1 (LE storage) */
};                         /* NOTE: real bt_uuid_128 is {u8 type; u8 val[16]} = 17 B,
                              padded to 20 in tables; keep 20 B stride here. */

typedef ssize_t (*bt_gatt_attr_read_cb)(void *conn, const void *attr,
                                        void *buf, uint16_t len,
                                        uint16_t offset);
typedef ssize_t (*bt_gatt_attr_write_cb)(void *conn, const void *attr,
                                         const void *buf, uint16_t len,
                                         uint16_t offset, uint8_t flags);

struct bt_gatt_attr {              /* stride 20 B */
    const struct bt_uuid *uuid;
    bt_gatt_attr_read_cb read;
    bt_gatt_attr_write_cb write;
    void *user_data;
    uint16_t handle;               /* @+16, 0 = assign on register */
    uint8_t perm;                  /* @+18: 1 read, 2 write, 3 rw, 0xc enc */
    uint8_t _pad;
};

struct bt_gatt_chrc {              /* user_data of char decl attr */
    const struct bt_uuid *uuid;
    uint16_t value_handle;         /* filled by stack? UNVERIFIED */
    uint8_t properties;            /* 0x04 w/o rsp, 0x08 write, 0x10 notify */
    uint8_t _pad;
};

struct bt_gatt_ccc {               /* user_data of CCC attr; exact stock
                                      layout UNVERIFIED (super svc CCC
                                      user_data spaced 0x40 apart) */
    uint8_t cfg[0x40];
};

struct bt_gatt_service {
    struct bt_gatt_attr *attrs;
    uint16_t attr_count;           /* @+4 */
    uint16_t _pad;
    void *next;                    /* @+8, stack list link */
};

struct bt_gatt_notify_params {
    const struct bt_uuid *uuid;    /* @0, may be NULL if attr set */
    const struct bt_gatt_attr *attr; /* @+4 */
    const void *data;              /* @+8 */
    uint16_t len;                  /* @+0xc */
    uint16_t _pad;
    void (*func)(void *conn, void *user_data); /* @+0x10, may be NULL */
    void *user_data;               /* @+0x14 */
    uint8_t flag;                  /* @+0x16 */
    uint8_t _pad2;
};

/* Vendor manager desc: {?, bt_gatt_service @+4, list node @+0x10} */
struct bt_manager_service_desc {
    void *unknown0;
    struct bt_gatt_service svc;
    void *node_next;
    void *node_prev;
};

/* ---- stock functions ---- */

typedef int (*register_fn)(struct bt_gatt_service *svc);
typedef int (*notify_cb_fn)(void *conn, struct bt_gatt_notify_params *params);
typedef uint16_t (*get_mtu_fn)(void *conn);
/* stock malloc is malloc(size, tag) -- reverse/common/stock.h,
 * proven in emulator; a 1-arg call would pass a garbage tag. */
typedef void *(*malloc_fn)(size_t size, const char *tag);

#define STOCK_REGISTER   ((register_fn)  0x101421b1u)
#define STOCK_NOTIFY_CB  ((notify_cb_fn) 0x1014220bu)
#define STOCK_GET_MTU    ((get_mtu_fn)   0x101421cdu)
#ifndef STOCK_MALLOC
#define STOCK_MALLOC     ((malloc_fn)    0x1013de53u)
#endif
#define STOCK_CCC_READ   ((bt_gatt_attr_read_cb)  0x10144ff9u)
#define STOCK_CCC_WRITE  ((bt_gatt_attr_write_cb) 0x100fa12du)
#define STOCK_SVC_READ   ((bt_gatt_attr_read_cb)  0x10145039u)
#define STOCK_CHRC_READ  ((bt_gatt_attr_read_cb) 0x10145185u)

/* Manager state: single conn pointer at 0x18022e20+0 (BLE.md section 3).
 * Reading it directly is fragile; UNVERIFIED alternative is tracking conn
 * via our own bt_conn_cb. Skeleton uses the manager pointer. */
#define MANAGER_CONN (*(void *volatile *)0x18022e20u)

/* Well-known 16-bit UUIDs as bt_uuid_16 {type=0, pad, val16 @+2} */
static const struct bt_uuid uuid_primary_service = { 0, {0, 0x00, 0x28} };
static const struct bt_uuid uuid_chrc_decl       = { 0, {0, 0x03, 0x28} };
static const struct bt_uuid uuid_ccc             = { 0, {0, 0x02, 0x29} };

/* Our 128-bit UUIDs: replace with project-allocated values.
 * Stored little-endian (byte-reversed canonical), per stock tables.
 * Canonical placeholder: 6d757365-0001-4000-8000-000000000001 ("muse" svc),
 * write char ...0002, notify char ...0003. */
static const struct bt_uuid uuid_svc = { 2, {
    0x01,0x00,0x00,0x00,0x00,0x00,0x00,0x80,0x00,0x40,0x01,0x00,0x65,0x73,0x75,0x6d } };
static const struct bt_uuid uuid_write = { 2, {
    0x02,0x00,0x00,0x00,0x00,0x00,0x00,0x80,0x00,0x40,0x01,0x00,0x65,0x73,0x75,0x6d } };
static const struct bt_uuid uuid_notify = { 2, {
    0x03,0x00,0x00,0x00,0x00,0x00,0x00,0x80,0x00,0x40,0x01,0x00,0x65,0x73,0x75,0x6d } };

/* ---- RX ring: write cb (BT RX context) -> app thread ---- */

#define RX_SLOTS 8u
static volatile uint8_t rx_head, rx_tail;
static uint8_t rx_frames[RX_SLOTS][BLE_SHIM_FRAME_MAX];
static uint16_t rx_lens[RX_SLOTS];

static ssize_t on_write(void *conn, const void *attr, const void *buf,
                        uint16_t len, uint16_t offset, uint8_t flags)
{
    (void)conn; (void)attr; (void)flags;
    if (offset != 0 || len == 0 || len > BLE_SHIM_FRAME_MAX)
        return -22; /* -EINVAL-ish; exact ATT error mapping UNVERIFIED */
    uint8_t next = (uint8_t)((rx_head + 1u) % RX_SLOTS);
    if (next == rx_tail)
        return -12; /* ring full: apply backpressure, drop nothing silently */
    const uint8_t *src = (const uint8_t *)buf;
    for (uint16_t i = 0; i < len; i++)
        rx_frames[rx_head][i] = src[i];
    rx_lens[rx_head] = len;
    rx_head = next;
    return (ssize_t)len;
}

/* ---- persistent service structures (leaked on purpose: no unregister) ---- */

static struct bt_manager_service_desc *desc;
static struct bt_gatt_attr *attrs;
static struct bt_gatt_chrc *chrc_write, *chrc_notify;
static struct bt_gatt_ccc *ccc;
static const struct bt_gatt_attr *notify_value_attr;

enum { A_SVC, A_WRITE_DECL, A_WRITE_VAL, A_NOTIFY_DECL, A_NOTIFY_VAL, A_CCC,
       A_COUNT };

int ble_shim_init(void)
{
    if (desc)
        return 0; /* already registered this boot; re-register would dup */

    desc = STOCK_MALLOC(sizeof(*desc), "muse_ble");
    attrs = STOCK_MALLOC(sizeof(*attrs) * A_COUNT, "muse_ble");
    chrc_write = STOCK_MALLOC(sizeof(*chrc_write), "muse_ble");
    chrc_notify = STOCK_MALLOC(sizeof(*chrc_notify), "muse_ble");
    ccc = STOCK_MALLOC(sizeof(*ccc), "muse_ble");
    if (!desc || !attrs || !chrc_write || !chrc_notify || !ccc)
        return -12;

    for (unsigned i = 0; i < sizeof(*desc); i++)
        ((uint8_t *)desc)[i] = 0;
    for (unsigned i = 0; i < sizeof(*ccc); i++)
        ccc->cfg[i] = 0;

    chrc_write->uuid = &uuid_write;
    chrc_write->value_handle = 0;
    chrc_write->properties = 0x0c; /* write + write-without-response */
    chrc_notify->uuid = &uuid_notify;
    chrc_notify->value_handle = 0;
    chrc_notify->properties = 0x10; /* notify */

    attrs[A_SVC]         = (struct bt_gatt_attr){
        &uuid_primary_service, STOCK_SVC_READ, 0, (void *)&uuid_svc, 0, 1, 0 };
    attrs[A_WRITE_DECL]  = (struct bt_gatt_attr){
        &uuid_chrc_decl, STOCK_CHRC_READ, 0, chrc_write, 0, 1, 0 };
    attrs[A_WRITE_VAL]   = (struct bt_gatt_attr){
        &uuid_write, 0, on_write, 0, 0, 2, 0 };
    attrs[A_NOTIFY_DECL] = (struct bt_gatt_attr){
        &uuid_chrc_decl, STOCK_CHRC_READ, 0, chrc_notify, 0, 1, 0 };
    attrs[A_NOTIFY_VAL]  = (struct bt_gatt_attr){
        &uuid_notify, 0, 0, 0, 0, 3, 0 };
    attrs[A_CCC]         = (struct bt_gatt_attr){
        &uuid_ccc, STOCK_CCC_READ, STOCK_CCC_WRITE, ccc, 0, 3, 0 };

    notify_value_attr = &attrs[A_NOTIFY_VAL];

    desc->svc.attrs = attrs;
    desc->svc.attr_count = A_COUNT;
    desc->svc.next = 0;

    /* Direct stack register. Alternative: bt_manager_register_service
     * 0x100ee179(desc), which also links desc into the manager list —
     * prefer that if manager bookkeeping (conn-speed, busy) must see us;
     * UNVERIFIED which is safer. Skeleton uses the plain stack call. */
    return STOCK_REGISTER(&desc->svc);
}

int ble_shim_send(const uint8_t *frame, uint16_t len)
{
    if (!desc || len == 0 || len > BLE_SHIM_FRAME_MAX)
        return -22;
    void *conn = MANAGER_CONN;
    if (!conn)
        return -128; /* not connected (stock notify uses -128 likewise) */
    if (STOCK_GET_MTU(conn) < BLE_SHIM_MTU_MIN)
        return -27;  /* frame would exceed mtu-3; manager send uses -27 */

    struct bt_gatt_notify_params params = { 0 };
    params.attr = notify_value_attr;
    params.data = frame;
    params.len = len;
    /* conn != NULL: notify this conn only. CCC subscription state is
     * checked by the stack on the conn==NULL path; whether it is checked
     * here is UNVERIFIED — companion must subscribe before expecting data. */
    return STOCK_NOTIFY_CB(conn, &params); /* -12 = backpressure, retry */
}

int ble_shim_recv(uint8_t *buf, uint16_t cap)
{
    if (rx_tail == rx_head)
        return 0;
    uint16_t len = rx_lens[rx_tail];
    if (cap < len)
        return -22;
    for (uint16_t i = 0; i < len; i++)
        buf[i] = rx_frames[rx_tail][i];
    rx_tail = (uint8_t)((rx_tail + 1u) % RX_SLOTS);
    return (int)len;
}

uint16_t ble_shim_mtu(void)
{
    void *conn = MANAGER_CONN;
    return conn ? STOCK_GET_MTU(conn) : 0;
}
