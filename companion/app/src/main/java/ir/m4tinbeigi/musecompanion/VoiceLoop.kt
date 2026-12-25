package ir.m4tinbeigi.musecompanion

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.io.File
import java.util.Locale
import java.util.concurrent.atomic.AtomicInteger

/**
 * Phone voice loop (fa-IR):
 *  - TTS: TextToSpeech.synthesizeToFile -> WAV PCM16 -> downmix ->
 *    resample to 16 kHz -> IMA-ADPCM for AUDIO_DOWN. Real synthesis
 *    on-device; quality/voice depends on the phone's TTS engine and
 *    whether a Persian voice is installed (unverified, COMPANION.md).
 *  - STT: SpeechRecognizer (fa-IR) on the PHONE mic. Android's
 *    SpeechRecognizer cannot transcribe arbitrary PCM, so watch-mic
 *    audio (AUDIO_UP ADPCM) goes to MuseBridge for transcription;
 *    phone-mic STT serves notes (NOTE_START) and manual tests.
 */
class TtsEngine(private val context: Context) {
    @Volatile private var tts: TextToSpeech? = null
    @Volatile private var ready = false
    private val counter = AtomicInteger(0)
    private val pending = HashMap<String, (ShortArray?) -> Unit>()

    fun init() {
        if (tts != null) return
        tts = TextToSpeech(context) { status ->
            if (status != TextToSpeech.SUCCESS) {
                LogBus.log("tts: init failed status=$status")
                return@TextToSpeech
            }
            val fa = Locale("fa", "IR")
            val r = tts?.setLanguage(fa) ?: TextToSpeech.LANG_NOT_SUPPORTED
            ready = r != TextToSpeech.LANG_MISSING_DATA &&
                r != TextToSpeech.LANG_NOT_SUPPORTED
            LogBus.log("tts: fa-IR language result=$r ready=$ready " +
                "(install a Persian voice in system TTS settings if not)")
            tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(id: String?) {}
                override fun onDone(id: String?) = finish(id, ok = true)
                @Deprecated("deprecated in API 21")
                override fun onError(id: String?) = finish(id, ok = false)
                override fun onError(id: String?, code: Int) = finish(id, ok = false)
            })
        }
    }

    private fun finish(id: String?, ok: Boolean) {
        val cb = synchronized(pending) { pending.remove(id) } ?: return
        if (!ok || id == null) {
            cb(null)
            return
        }
        val file = File(context.cacheDir, "tts-$id.wav")
        val pcm = try {
            AudioUtil.wavToPcm16k(file.readBytes())
        } catch (e: Exception) {
            LogBus.log("tts: wav parse failed: ${e.message}")
            null
        }
        file.delete()
        cb(pcm)
    }

    /** Synthesize [text]; callback gets PCM16 @16 kHz mono or null. */
    fun synth16k(text: String, callback: (ShortArray?) -> Unit) {
        val engine = tts
        if (engine == null || !ready) {
            LogBus.log("tts: not ready (engine=${engine != null} ready=$ready); " +
                "caption-only answer")
            callback(null)
            return
        }
        val id = "u${counter.incrementAndGet()}"
        val file = File(context.cacheDir, "tts-$id.wav")
        synchronized(pending) { pending[id] = callback }
        val r = engine.synthesizeToFile(text, null, file, id)
        if (r != TextToSpeech.SUCCESS) {
            synchronized(pending) { pending.remove(id) }
            LogBus.log("tts: synthesizeToFile returned $r")
            callback(null)
        }
    }

    fun shutdown() {
        tts?.shutdown()
        tts = null
        ready = false
    }
}

/** Phone-mic Persian STT. Must be created/used on the main thread. */
class PhoneStt(private val context: Context) {
    private var recognizer: SpeechRecognizer? = null
    private val main = Handler(Looper.getMainLooper())

    fun available(): Boolean = SpeechRecognizer.isRecognitionAvailable(context)

    fun start(onResult: (String) -> Unit, onError: (String) -> Unit) {
        main.post {
            if (!available()) {
                onError("SpeechRecognizer در دسترس نیست")
                return@post
            }
            stopLocked()
            val rec = SpeechRecognizer.createSpeechRecognizer(context)
            recognizer = rec
            rec.setRecognitionListener(object : RecognitionListener {
                override fun onResults(results: Bundle?) {
                    val list = results
                        ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val text = list?.firstOrNull().orEmpty()
                    LogBus.log("stt(phone mic): \"$text\"")
                    stopLocked()
                    if (text.isEmpty()) onError("چیزی شنیده نشد") else onResult(text)
                }
                override fun onError(error: Int) {
                    LogBus.log("stt(phone mic): error=$error")
                    stopLocked()
                    onError("خطای تشخیص صدا ($error)")
                }
                override fun onReadyForSpeech(params: Bundle?) =
                    LogBus.log("stt(phone mic): listening…")
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onPartialResults(partial: Bundle?) {}
                override fun onEvent(eventType: Int, params: Bundle?) {}
            })
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                    RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, "fa-IR")
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            }
            try {
                rec.startListening(intent)
            } catch (e: Exception) {
                onError("startListening: ${e.message}")
            }
        }
    }

    fun stop() = main.post { stopLocked() }

    private fun stopLocked() {
        try {
            recognizer?.stopListening()
            recognizer?.destroy()
        } catch (_: Exception) {
        }
        recognizer = null
    }
}

/** WAV PCM16 parsing + resampling for the TTS downlink. Pure-ish. */
object AudioUtil {
    /** RIFF/WAVE PCM16 (mono or stereo) -> mono PCM16 @16 kHz. */
    fun wavToPcm16k(wav: ByteArray): ShortArray {
        require(wav.size > 44 && wav.copyOfRange(0, 4).contentEquals("RIFF".toByteArray())) {
            "not RIFF"
        }
        var channels = 1
        var rate = 16000
        var bits = 16
        var dataOff = -1
        var dataLen = 0
        var off = 12
        while (off + 8 <= wav.size) {
            val id = String(wav, off, 4, Charsets.US_ASCII)
            val len = Wire.getU32(wav, off + 4).toInt()
            when (id) {
                "fmt " -> {
                    channels = Wire.getU16(wav, off + 10)
                    rate = Wire.getU32(wav, off + 12).toInt()
                    bits = Wire.getU16(wav, off + 22)
                }
                "data" -> {
                    dataOff = off + 8
                    dataLen = minOf(len, wav.size - dataOff)
                }
            }
            off += 8 + len + (len and 1)
        }
        require(dataOff >= 0 && bits == 16 && channels in 1..2 && rate > 0) {
            "unsupported wav ch=$channels rate=$rate bits=$bits"
        }
        val frames = dataLen / (2 * channels)
        val mono = ShortArray(frames)
        for (i in 0 until frames) {
            var sum = 0
            for (c in 0 until channels) {
                val p = dataOff + (i * channels + c) * 2
                sum += (wav[p].toInt() and 0xFF) or (wav[p + 1].toInt() shl 8)
            }
            mono[i] = (sum / channels).toShort()
        }
        return resample(mono, rate, 16000)
    }

    /** Linear resample; good enough for speech ADPCM downlink. */
    fun resample(pcm: ShortArray, fromRate: Int, toRate: Int): ShortArray {
        if (fromRate == toRate || pcm.isEmpty()) return pcm
        val outLen = (pcm.size.toLong() * toRate / fromRate).toInt()
        val out = ShortArray(outLen)
        for (i in 0 until outLen) {
            val pos = i.toDouble() * fromRate / toRate
            val j = pos.toInt().coerceAtMost(pcm.size - 1)
            val frac = pos - j
            val a = pcm[j].toDouble()
            val b = pcm[minOf(j + 1, pcm.size - 1)].toDouble()
            out[i] = (a + (b - a) * frac).toInt()
                .coerceIn(-32768, 32767).toShort()
        }
        return out
    }
}
