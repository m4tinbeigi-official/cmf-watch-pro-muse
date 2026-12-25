package ir.m4tinbeigi.musecompanion

import android.Manifest
import android.app.Activity
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.text.InputType
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat

/**
 * Minimal companion UI (no Compose): connection state, scan
 * candidates, test caption/approval/history buttons, phone-STT test,
 * bridge endpoint/token settings, live log. The real interface is
 * the watch; this screen exists for setup and debugging.
 */
class MainActivity : Activity() {

    private var service: CompanionService? = null
    private lateinit var statusView: TextView
    private lateinit var logView: TextView
    private lateinit var candidatesBox: LinearLayout
    private lateinit var endpointInput: EditText
    private lateinit var tokenInput: EditText
    private val candidateButtons = HashMap<String, Button>()

    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, binder: IBinder?) {
            val svc = (binder as CompanionService.LocalBinder).service()
            service = svc
            svc.candidateListener = { c -> runOnUiThread { addCandidate(c) } }
            val (endpoint, token) = svc.bridgeSettings()
            endpointInput.setText(endpoint)
            tokenInput.setText(token)
            statusView.text = LogBus.status
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            service = null
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        buildUi()
        requestPermissions()
        val intent = Intent(this, CompanionService::class.java)
        ContextCompat.startForegroundService(this, intent)
        bindService(intent, connection, Context.BIND_AUTO_CREATE)
        LogBus.listener = { line ->
            runOnUiThread {
                logView.append(line + "\n")
                (logView.parent as? ScrollView)?.post {
                    (logView.parent as ScrollView).fullScroll(ScrollView.FOCUS_DOWN)
                }
            }
        }
        LogBus.statusListener = { s -> runOnUiThread { statusView.text = s } }
        logView.text = LogBus.snapshot().joinToString("\n") + "\n"
        if (!CaptionRenderer.fontBundled(this)) {
            LogBus.log("ui: Vazirmatn asset not bundled; captions use " +
                "system font. Run companion/tools/fetch-vazirmatn.sh " +
                "and rebuild for exact glyphs.")
        }
    }

    override fun onDestroy() {
        LogBus.listener = null
        LogBus.statusListener = null
        service?.candidateListener = null
        try { unbindService(connection) } catch (_: Exception) {}
        super.onDestroy()
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 32, 32, 32)
        }
        fun label(text: String, size: Float = 16f) = TextView(this).apply {
            this.text = text
            textSize = size
        }
        fun button(text: String, onClick: () -> Unit) = Button(this).apply {
            this.text = text
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT)
            setOnClickListener { onClick() }
        }

        root.addView(label("Muse روی CMF Watch Pro", 22f))
        root.addView(label(
            "قبل از اتصال، ساعت رو توی Nothing X قطع کن؛ ساعت فقط " +
                "یه گوشی رو هم‌زمان قبول می‌کنه.", 13f))
        statusView = label("وضعیت: …", 16f)
        root.addView(statusView)

        root.addView(button("اسکن بلوتوث") {
            candidateButtons.clear()
            candidatesBox.removeAllViews()
            service?.scan()
        })
        candidatesBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        root.addView(candidatesBox)
        root.addView(button("قطع اتصال") { service?.disconnectUser() })

        root.addView(label("تست روی ساعت", 18f))
        root.addView(button("کپشن فارسی تست") { service?.sendTestCaption() })
        root.addView(button("کارت تأیید تست") { service?.sendTestApproval() })
        root.addView(button("سینک هیستوری") { service?.syncHistory() })
        root.addView(button("صحبت با میکروفون گوشی (STT فارسی)") {
            service?.phoneSttTest()
        })

        root.addView(label("سرور Muse (خالی = حالت آزمایشی آفلاین)", 18f))
        endpointInput = EditText(this).apply {
            hint = "https://your-server.example (بدون /v1/turn)"
            inputType = InputType.TYPE_TEXT_VARIATION_URI
        }
        tokenInput = EditText(this).apply {
            hint = "توکن سرور خودت (اختیاری)"
            inputType = InputType.TYPE_CLASS_TEXT or
                InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        root.addView(endpointInput)
        root.addView(tokenInput)
        root.addView(button("ذخیره تنظیمات سرور") {
            service?.saveBridgeSettings(
                endpointInput.text.toString(), tokenInput.text.toString())
        })

        root.addView(label("لاگ", 18f))
        logView = TextView(this).apply {
            textSize = 11f
            typeface = android.graphics.Typeface.MONOSPACE
        }
        val logScroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 900)
            addView(logView)
        }
        root.addView(logScroll)

        setContentView(ScrollView(this).apply { addView(root) })
    }

    private fun addCandidate(c: BleClient.Candidate) {
        val label = "${c.name ?: "(بدون نام)"}  ${c.address}  ${c.rssi}dBm" +
            (if (c.advertisesService) "  ★Muse" else "") +
            (if (c.looksLikeWatch) "  ⌚" else "")
        val existing = candidateButtons[c.address]
        if (existing != null) {
            existing.text = label
            return
        }
        val btn = Button(this).apply {
            text = label
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT)
            setOnClickListener { service?.connect(c.address) }
        }
        candidateButtons[c.address] = btn
        // Watch-like / Muse-service candidates float to the top.
        if (c.advertisesService || c.looksLikeWatch) {
            candidatesBox.addView(btn, 0)
        } else {
            candidatesBox.addView(btn)
        }
    }

    private fun requestPermissions() {
        val wanted = ArrayList<String>()
        if (Build.VERSION.SDK_INT >= 31) {
            wanted += Manifest.permission.BLUETOOTH_SCAN
            wanted += Manifest.permission.BLUETOOTH_CONNECT
        } else {
            wanted += Manifest.permission.ACCESS_FINE_LOCATION
        }
        if (Build.VERSION.SDK_INT >= 33) {
            wanted += Manifest.permission.POST_NOTIFICATIONS
        }
        wanted += Manifest.permission.RECORD_AUDIO
        wanted += Manifest.permission.CAMERA
        wanted += Manifest.permission.ACCESS_FINE_LOCATION
        val missing = wanted.distinct().filter {
            ContextCompat.checkSelfPermission(this, it) !=
                PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            ActivityCompat.requestPermissions(
                this, missing.toTypedArray(), REQ_PERMISSIONS)
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_PERMISSIONS) {
            permissions.forEachIndexed { i, perm ->
                LogBus.log("permission $perm = " +
                    if (grantResults.getOrNull(i) ==
                        PackageManager.PERMISSION_GRANTED) "granted" else "DENIED")
            }
        }
    }

    companion object {
        private const val REQ_PERMISSIONS = 7
    }
}
