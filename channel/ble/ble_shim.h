/*
 * ble_shim.h — UNPROVEN skeleton. NEVER RUN on emulator or hardware.
 *
 * Purpose: show the shape of a loader transport shim that registers our own
 * GATT service through the WP1 stock Zephyr-fork stack, replacing the
 * shared-memory mailbox while keeping the identical <=128 B frame format
 * (type/flags/turn/seq/payload_len/payload/crc16, payload <=118 B).
 * Evidence for every address/signature: ../../BLE.md.
 *
 * Compile-check only:
 *   clang -target thumbv7em-none-eabi -ffreestanding -c ble_shim.c
 */
#ifndef BLE_SHIM_H
#define BLE_SHIM_H

#include <stdint.h>
#include <stddef.h>

#define BLE_SHIM_FRAME_MAX 128u   /* one frame per notification/write */
#define BLE_SHIM_MTU_MIN   131u   /* 128 B frame + 3 B ATT header */

/* Frame interface matching the loader mailbox shim semantics:
 * send: queue one whole frame (len <= BLE_SHIM_FRAME_MAX) as one GATT
 *       notification. Returns 0 queued, -12 backpressure (stock notify
 *       buffer pool empty; retry after a short sleep), other <0 error.
 * recv: copy one received frame (from companion write-without-response)
 *       into buf. Returns frame length, 0 if none pending, <0 error.
 * init: allocate persistent service structures and register once per boot
 *       (stock stack has no unregister; structures intentionally leak).
 *       Returns 0 on success. Must run after bt_manager init.
 * mtu:  negotiated MTU of the current connection, 0 if not connected.
 */
int ble_shim_init(void);
int ble_shim_send(const uint8_t *frame, uint16_t len);
int ble_shim_recv(uint8_t *buf, uint16_t cap);
uint16_t ble_shim_mtu(void);

#endif /* BLE_SHIM_H */
