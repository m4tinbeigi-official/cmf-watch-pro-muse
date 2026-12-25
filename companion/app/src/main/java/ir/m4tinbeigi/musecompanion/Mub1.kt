package ir.m4tinbeigi.musecompanion

import java.util.zip.CRC32

/**
 * MUB1 bitmap record packing (phone-stub/FORMAT.md), format 1 = A4
 * alpha mask. The watch never shapes text: the phone renders Persian
 * with Vazirmatn, packs the alpha mask here, and the loader blends
 * the record's fg colour (RGB565) over the framebuffer. Raw RGB565
 * bitmaps are NOT used on the wire: A4 is 4x smaller and is the
 * format proven in the emulator channel/parity runs.
 *
 * Envelope (24 B header, LE): magic "MUB1", u8 version=1, u8 format=1,
 * u8 flags (bit0 RTL), u8 reserved, u16 w, u16 h, u16 fg RGB565,
 * u16 reserved, u32 payload_len, u32 crc32(payload).
 * Payload: row-major 4-bit alpha, high nibble first,
 * stride = ceil(w/2), alpha8 -> alpha4 via (a+8)/17.
 *
 * Pure JVM; vector-checked against phone-stub/render_fa.py packing.
 */
object Mub1 {
    const val HEADER = 24

    fun rgb565(r: Int, g: Int, b: Int): Int =
        ((r and 0xF8) shl 8) or ((g and 0xFC) shl 3) or (b shr 3)

    /** alpha: w*h bytes 0..255 row-major. fg: RGB565. rtl: flags bit0. */
    fun packA4(alpha: ByteArray, w: Int, h: Int, fg: Int, rtl: Boolean = true): ByteArray {
        require(w in 1..410 && h in 1..502) { "mask ${w}x$h out of range" }
        require(alpha.size == w * h) { "alpha ${alpha.size} != $w*$h" }
        val stride = (w + 1) / 2
        val payload = ByteArray(stride * h)
        for (y in 0 until h) {
            for (x in 0 until w) {
                val a = ((alpha[y * w + x].toInt() and 0xFF) + 8) / 17
                val i = y * stride + x / 2
                payload[i] = if (x and 1 == 1) {
                    (payload[i].toInt() or a).toByte()
                } else {
                    (payload[i].toInt() or (a shl 4)).toByte()
                }
            }
        }
        val out = ByteArray(HEADER + payload.size)
        "MUB1".toByteArray(Charsets.US_ASCII).copyInto(out, 0)
        out[4] = 1 // version
        out[5] = 1 // format A4
        out[6] = if (rtl) 1 else 0
        out[7] = 0
        Wire.putU16(out, 8, w)
        Wire.putU16(out, 10, h)
        Wire.putU16(out, 12, fg)
        Wire.putU16(out, 14, 0)
        Wire.putU32(out, 16, payload.size.toLong())
        Wire.putU32(out, 20, CRC32().apply { update(payload) }.value)
        payload.copyInto(out, HEADER)
        return out
    }
}
