package ir.m4tinbeigi.musecompanion

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Bundle
import android.os.CancellationSignal
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import java.io.File

/**
 * Phone-provided capabilities the watch asks for via PHONE_REQ /
 * QUEUE_ITEM (kind 1=camera, 2=location). Results return as
 * PHONE_RESP metadata in the exact stub layout
 * (channel/phone_stub.py): camera = kind, req_id u16, status u8,
 * w u16, h u16, bytes u32, placeholder u8 (0 = real capture);
 * location = kind, req_id u16, status u8, accuracy_m u16,
 * placeholder u8. Raw GPS coordinates are NOT sent to the watch;
 * they stay on the phone as MuseBridge context.
 */
object PhoneActions {

    class Fix(val lat: Double, val lon: Double, val accuracyM: Float,
              val provider: String)

    class Photo(val path: String, val width: Int, val height: Int,
                val bytes: Long)

    @Volatile var lastFix: Fix? = null
        private set
    @Volatile var lastPhoto: Photo? = null
        private set

    fun hasPermission(context: Context, perm: String): Boolean =
        ContextCompat.checkSelfPermission(context, perm) ==
            PackageManager.PERMISSION_GRANTED

    /** One GPS/network fix, 12 s timeout, last-known fallback. */
    fun locate(context: Context, callback: (Fix?) -> Unit) {
        if (!hasPermission(context, Manifest.permission.ACCESS_FINE_LOCATION) &&
            !hasPermission(context, Manifest.permission.ACCESS_COARSE_LOCATION)) {
            LogBus.log("gps: location permission not granted")
            callback(null)
            return
        }
        val lm = context.getSystemService(Context.LOCATION_SERVICE)
            as? LocationManager ?: run { callback(null); return }
        val provider = when {
            lm.isProviderEnabled(LocationManager.GPS_PROVIDER) ->
                LocationManager.GPS_PROVIDER
            lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER) ->
                LocationManager.NETWORK_PROVIDER
            else -> null
        }
        if (provider == null) {
            LogBus.log("gps: no provider enabled")
            callback(lastKnown(lm))
            return
        }
        var done = false
        fun finish(loc: Location?) {
            if (done) return
            done = true
            val fix = loc?.let {
                Fix(it.latitude, it.longitude,
                    if (it.hasAccuracy()) it.accuracy else -1f, provider)
            } ?: lastKnown(lm)
            if (fix != null) {
                lastFix = fix
                LogBus.log("gps: fix via ${fix.provider} " +
                    "accuracy=${fix.accuracyM}m (coords kept on phone)")
            } else {
                LogBus.log("gps: no fix")
            }
            callback(fix)
        }
        try {
            if (Build.VERSION.SDK_INT >= 30) {
                val signal = CancellationSignal()
                Handler(Looper.getMainLooper()).postDelayed(
                    { signal.cancel() }, 12_000)
                lm.getCurrentLocation(provider, signal,
                    ContextCompat.getMainExecutor(context)) { finish(it) }
            } else {
                @Suppress("DEPRECATION")
                lm.requestSingleUpdate(provider, object : LocationListener {
                    override fun onLocationChanged(loc: Location) = finish(loc)
                    override fun onProviderDisabled(p: String) = finish(null)
                    override fun onProviderEnabled(p: String) {}
                    @Deprecated("deprecated in API 29")
                    override fun onStatusChanged(p: String, s: Int, e: Bundle?) {}
                }, Looper.getMainLooper())
                Handler(Looper.getMainLooper()).postDelayed(
                    { finish(null) }, 12_000)
            }
        } catch (e: SecurityException) {
            LogBus.log("gps: SecurityException ${e.message}")
            callback(null)
        }
    }

    private fun lastKnown(lm: LocationManager): Fix? {
        for (p in listOf(LocationManager.GPS_PROVIDER,
                         LocationManager.NETWORK_PROVIDER)) {
            try {
                @Suppress("MissingPermission")
                val loc = lm.getLastKnownLocation(p) ?: continue
                return Fix(loc.latitude, loc.longitude,
                    if (loc.hasAccuracy()) loc.accuracy else -1f, "$p(last)")
            } catch (_: Exception) {
            }
        }
        return null
    }

    /** Launch the system camera via CaptureActivity; metadata back. */
    fun capture(context: Context, callback: (Photo?) -> Unit) {
        if (!hasPermission(context, Manifest.permission.CAMERA)) {
            // ACTION_IMAGE_CAPTURE itself needs no CAMERA permission,
            // but we declare it for a future CameraX path; proceed
            // anyway and let the camera app handle it.
            LogBus.log("camera: CAMERA permission not granted; " +
                "using system capture intent anyway")
        }
        CaptureActivity.pending = { photo ->
            if (photo != null) {
                lastPhoto = photo
                LogBus.log("camera: captured ${photo.width}x${photo.height} " +
                    "${photo.bytes}B at ${photo.path}")
            } else {
                LogBus.log("camera: capture cancelled/failed")
            }
            callback(photo)
        }
        val intent = Intent(context, CaptureActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(intent)
    }
}

/** Transparent trampoline for MediaStore.ACTION_IMAGE_CAPTURE. */
class CaptureActivity : Activity() {
    private var outFile: File? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val dir = File(cacheDir, "photos").apply { mkdirs() }
        val file = File(dir, "watch-${System.currentTimeMillis()}.jpg")
        outFile = file
        val uri = FileProvider.getUriForFile(
            this, "$packageName.fileprovider", file)
        val intent = Intent(MediaStore.ACTION_IMAGE_CAPTURE).apply {
            putExtra(MediaStore.EXTRA_OUTPUT, uri)
            addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        }
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(intent, REQ_CAPTURE)
        } catch (e: Exception) {
            LogBus.log("camera: no capture activity: ${e.message}")
            deliver(null)
        }
    }

    @Deprecated("deprecated in API 30; kept lean, no ActivityX Result API")
    override fun onActivityResult(requestCode: Int, resultCode: Int,
                                  data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        val file = outFile
        if (requestCode != REQ_CAPTURE || resultCode != RESULT_OK ||
            file == null || !file.exists() || file.length() == 0L) {
            deliver(null)
            return
        }
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.absolutePath, opts)
        deliver(PhoneActions.Photo(
            file.absolutePath, opts.outWidth, opts.outHeight, file.length()))
    }

    private fun deliver(photo: PhoneActions.Photo?) {
        val cb = pending
        pending = null
        cb?.invoke(photo)
        finish()
    }

    companion object {
        private const val REQ_CAPTURE = 41
        @Volatile var pending: ((PhoneActions.Photo?) -> Unit)? = null
    }
}
