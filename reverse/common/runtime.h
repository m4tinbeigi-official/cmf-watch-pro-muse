/* Freestanding memcpy/memset family for shim/loader images (no libc).
 * Volatile loops so clang does not turn them into calls to themselves. */
#ifndef RUNTIME_H
#define RUNTIME_H
#include "stock.h"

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

#endif
