package ir.m4tinbeigi.musecompanion

import java.util.zip.CRC32

/**
 * Host-channel wire framing, byte-identical to channel/wire.py.
 *
 * Frame (<=128 B, one BLE GATT notification/write):
 *   type u8, flags u8, turn u16le, seq u16le, payload_len u16le,
 *   payload[<=118], crc16-ccitt u16le over header+payload.
 *
 * Pure JVM (no Android imports) so it is unit-testable on the host and
 * cross-checked against the Python reference with shared vectors
 * (companion/tools/vectors.py, app/src/test/.../WireTest.kt).
 */
object Wire {
    const val PAYLOAD_MAX = 118
    const val FRAME_MAX = 128

    const val HELLO = 0x01
    const val HELLO_ACK = 0x02
    const val PTT_START = 0x10
    const val AUDIO_UP = 0x11
    const val PTT_STOP = 0x12
    const val PTT_CANCEL = 0x13
    const val STATE = 0x20
    const val TTS_START = 0x23
    const val AUDIO_DOWN = 0x24
    const val TTS_END = 0x25
    const val PLAY_DONE = 0x26
    const val ERROR = 0x30
    const val PING = 0x31
    const val PONG = 0x32
    const val CAPTION = 0x40
    const val ACK = 0x41
    const val PHONE_REQ = 0x50
    const val PHONE_RESP = 0x51
    const val APPROVAL_REQ = 0x60
    const val APPROVAL_DECISION = 0x61
    const val HISTORY_META = 0x63
    const val NOTE_START = 0x64
    const val NOTE_STOP = 0x65
    const val QUEUE_ITEM = 0x66
    const val QUEUE_ACK = 0x67

    const val PURPOSE_CAPTION = 0
    const val PURPOSE_APPROVAL = 1
    const val PURPOSE_HISTORY = 2
    const val PURPOSE_TRANSCRIPT = 3
    const val FLAG_LAST = 0x01

    const val STATE_THINKING = 1
    const val STATE_SPEAKING = 2
    const val STATE_IDLE = 3
    const val STATE_ERROR = 4

    /** Largest bitmap record the watch arena accepts (PARITY.md). */
    const val RECORD_MAX = 4608

    val NAMES: Map<Int, String> = mapOf(
        HELLO to "HELLO", HELLO_ACK to "HELLO_ACK",
        PTT_START to "PTT_START", AUDIO_UP to "AUDIO_UP",
        PTT_STOP to "PTT_STOP", PTT_CANCEL to "PTT_CANCEL",
        STATE to "STATE", TTS_START to "TTS_START",
        AUDIO_DOWN to "AUDIO_DOWN", TTS_END to "TTS_END",
        PLAY_DONE to "PLAY_DONE", ERROR to "ERROR",
        PING to "PING", PONG to "PONG", CAPTION to "CAPTION",
        ACK to "ACK", PHONE_REQ to "PHONE_REQ",
        PHONE_RESP to "PHONE_RESP", APPROVAL_REQ to "APPROVAL_REQ",
        APPROVAL_DECISION to "APPROVAL_DECISION",
        HISTORY_META to "HISTORY_META", NOTE_START to "NOTE_START",
        NOTE_STOP to "NOTE_STOP", QUEUE_ITEM to "QUEUE_ITEM",
        QUEUE_ACK to "QUEUE_ACK",
    )

    class Frame(
        val type: Int,
        val flags: Int,
        val turn: Int,
        val seq: Int,
        val payload: ByteArray,
    ) {
        override fun toString(): String =
            "${NAMES[type] ?: "0x%02x".format(type)} turn=$turn seq=$seq len=${payload.size}"
    }

    fun crc16(data: ByteArray, off: Int = 0, len: Int = data.size - off): Int {
        var crc = 0xFFFF
        for (i in off until off + len) {
            crc = crc xor ((data[i].toInt() and 0xFF) shl 8)
            repeat(8) {
                crc = if (crc and 0x8000 != 0) ((crc shl 1) xor 0x1021) and 0xFFFF
                      else (crc shl 1) and 0xFFFF
            }
        }
        return crc
    }

    fun encode(type: Int, turn: Int, seq: Int, payload: ByteArray = ByteArray(0),
               flags: Int = 0): ByteArray {
        require(payload.size <= PAYLOAD_MAX) { "payload ${payload.size} > $PAYLOAD_MAX" }
        val out = ByteArray(10 + payload.size)
        out[0] = type.toByte()
        out[1] = flags.toByte()
        putU16(out, 2, turn)
        putU16(out, 4, seq)
        putU16(out, 6, payload.size)
        payload.copyInto(out, 8)
        putU16(out, 8 + payload.size, crc16(out, 0, 8 + payload.size))
        return out
    }

    /** Throws IllegalArgumentException on short/bad-length/bad-CRC frames. */
    fun decode(frame: ByteArray): Frame {
        require(frame.size >= 10) { "short frame" }
        val type = frame[0].toInt() and 0xFF
        val flags = frame[1].toInt() and 0xFF
        val turn = getU16(frame, 2)
        val seq = getU16(frame, 4)
        val plen = getU16(frame, 6)
        require(frame.size == 10 + plen && plen <= PAYLOAD_MAX) {
            "bad length plen=$plen frame=${frame.size}"
        }
        require(crc16(frame, 0, 8 + plen) == getU16(frame, 8 + plen)) {
            "crc16 mismatch"
        }
        return Frame(type, flags, turn, seq, frame.copyOfRange(8, 8 + plen))
    }

    /**
     * Reliable CAPTION stream frames for one MUB1 record, exactly as
     * channel/phone_stub.py send_caption(): chunk 0 payload =
     * total_len u32le + record_crc32 u32le + first 110 B; later chunks
     * carry 118 B. Purpose rides in flags bits 1-2, FLAG_LAST on the
     * final chunk.
     */
    fun captionFrames(record: ByteArray, turn: Int, purpose: Int): List<ByteArray> {
        require(record.size <= RECORD_MAX) {
            "record ${record.size} B > watch arena $RECORD_MAX B"
        }
        val crc = CRC32().apply { update(record) }.value
        val chunks = ArrayList<ByteArray>()
        val firstLen = minOf(PAYLOAD_MAX - 8, record.size)
        val first = ByteArray(8 + firstLen)
        putU32(first, 0, record.size.toLong())
        putU32(first, 4, crc)
        record.copyInto(first, 8, 0, firstLen)
        chunks.add(first)
        var off = firstLen
        while (off < record.size) {
            val n = minOf(PAYLOAD_MAX, record.size - off)
            chunks.add(record.copyOfRange(off, off + n))
            off += n
        }
        return chunks.mapIndexed { seq, chunk ->
            val flags = (purpose shl 1) or
                (if (seq == chunks.size - 1) FLAG_LAST else 0)
            encode(CAPTION, turn, seq, chunk, flags)
        }
    }

    /** ACK payload: acked_type u8, base_contiguous_seq u16, bitmap32 u32, status u8. */
    class Ack(val ackedType: Int, val base: Int, val bitmap: Long, val status: Int)

    fun parseAck(payload: ByteArray): Ack? {
        if (payload.size < 8) return null
        return Ack(
            ackedType = payload[0].toInt() and 0xFF,
            base = getU16(payload, 1),
            bitmap = getU32(payload, 3),
            status = payload[7].toInt() and 0xFF,
        )
    }

    // -- little-endian helpers ---------------------------------------
    fun putU16(buf: ByteArray, off: Int, v: Int) {
        buf[off] = (v and 0xFF).toByte()
        buf[off + 1] = ((v shr 8) and 0xFF).toByte()
    }

    fun putU32(buf: ByteArray, off: Int, v: Long) {
        for (i in 0..3) buf[off + i] = ((v shr (8 * i)) and 0xFF).toByte()
    }

    fun getU16(buf: ByteArray, off: Int): Int =
        (buf[off].toInt() and 0xFF) or ((buf[off + 1].toInt() and 0xFF) shl 8)

    fun getU32(buf: ByteArray, off: Int): Long {
        var v = 0L
        for (i in 0..3) v = v or ((buf[off + i].toLong() and 0xFF) shl (8 * i))
        return v
    }

    /** Payload builder: u8/u16le/u32le fields in order. */
    fun payload(vararg fields: Any): ByteArray {
        var size = 0
        for (f in fields) size += when (f) {
            is Byte -> 1; is Int -> 2; is Long -> 4; is ByteArray -> f.size
            else -> throw IllegalArgumentException("payload field $f")
        }
        val out = ByteArray(size)
        var off = 0
        for (f in fields) when (f) {
            is Byte -> out[off++] = f
            is Int -> { putU16(out, off, f); off += 2 }
            is Long -> { putU32(out, off, f); off += 4 }
            is ByteArray -> { f.copyInto(out, off); off += f.size }
        }
        return out
    }
}
