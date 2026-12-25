package ir.m4tinbeigi.musecompanion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.ServiceInfo
import android.os.Binder
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import androidx.core.app.NotificationCompat
import org.json.JSONArray
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger

/**
 * Foreground service owning the BLE link + wire protocol engine.
 * Phone side of channel/phone_stub.py, over real BLE GATT:
 * HELLO handshake, 5 s PING keepalive (watch marks link down after
 * 15 s silence), reliable CAPTION bitmap push (window 8, ACK bitmap,
 * retransmit on NAK/timeout), reliable STATE, ADPCM voice turn
 * (uplink collect -> MuseBridge -> caption + TTS AUDIO_DOWN),
 * approval/history/notes, offline-queue ACK + dedup, PHONE_REQ
 * camera/GPS. Reconnect with backoff to the saved watch address.
 *
 * Nothing here is proven on hardware yet (COMPANION.md): the frames
 * are the emulator-proven ones, the BLE transport is new.
 */
class CompanionService : Service(), BleClient.Listener {

    inner class LocalBinder : Binder() {
        fun service(): CompanionService = this@CompanionService
    }

    private val binder = LocalBinder()
    private val handler = Handler(Looper.getMainLooper())
    private val senderExec = Executors.newSingleThreadExecutor()
    private val ioExec = Executors.newCachedThreadPool()

    private lateinit var prefs: SharedPreferences
    private lateinit var ble: BleClient
    private lateinit var renderer: CaptionRenderer
    private lateinit var tts: TtsEngine
    private lateinit var stt: PhoneStt

    @Volatile var candidateListener: ((BleClient.Candidate) -> Unit)? = null
    @Volatile private var wantConnected = false
    @Volatile private var linkUp = false
    @Volatile private var reconnectDelayMs = 2_000L
    @Volatile private var currentTurn = 0

    private val pingSeq = AtomicInteger(0)
    private val stateSeq = AtomicInteger(100)
    private val approvalIds = AtomicInteger(1)

    // caption stream in flight (one at a time, senderExec serializes)
    private class CaptionJob(val frames: List<ByteArray>) {
        val acked = BooleanArray(frames.size)
        var naks = 0
    }
    @Volatile private var captionJob: CaptionJob? = null
    private val stateAckLock = Object()
    private val stateAcked = HashSet<Int>()

    private class Uplink(val turn: Int) {
        val adpcm = ByteArrayOutputStream()
        var expectedSeq = 0
        var gaps = 0
        var frames = 0
    }
    @Volatile private var uplink: Uplink? = null
    @Volatile private var noteActive = false

    override fun onBind(intent: Intent?): IBinder = binder

    override fun onCreate() {
        super.onCreate()
        prefs = getSharedPreferences("companion", Context.MODE_PRIVATE)
        ble = BleClient(this, this)
        renderer = CaptionRenderer(this)
        tts = TtsEngine(this).apply { init() }
        stt = PhoneStt(this)
        startForegroundWithNotification()
        LogBus.setStatus("سرویس آماده، قطع")
        val saved = prefs.getString(KEY_ADDRESS, null)
        if (saved != null) {
            wantConnected = true
            LogBus.log("service: reconnecting to saved watch $saved")
            ble.connect(saved)
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int =
        START_STICKY

    override fun onDestroy() {
        wantConnected = false
        handler.removeCallbacksAndMessages(null)
        ble.disconnect()
        tts.shutdown()
        senderExec.shutdownNow()
        ioExec.shutdownNow()
        super.onDestroy()
    }

    private fun startForegroundWithNotification() {
        val channelId = "muse-companion"
        if (Build.VERSION.SDK_INT >= 26) {
            val nm = getSystemService(NotificationManager::class.java)
            nm?.createNotificationChannel(
                NotificationChannel(channelId, "Muse Companion",
                    NotificationManager.IMPORTANCE_LOW))
        }
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE)
        val notif: Notification = NotificationCompat.Builder(this, channelId)
            .setContentTitle("Muse روی ساعت")
            .setContentText("پل ارتباطی ساعت و گوشی فعاله")
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setContentIntent(open)
            .setOngoing(true)
            .build()
        if (Build.VERSION.SDK_INT >= 30) {
            startForeground(1, notif,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        } else {
            startForeground(1, notif)
        }
    }

    // -- public API for MainActivity ------------------------------------
    fun scan() = ble.startScan()
    fun stopScan() = ble.stopScan()

    fun connect(address: String) {
        wantConnected = true
        reconnectDelayMs = 2_000
        prefs.edit().putString(KEY_ADDRESS, address).apply()
        ble.connect(address)
    }

    fun disconnectUser() {
        wantConnected = false
        linkUp = false
        handler.removeCallbacks(reconnectRunnable)
        ble.disconnect()
        LogBus.setStatus("قطع (دستی)")
    }

    fun isReady(): Boolean = ble.ready && linkUp

    fun saveBridgeSettings(endpoint: String, token: String) {
        prefs.edit()
            .putString(KEY_ENDPOINT, endpoint.trim())
            .putString(KEY_TOKEN, token.trim())
            .apply()
        LogBus.log("bridge: settings saved (endpoint=" +
            (if (endpoint.isBlank()) "stub" else endpoint.trim()) + ")")
    }

    fun bridgeSettings(): Pair<String, String> =
        (prefs.getString(KEY_ENDPOINT, "") ?: "") to
            (prefs.getString(KEY_TOKEN, "") ?: "")

    private fun bridge(): MuseBridge {
        val (endpoint, token) = bridgeSettings()
        return if (endpoint.isBlank()) StubMuseBridge()
               else HttpMuseBridge(endpoint, token)
    }

    private fun bridgeContext(): MuseBridge.Context {
        val fix = PhoneActions.lastFix
        return MuseBridge.Context(
            latitude = fix?.lat, longitude = fix?.lon,
            accuracyM = fix?.accuracyM,
            photoPath = PhoneActions.lastPhoto?.path,
        )
    }

    fun sendTestCaption() {
        val record = renderer.render("سلام! این کپشن زنده از گوشی اومده، ساعت ۲۱:۰۰")
        enqueueCaption(record, Wire.PURPOSE_CAPTION)
    }

    fun sendTestApproval() {
        val id = approvalIds.getAndIncrement()
        val record = renderer.render(
            "پست کانال رو ساعت ۲۱ منتشر کنم؟", sizePx = 20f,
            fg = CaptionRenderer.FG_WHITE)
        senderExec.execute {
            sendFrame(Wire.APPROVAL_REQ, id,
                Wire.payload(id, 1.toByte()))
            LogBus.log("approval: APPROVAL_REQ id=$id, sending card")
            sendCaptionBlocking(record, Wire.PURPOSE_APPROVAL)
        }
    }

    fun syncHistory() {
        val entries = historyEntries().take(3)
        if (entries.isEmpty()) {
            LogBus.log("history: nothing to sync yet")
            return
        }
        val record = renderer.render(
            entries.joinToString("\n"), maxW = 340, sizePx = 16f,
            boldText = false, fg = CaptionRenderer.FG_WHITE)
        senderExec.execute {
            sendFrame(Wire.HISTORY_META, 0, byteArrayOf(entries.size.toByte()))
            LogBus.log("history: HISTORY_META count=${entries.size}")
            sendCaptionBlocking(record, Wire.PURPOSE_HISTORY)
        }
    }

    fun phoneSttTest() {
        stt.start(
            onResult = { text ->
                ioExec.execute {
                    val reply = bridge().textTurn(text, bridgeContext())
                    addHistory(text)
                    addHistory(reply.answer)
                    answerToWatch(reply.answer)
                }
            },
            onError = { err -> LogBus.log("stt test: $err") },
        )
    }

    // -- BleClient.Listener ----------------------------------------------
    override fun onCandidate(c: BleClient.Candidate) {
        LogBus.log("ble candidate: ${c.address} name=${c.name} rssi=${c.rssi}" +
            (if (c.advertisesService) " [Muse service]" else "") +
            (if (c.looksLikeWatch) " [watch?]" else ""))
        candidateListener?.invoke(c)
    }

    override fun onConnected(address: String, mtu: Int) {
        reconnectDelayMs = 2_000
        prefs.edit().putString(KEY_ADDRESS, address).apply()
        LogBus.setStatus("متصل به $address (MTU $mtu)، در حال دست‌دادن…")
        sendFrame(Wire.HELLO, 0, byteArrayOf(1, 128, 0, 0b110, 0b011), turn = 0)
        handler.removeCallbacks(pingRunnable)
        handler.postDelayed(pingRunnable, 5_000)
    }

    override fun onDisconnected(address: String?, status: Int) {
        linkUp = false
        handler.removeCallbacks(pingRunnable)
        LogBus.setStatus("قطع شد (status=$status)")
        val saved = prefs.getString(KEY_ADDRESS, null)
        if (wantConnected && saved != null) {
            LogBus.log("ble: reconnect in ${reconnectDelayMs}ms to $saved " +
                "(Nothing X must not hold the single central slot)")
            handler.postDelayed(reconnectRunnable, reconnectDelayMs)
            reconnectDelayMs = minOf(reconnectDelayMs * 2, 60_000)
        }
    }

    private val reconnectRunnable = Runnable {
        val saved = prefs.getString(KEY_ADDRESS, null)
        if (wantConnected && saved != null && !ble.ready) ble.connect(saved)
    }

    private val pingRunnable = object : Runnable {
        override fun run() {
            if (ble.ready) {
                sendFrame(Wire.PING, pingSeq.incrementAndGet() and 0xFFFF,
                    ByteArray(0), turn = 0)
                handler.postDelayed(this, 5_000)
            }
        }
    }

    override fun onFrame(raw: ByteArray) {
        val frame = try {
            Wire.decode(raw)
        } catch (e: IllegalArgumentException) {
            LogBus.log("wire: bad frame len=${raw.size} (${e.message})")
            return
        }
        when (frame.type) {
            Wire.HELLO -> {
                sendFrame(Wire.HELLO_ACK, 0,
                    byteArrayOf(1, 128, 0, 1, 1), turn = 0)
                linkUp = true
                LogBus.setStatus("متصل و هم‌گام با ساعت ✅")
            }
            Wire.HELLO_ACK -> {
                linkUp = true
                LogBus.setStatus("متصل و هم‌گام با ساعت ✅")
            }
            Wire.PING -> sendFrame(Wire.PONG, frame.seq, ByteArray(0), turn = 0)
            Wire.PONG -> LogBus.log("wire: PONG seq=${frame.seq}")
            Wire.ACK -> onAck(frame)
            Wire.PTT_START -> {
                currentTurn = frame.turn
                uplink = Uplink(frame.turn)
                LogBus.log("voice: PTT_START turn=${frame.turn}")
            }
            Wire.AUDIO_UP -> uplink?.let { up ->
                if (frame.seq != up.expectedSeq) {
                    up.gaps++
                    LogBus.log("voice: AUDIO_UP seq gap " +
                        "expected=${up.expectedSeq} got=${frame.seq}")
                    up.expectedSeq = frame.seq
                }
                up.expectedSeq++
                up.frames++
                up.adpcm.write(frame.payload)
            }
            Wire.PTT_STOP -> onPttStop(frame)
            Wire.PTT_CANCEL -> {
                LogBus.log("voice: PTT_CANCEL turn=${frame.turn}")
                uplink = null
            }
            Wire.PLAY_DONE -> {
                if (frame.payload.size >= 12) {
                    val frames = Wire.getU16(frame.payload, 0)
                    val samples = Wire.getU32(frame.payload, 2)
                    val crc = Wire.getU32(frame.payload, 8)
                    LogBus.log("voice: PLAY_DONE frames=$frames " +
                        "samples=$samples pcm_crc32=0x${crc.toString(16)}")
                }
                senderExec.execute { sendStateBlocking(Wire.STATE_IDLE) }
            }
            Wire.APPROVAL_DECISION -> {
                if (frame.payload.size >= 3) {
                    val id = Wire.getU16(frame.payload, 0)
                    val approved = frame.payload[2].toInt() != 0
                    LogBus.log("approval: DECISION id=$id " +
                        if (approved) "APPROVE" else "DENY")
                    ioExec.execute {
                        bridge().onApprovalDecision(id, approved)
                    }
                    addHistory("تأیید #$id: ${if (approved) "بله" else "نه"}")
                    senderExec.execute { sendStateBlocking(Wire.STATE_IDLE) }
                }
            }
            Wire.NOTE_START -> startNote()
            Wire.NOTE_STOP -> {
                LogBus.log("notes: NOTE_STOP (waiting for transcript)")
                stt.stop()
            }
            Wire.PHONE_REQ -> {
                if (frame.payload.size >= 3) {
                    val kind = frame.payload[0].toInt() and 0xFF
                    val reqId = Wire.getU16(frame.payload, 1)
                    actPhone(kind, reqId)
                }
            }
            Wire.QUEUE_ITEM -> onQueueItem(frame)
            Wire.ERROR -> LogBus.log("wire: ERROR from watch " +
                frame.payload.joinToString(",") { (it.toInt() and 0xFF).toString() })
            else -> LogBus.log("wire: unhandled $frame")
        }
    }

    private fun onAck(frame: Wire.Frame) {
        val ack = Wire.parseAck(frame.payload) ?: return
        when (ack.ackedType) {
            Wire.CAPTION -> captionJob?.let { job ->
                synchronized(job) {
                    if (ack.status != 0) job.naks++
                    for (seq in 0 until minOf(ack.base, job.frames.size)) {
                        job.acked[seq] = true
                    }
                    for (i in 0 until 32) {
                        val seq = ack.base + i
                        if (seq < job.frames.size &&
                            (ack.bitmap shr i) and 1L == 1L) {
                            job.acked[seq] = true
                        }
                    }
                    (job as java.lang.Object).notifyAll()
                }
            }
            Wire.STATE -> synchronized(stateAckLock) {
                stateAcked.add(ack.base)
                stateAckLock.notifyAll()
            }
            else -> LogBus.log("wire: ACK for ${Wire.NAMES[ack.ackedType]} " +
                "base=${ack.base} status=${ack.status}")
        }
    }

    // -- voice turn -------------------------------------------------------
    private fun onPttStop(frame: Wire.Frame) {
        val up = uplink
        uplink = null
        if (up == null) {
            LogBus.log("voice: PTT_STOP without uplink")
            return
        }
        var totalFrames = -1
        var totalSamples = -1L
        if (frame.payload.size >= 8) {
            totalFrames = Wire.getU16(frame.payload, 0)
            totalSamples = Wire.getU32(frame.payload, 2)
        }
        val adpcm = up.adpcm.toByteArray()
        val pcm = Adpcm.Decoder().decode(adpcm)
        LogBus.log("voice: uplink ${up.frames} frames ${adpcm.size}B ADPCM, " +
            "${pcm.size} samples @8kHz, gaps=${up.gaps}, " +
            "watch totals frames=$totalFrames samples=$totalSamples")
        senderExec.execute { sendStateBlocking(Wire.STATE_THINKING) }
        ioExec.execute {
            val reply = try {
                bridge().voiceTurn(pcm, 8000, bridgeContext())
            } catch (e: Exception) {
                LogBus.log("bridge: voiceTurn failed: ${e.message}")
                MuseBridge.Reply(null, "ارتباط با سرور قطع شد، دوباره تلاش کن.")
            }
            reply.transcript?.let { addHistory(it) }
            addHistory(reply.answer)
            answerToWatch(reply.answer)
        }
    }

    /** Caption first (watch enters speaking), then TTS ADPCM downlink. */
    private fun answerToWatch(answer: String) {
        val record = renderer.render(answer)
        tts.synth16k(answer) { pcm16k ->
            senderExec.execute {
                sendCaptionBlocking(record, Wire.PURPOSE_CAPTION)
                if (pcm16k != null && pcm16k.isNotEmpty()) {
                    streamTts(pcm16k)
                } else {
                    LogBus.log("voice: no TTS audio; caption only")
                    sendStateBlocking(Wire.STATE_IDLE)
                }
            }
        }
    }

    private fun streamTts(pcm16k: ShortArray) {
        val adpcm = Adpcm.Encoder().encode(pcm16k)
        val chunks = ArrayList<ByteArray>()
        var off = 0
        while (off < adpcm.size) {
            val n = minOf(Wire.PAYLOAD_MAX, adpcm.size - off)
            chunks.add(adpcm.copyOfRange(off, off + n))
            off += n
        }
        // TTS_START: codec=1 ADPCM, rate_code=1 (16k), ch=1, frame_ms=15,
        // total_samples u32 -- same layout as phone_stub.stream_tts().
        sendFrame(Wire.TTS_START, 0,
            Wire.payload(1.toByte(), 1.toByte(), 1.toByte(), 15.toByte(),
                pcm16k.size.toLong()))
        chunks.forEachIndexed { seq, chunk ->
            val flags = if (seq == chunks.size - 1) Wire.FLAG_LAST else 0
            ble.send(Wire.encode(Wire.AUDIO_DOWN, currentTurn, seq, chunk, flags))
            // Pace near real time (118 B ADPCM = 236 samples = 14.75 ms
            // @16kHz); BLE write queue absorbs jitter, watch has no
            // retransmit for audio so don't flood its RX ring.
            try { Thread.sleep(12) } catch (_: InterruptedException) {}
        }
        sendFrame(Wire.TTS_END, 0,
            Wire.payload(chunks.size, pcm16k.size.toLong(),
                pcm16k.size / 16))
        LogBus.log("voice: downlink ${chunks.size} frames ${adpcm.size}B " +
            "ADPCM, ${pcm16k.size} samples @16kHz")
    }

    // -- notes -------------------------------------------------------------
    private fun startNote() {
        if (noteActive) return
        noteActive = true
        LogBus.log("notes: NOTE_START, phone-mic STT fa-IR")
        stt.start(
            onResult = { text ->
                noteActive = false
                addHistory("یادداشت: $text")
                val record = renderer.render(
                    "یادداشت: $text", maxW = 340, sizePx = 18f,
                    boldText = false, fg = CaptionRenderer.FG_WHITE)
                enqueueCaption(record, Wire.PURPOSE_TRANSCRIPT)
            },
            onError = { err ->
                noteActive = false
                LogBus.log("notes: STT failed: $err")
                val record = renderer.render(
                    "رونویسی یادداشت نشد", maxW = 340, sizePx = 18f,
                    boldText = false, fg = CaptionRenderer.FG_WHITE)
                enqueueCaption(record, Wire.PURPOSE_TRANSCRIPT)
            },
        )
    }

    // -- phone camera / GPS --------------------------------------------------
    private fun onQueueItem(frame: Wire.Frame) {
        if (frame.payload.size < 5) return
        val qseq = Wire.getU16(frame.payload, 0)
        val kind = frame.payload[2].toInt() and 0xFF
        val arg = Wire.getU16(frame.payload, 3)
        // ACK every transmission; act only on first sight of a qseq.
        sendFrame(Wire.QUEUE_ACK, qseq, Wire.payload(qseq), turn = 0)
        val seen = queueSeen()
        if (qseq in seen) {
            LogBus.log("queue: QUEUE_ITEM qseq=$qseq duplicate, re-ACKed")
            return
        }
        seen.add(qseq)
        saveQueueSeen(seen)
        LogBus.log("queue: QUEUE_ITEM qseq=$qseq kind=$kind arg=$arg -> ACK")
        when (kind) {
            1, 2 -> actPhone(kind, arg)
            3 -> LogBus.log("queue: offline note marker (transcript " +
                "already handled via NOTE_START when online)")
            else -> LogBus.log("queue: unknown kind $kind")
        }
    }

    private fun queueSeen(): MutableSet<Int> =
        (prefs.getString(KEY_QUEUE_SEEN, "") ?: "")
            .split(",").mapNotNull { it.toIntOrNull() }.toMutableSet()

    private fun saveQueueSeen(seen: Set<Int>) {
        prefs.edit().putString(KEY_QUEUE_SEEN,
            seen.toList().takeLast(64).joinToString(",")).apply()
    }

    private fun actPhone(kind: Int, reqId: Int) {
        when (kind) {
            1 -> PhoneActions.capture(this) { photo ->
                val payload = if (photo != null) {
                    Wire.payload(1.toByte(), reqId, 0.toByte(),
                        photo.width, photo.height,
                        photo.bytes.coerceAtMost(0xFFFFFFFFL), 0.toByte())
                } else {
                    Wire.payload(1.toByte(), reqId, 1.toByte(),
                        0, 0, 0L, 0.toByte())
                }
                sendFrame(Wire.PHONE_RESP, reqId, payload, turn = 0)
                LogBus.log("phone: PHONE_RESP camera req=$reqId " +
                    if (photo != null) "${photo.width}x${photo.height} ${photo.bytes}B"
                    else "failed")
            }
            2 -> PhoneActions.locate(this) { fix ->
                val payload = if (fix != null) {
                    Wire.payload(2.toByte(), reqId, 0.toByte(),
                        fix.accuracyM.toInt().coerceIn(0, 0xFFFF), 0.toByte())
                } else {
                    Wire.payload(2.toByte(), reqId, 1.toByte(), 0, 0.toByte())
                }
                sendFrame(Wire.PHONE_RESP, reqId, payload, turn = 0)
                LogBus.log("phone: PHONE_RESP location req=$reqId " +
                    if (fix != null) "accuracy=${fix.accuracyM}m (coords on phone)"
                    else "no fix")
            }
            else -> LogBus.log("phone: PHONE_REQ unknown kind=$kind")
        }
    }

    // -- reliable senders (senderExec thread) --------------------------------
    private fun enqueueCaption(record: ByteArray, purpose: Int) {
        senderExec.execute { sendCaptionBlocking(record, purpose) }
    }

    /**
     * Window-8 reliable stream, same algorithm as
     * phone_stub.send_caption(): retransmit missing chunks on NAK
     * bitmap progress or 1.5 s ACK silence, 60 s overall timeout.
     */
    private fun sendCaptionBlocking(record: ByteArray, purpose: Int): Boolean {
        if (!ble.ready) {
            LogBus.log("caption: BLE not ready, dropped purpose=$purpose")
            return false
        }
        val frames = Wire.captionFrames(record, currentTurn, purpose)
        val job = CaptionJob(frames)
        captionJob = job
        val sentOnce = BooleanArray(frames.size)
        var transmissions = 0
        var retransmissions = 0
        val deadline = System.currentTimeMillis() + 60_000
        var resendDue = true
        try {
            while (!job.acked.all { it }) {
                if (System.currentTimeMillis() > deadline) {
                    LogBus.log("caption: TIMEOUT acked=" +
                        "${job.acked.count { it }}/${frames.size}")
                    return false
                }
                var sent = 0
                for (seq in frames.indices) {
                    if (sent >= 8) break
                    if (job.acked[seq]) continue
                    if (sentOnce[seq] && !resendDue) continue
                    ble.send(frames[seq])
                    if (sentOnce[seq]) retransmissions++
                    sentOnce[seq] = true
                    transmissions++
                    sent++
                }
                resendDue = false
                val before = job.acked.count { it }
                synchronized(job) {
                    (job as java.lang.Object).wait(1_500)
                }
                // Progress (incl. NAK bitmap) or silence both make the
                // still-missing chunks due again, like the stub.
                resendDue = true
                if (job.acked.count { it } == before && !ble.ready) {
                    LogBus.log("caption: link lost mid-stream")
                    return false
                }
            }
            LogBus.log("caption: purpose=$purpose delivered ${record.size}B " +
                "in ${frames.size} chunks, $transmissions transmissions " +
                "($retransmissions retrans, ${job.naks} NAKs)")
            return true
        } finally {
            if (captionJob === job) captionJob = null
        }
    }

    /** STATE is reliable control: retransmit until ACK (15 s). */
    private fun sendStateBlocking(state: Int): Boolean {
        if (!ble.ready) return false
        val seq = stateSeq.incrementAndGet() and 0xFFFF
        val deadline = System.currentTimeMillis() + 15_000
        var attempts = 0
        while (System.currentTimeMillis() < deadline) {
            sendFrame(Wire.STATE, seq, byteArrayOf(state.toByte()))
            attempts++
            synchronized(stateAckLock) {
                val waitUntil = System.currentTimeMillis() + 1_500
                while (seq !in stateAcked &&
                    System.currentTimeMillis() < waitUntil) {
                    stateAckLock.wait(
                        maxOf(1, waitUntil - System.currentTimeMillis()))
                }
                if (seq in stateAcked) {
                    stateAcked.remove(seq)
                    LogBus.log("state: $state acked (attempt $attempts)")
                    return true
                }
            }
        }
        LogBus.log("state: $state never acked")
        return false
    }

    private fun sendFrame(type: Int, seq: Int, payload: ByteArray,
                          turn: Int = currentTurn, flags: Int = 0): Boolean =
        ble.send(Wire.encode(type, turn, seq, payload, flags))

    // -- history persistence --------------------------------------------------
    private fun historyEntries(): List<String> {
        val raw = prefs.getString(KEY_HISTORY, "[]") ?: "[]"
        return try {
            val arr = JSONArray(raw)
            List(arr.length()) { arr.optString(it) }.filter { it.isNotEmpty() }
        } catch (_: Exception) {
            emptyList()
        }
    }

    private fun addHistory(text: String) {
        val entries = (listOf(text.trim()) + historyEntries())
            .filter { it.isNotEmpty() }.take(20)
        prefs.edit().putString(KEY_HISTORY, JSONArray(entries).toString()).apply()
    }

    companion object {
        private const val KEY_ADDRESS = "watch_address"
        private const val KEY_ENDPOINT = "bridge_endpoint"
        private const val KEY_TOKEN = "bridge_token"
        private const val KEY_HISTORY = "history"
        private const val KEY_QUEUE_SEEN = "queue_seen"
    }
}
