package ir.m4tinbeigi.musecompanion

/**
 * IMA-ADPCM (standard IMA/DVI, 4 bit/sample, low nibble first),
 * byte-identical port of phone-stub/voice/protocol.py.
 * Uplink: watch mic 8 kHz = 4 KB/s. Downlink: TTS 16 kHz = 8 KB/s.
 * Pure JVM; shared vectors in AdpcmTest / tools/vectors.py.
 */
object Adpcm {
    val STEP = intArrayOf(
        7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37,
        41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173,
        190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658,
        724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066,
        2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
        6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289,
        16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
    )
    val INDEX = intArrayOf(-1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8)

    class Encoder {
        private var pred = 0
        private var idx = 0

        fun encodeSample(sample: Int): Int {
            val step = STEP[idx]
            var diff = sample - pred
            var code = 0
            if (diff < 0) {
                code = 8
                diff = -diff
            }
            var delta = step shr 3
            if (diff >= step) {
                code = code or 4; diff -= step; delta += step
            }
            if (diff >= step shr 1) {
                code = code or 2; diff -= step shr 1; delta += step shr 1
            }
            if (diff >= step shr 2) {
                code = code or 1; delta += step shr 2
            }
            pred += if (code and 8 != 0) -delta else delta
            pred = pred.coerceIn(-32768, 32767)
            idx = (idx + INDEX[code]).coerceIn(0, 88)
            return code
        }

        /** Odd sample counts are padded by repeating the last sample,
         *  matching the Python reference. */
        fun encode(samples: ShortArray): ByteArray {
            val n = if (samples.size % 2 == 0) samples.size else samples.size + 1
            val out = ByteArray(n / 2)
            var i = 0
            while (i < n) {
                val a = samples[minOf(i, samples.size - 1)].toInt()
                val b = samples[minOf(i + 1, samples.size - 1)].toInt()
                out[i / 2] = (encodeSample(a) or (encodeSample(b) shl 4)).toByte()
                i += 2
            }
            return out
        }
    }

    class Decoder {
        private var pred = 0
        private var idx = 0

        fun decodeCode(code: Int): Int {
            val step = STEP[idx]
            var delta = step shr 3
            if (code and 4 != 0) delta += step
            if (code and 2 != 0) delta += step shr 1
            if (code and 1 != 0) delta += step shr 2
            pred += if (code and 8 != 0) -delta else delta
            pred = pred.coerceIn(-32768, 32767)
            idx = (idx + INDEX[code]).coerceIn(0, 88)
            return pred
        }

        fun decode(data: ByteArray): ShortArray {
            val out = ShortArray(data.size * 2)
            for (i in data.indices) {
                val b = data[i].toInt() and 0xFF
                out[i * 2] = decodeCode(b and 0x0F).toShort()
                out[i * 2 + 1] = decodeCode(b shr 4).toShort()
            }
            return out
        }
    }
}
