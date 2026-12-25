package ir.m4tinbeigi.musecompanion

import android.util.Base64
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Muse backend bridge. The watch is a face/voice terminal; the
 * phone owns internet/VPN and talks to Muse through this interface.
 *
 * No endpoint or credential is hardcoded anywhere. The user configures
 * their own bridge server in the app settings (endpoint + token are
 * placeholders in SharedPreferences); until then [StubMuseBridge]
 * echoes locally so the whole watch loop can be exercised offline.
 *
 * TODO(real Muse): point [HttpMuseBridge] at a server that accepts
 *   POST {endpoint}/v1/turn
 *   Authorization: Bearer {token}
 *   {"locale":"fa-IR","sample_rate":8000,
 *    "audio_pcm16_b64":"<watch mic PCM16 LE, may be empty>",
 *    "text":"<transcript or typed text, may be empty>",
 *    "location":{"lat":..,"lon":..,"accuracy_m":..} | null,
 *    "photo_path":"<last phone photo, server may ignore>"}
 *   -> 200 {"transcript":"...","answer":"..."}
 * That server is where Persian STT + Muse + memory live; the phone
 * only does TTS (fa-IR) of "answer" and caption rendering.
 */
interface MuseBridge {
    class Context(
        val latitude: Double? = null,
        val longitude: Double? = null,
        val accuracyM: Float? = null,
        val photoPath: String? = null,
    )

    class Reply(val transcript: String?, val answer: String)

    /** Watch-mic turn: PCM16 mono at [sampleRate] (8000 from watch). */
    fun voiceTurn(pcm: ShortArray, sampleRate: Int, ctx: Context): Reply

    /** Text turn (phone STT result, approval follow-ups, tests). */
    fun textTurn(text: String, ctx: Context): Reply

    fun onApprovalDecision(id: Int, approved: Boolean) {}
}

/** Offline echo stub: proves the loop, answers nothing real. */
class StubMuseBridge : MuseBridge {
    override fun voiceTurn(pcm: ShortArray, sampleRate: Int,
                           ctx: MuseBridge.Context): MuseBridge.Reply {
        val secs = if (sampleRate > 0) pcm.size.toFloat() / sampleRate else 0f
        LogBus.log("bridge(stub): voice turn ${pcm.size} samples @${sampleRate}Hz " +
            "(${String.format("%.1f", secs)}s) -- no STT/Muse endpoint configured")
        return MuseBridge.Reply(
            transcript = null,
            answer = "صدات رسید، ولی هنوز به Muse وصل نیستم. " +
                "آدرس سرور رو توی تنظیمات اپ وارد کن.",
        )
    }

    override fun textTurn(text: String, ctx: MuseBridge.Context): MuseBridge.Reply {
        LogBus.log("bridge(stub): text turn \"$text\"")
        return MuseBridge.Reply(text, "گفتی: $text")
    }

    override fun onApprovalDecision(id: Int, approved: Boolean) {
        LogBus.log("bridge(stub): approval id=$id ${if (approved) "APPROVE" else "DENY"}")
    }
}

/** User-configured HTTP bridge; see contract in [MuseBridge] doc. */
class HttpMuseBridge(
    private val endpoint: String,
    private val token: String,
) : MuseBridge {

    override fun voiceTurn(pcm: ShortArray, sampleRate: Int,
                           ctx: MuseBridge.Context): MuseBridge.Reply {
        val bytes = ByteArray(pcm.size * 2)
        for (i in pcm.indices) Wire.putU16(bytes, i * 2, pcm[i].toInt())
        return post(JSONObject().apply {
            put("locale", "fa-IR")
            put("sample_rate", sampleRate)
            put("audio_pcm16_b64", Base64.encodeToString(bytes, Base64.NO_WRAP))
            put("text", "")
            putContext(ctx)
        })
    }

    override fun textTurn(text: String, ctx: MuseBridge.Context): MuseBridge.Reply =
        post(JSONObject().apply {
            put("locale", "fa-IR")
            put("sample_rate", 0)
            put("audio_pcm16_b64", "")
            put("text", text)
            putContext(ctx)
        })

    private fun JSONObject.putContext(ctx: MuseBridge.Context) {
        if (ctx.latitude != null && ctx.longitude != null) {
            put("location", JSONObject().apply {
                put("lat", ctx.latitude)
                put("lon", ctx.longitude)
                put("accuracy_m", (ctx.accuracyM ?: -1f).toDouble())
            })
        } else {
            put("location", JSONObject.NULL)
        }
        put("photo_path", ctx.photoPath ?: "")
    }

    private fun post(body: JSONObject): MuseBridge.Reply {
        val url = URL(endpoint.trimEnd('/') + "/v1/turn")
        val conn = url.openConnection() as HttpURLConnection
        try {
            conn.requestMethod = "POST"
            conn.connectTimeout = 15_000
            conn.readTimeout = 60_000
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            if (token.isNotEmpty()) {
                conn.setRequestProperty("Authorization", "Bearer $token")
            }
            conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            val code = conn.responseCode
            val text = (if (code in 200..299) conn.inputStream else conn.errorStream)
                ?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            check(code in 200..299) { "bridge HTTP $code: ${text.take(200)}" }
            val json = JSONObject(text)
            return MuseBridge.Reply(
                transcript = json.optString("transcript").ifEmpty { null },
                answer = json.optString("answer")
                    .ifEmpty { "جوابی از سرور نیومد." },
            )
        } finally {
            conn.disconnect()
        }
    }
}
