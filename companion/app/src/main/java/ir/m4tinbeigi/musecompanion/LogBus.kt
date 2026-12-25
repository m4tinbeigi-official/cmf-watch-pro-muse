package ir.m4tinbeigi.musecompanion

import android.os.Handler
import android.os.Looper
import android.util.Log
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Tiny in-process log: logcat + ring buffer + UI listener (main thread). */
object LogBus {
    private const val MAX = 300
    private val lines = ArrayDeque<String>()
    private val main = Handler(Looper.getMainLooper())
    @Volatile var listener: ((String) -> Unit)? = null
    @Volatile var statusListener: ((String) -> Unit)? = null
    @Volatile var status: String = "قطع"
        private set

    fun log(msg: String) {
        val ts = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
        val line = "[$ts] $msg"
        Log.i("MuseCompanion", msg)
        synchronized(lines) {
            lines.addLast(line)
            while (lines.size > MAX) lines.removeFirst()
        }
        main.post { listener?.invoke(line) }
    }

    fun setStatus(s: String) {
        status = s
        log("status: $s")
        main.post { statusListener?.invoke(s) }
    }

    fun snapshot(): List<String> = synchronized(lines) { lines.toList() }
}
