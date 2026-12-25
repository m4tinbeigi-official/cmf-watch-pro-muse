package ir.m4tinbeigi.musecompanion

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import java.io.File
import kotlin.math.ceil

/**
 * Phone-side Persian renderer: Vazirmatn + Android text shaping
 * (HarfBuzz/bidi in the platform), word-wrapped, right-aligned,
 * tight-cropped, packed as a MUB1 A4 record (see Mub1.kt). Mirrors
 * phone-stub/render_fa.py parameters proven in the emulator:
 * caption max_w=380 size=20 bold fg green; approval size=20 bold
 * white; history size=16; transcript size=18.
 *
 * Font: assets/fonts/Vazirmatn-Bold.ttf + Vazirmatn-Regular.ttf
 * (OFL-1.1, not committed as binaries -- see assets/fonts/README.md
 * and tools/fetch-vazirmatn.sh). If the asset is missing we fall
 * back to the system bold font, which still shapes Persian, and log
 * it loudly: glyphs will not match the emulator screenshots.
 *
 * Records must fit the watch arena (Wire.RECORD_MAX = 4608 B); the
 * renderer shrinks the font stepwise until the record fits, then
 * truncates with "…" as a last resort rather than emitting a record
 * the watch would reject (status 3).
 */
class CaptionRenderer(private val context: Context) {

    private val bold: Typeface by lazy { loadFont("fonts/Vazirmatn-Bold.ttf", Typeface.DEFAULT_BOLD) }
    private val regular: Typeface by lazy { loadFont("fonts/Vazirmatn-Regular.ttf", Typeface.DEFAULT) }

    private fun loadFont(asset: String, fallback: Typeface): Typeface {
        return try {
            Typeface.createFromAsset(context.assets, asset)
        } catch (e: Exception) {
            LogBus.log("renderer: $asset missing (${e.message}); " +
                "falling back to system font -- run tools/fetch-vazirmatn.sh")
            fallback
        }
    }

    /** Render [text] to a MUB1 A4 record. [fg] is RGB565. */
    fun render(
        text: String,
        maxW: Int = 380,
        sizePx: Float = 20f,
        boldText: Boolean = true,
        fg: Int = FG_GREEN,
    ): ByteArray {
        var size = sizePx
        var body = text.trim()
        while (true) {
            val record = renderOnce(body, maxW, size, boldText, fg)
            if (record.size <= Wire.RECORD_MAX) return record
            if (size > 13f) {
                size -= 1f
                continue
            }
            if (body.length <= 8) return record // give up shrinking; watch NAKs status 3
            body = body.dropLast(8).trimEnd() + "…"
        }
    }

    private fun renderOnce(text: String, maxW: Int, sizePx: Float,
                           boldText: Boolean, fg: Int): ByteArray {
        val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            typeface = if (boldText) bold else regular
            textSize = sizePx
            color = Color.WHITE
            textAlign = Paint.Align.RIGHT
        }
        val lines = wrap(paint, text, maxW.toFloat())
        val pad = 2
        val width = (lines.maxOf { paint.measureText(it) }.let { ceil(it).toInt() } + 2 * pad)
            .coerceIn(1, 410)
        val fm = paint.fontMetrics
        val pitch = sizePx * 1.5f
        val height = (pitch * (lines.size - 1) + (fm.descent - fm.ascent)).toInt()
            .coerceIn(1, 502)
        val bmp = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bmp)
        lines.forEachIndexed { i, line ->
            // drawText shapes + bidi-orders the RTL run; RIGHT align
            // anchors the shaped line at the right edge.
            canvas.drawText(line, (width - pad).toFloat(), -fm.ascent + i * pitch, paint)
        }
        // Tight-crop to ink bbox (+1 px breathing room), like render_fa.py.
        val pixels = IntArray(width * height)
        bmp.getPixels(pixels, 0, width, 0, 0, width, height)
        bmp.recycle()
        var x0 = width; var y0 = height; var x1 = -1; var y1 = -1
        for (y in 0 until height) for (x in 0 until width) {
            if (Color.alpha(pixels[y * width + x]) > 0) {
                if (x < x0) x0 = x
                if (y < y0) y0 = y
                if (x > x1) x1 = x
                if (y > y1) y1 = y
            }
        }
        require(x1 >= 0) { "text rendered empty: $text" }
        x0 = maxOf(0, x0 - 1); y0 = maxOf(0, y0 - 1)
        x1 = minOf(width - 1, x1 + 1); y1 = minOf(height - 1, y1 + 1)
        val w = x1 - x0 + 1
        val h = y1 - y0 + 1
        val alpha = ByteArray(w * h)
        for (y in 0 until h) for (x in 0 until w) {
            alpha[y * w + x] = Color.alpha(pixels[(y + y0) * width + (x + x0)]).toByte()
        }
        return Mub1.packA4(alpha, w, h, fg, rtl = true)
    }

    /** Greedy word wrap on shaped widths; explicit \n = paragraph. */
    private fun wrap(paint: Paint, text: String, maxW: Float): List<String> {
        val lines = ArrayList<String>()
        for (para in text.split("\n")) {
            var cur = ""
            for (word in para.split(Regex("\\s+")).filter { it.isNotEmpty() }) {
                val cand = if (cur.isEmpty()) word else "$cur $word"
                if (cur.isNotEmpty() && paint.measureText(cand) > maxW) {
                    lines.add(cur)
                    cur = word
                } else {
                    cur = cand
                }
            }
            if (cur.isNotEmpty()) lines.add(cur)
        }
        return lines.ifEmpty { listOf(text) }
    }

    companion object {
        val FG_GREEN: Int = Mub1.rgb565(46, 204, 113)
        val FG_WHITE: Int = Mub1.rgb565(255, 255, 255)

        /** True if the Vazirmatn asset was bundled at build time. */
        fun fontBundled(context: Context): Boolean = try {
            context.assets.open("fonts/Vazirmatn-Bold.ttf").use { true }
        } catch (e: Exception) {
            File(context.filesDir, "fonts/Vazirmatn-Bold.ttf").exists()
        }
    }
}
