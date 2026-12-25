package ir.m4tinbeigi.musecompanion

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import java.util.UUID
import java.util.concurrent.ConcurrentLinkedQueue

/**
 * BLE GATT central for the WP1 Muse service.
 *
 * UUIDs are the project-allocated values already in
 * channel/ble/ble_shim.c (canonical form):
 *   service 6d757365-0001-4000-8000-000000000001
 *   write   6d757365-0002-4000-8000-000000000001 (phone->watch,
 *           write + write-without-response)
 *   notify  6d757365-0003-4000-8000-000000000001 (watch->phone)
 * One wire frame (<=128 B) per write/notification; MTU 247 requested
 * (stock stack cap proven in BLE.md; watch also initiates exchange).
 *
 * Scanning is UNFILTERED on purpose: stock advertising carries flags
 * + an incomplete 16-bit UUID list + manufacturer data, not our
 * 128-bit service UUID (BLE.md), so a service-UUID scan filter would
 * find nothing. Candidates are ranked (advertises our UUID, then
 * name looks like CMF/Watch) and the user picks one, unless a saved
 * address reconnects directly.
 *
 * Single-central constraint (BLE.md): the watch ignores a second
 * central ("Already connected"). This companion must REPLACE
 * Nothing X as the one connected central -- disconnect/forget the
 * watch in Nothing X first, or the connection will silently fail.
 *
 * Permissions (BLUETOOTH_SCAN/CONNECT on Android 12+) are requested
 * by MainActivity; this class assumes they are granted and logs
 * SecurityExceptions instead of crashing.
 */
@SuppressLint("MissingPermission")
class BleClient(
    private val context: Context,
    private val listener: Listener,
) {
    interface Listener {
        fun onCandidate(c: Candidate)
        fun onConnected(address: String, mtu: Int)
        fun onDisconnected(address: String?, status: Int)
        fun onFrame(frame: ByteArray)
    }

    data class Candidate(
        val address: String,
        val name: String?,
        val rssi: Int,
        val advertisesService: Boolean,
    ) {
        val looksLikeWatch: Boolean
            get() = name?.let {
                it.contains("CMF", true) || it.contains("Watch", true) ||
                    it.contains("Nothing", true)
            } ?: false
    }

    companion object {
        val SERVICE_UUID: UUID = UUID.fromString("6d757365-0001-4000-8000-000000000001")
        val WRITE_UUID: UUID = UUID.fromString("6d757365-0002-4000-8000-000000000001")
        val NOTIFY_UUID: UUID = UUID.fromString("6d757365-0003-4000-8000-000000000001")
        val CCC_UUID: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
        const val MTU_REQUEST = 247
    }

    private val adapter: BluetoothAdapter? =
        (context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter
    private val handler = Handler(Looper.getMainLooper())
    private val seen = HashMap<String, Candidate>()

    @Volatile private var gatt: BluetoothGatt? = null
    @Volatile private var writeChar: BluetoothGattCharacteristic? = null
    @Volatile var connectedAddress: String? = null
        private set
    @Volatile var mtu: Int = 23
        private set
    @Volatile var ready: Boolean = false
        private set

    private val writeQueue = ConcurrentLinkedQueue<ByteArray>()
    @Volatile private var writeInFlight = false

    // -- scan ---------------------------------------------------------
    private val scanCallback = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            val device = result.device ?: return
            val name = try {
                result.scanRecord?.deviceName ?: device.name
            } catch (_: SecurityException) {
                null
            }
            val hasSvc = result.scanRecord?.serviceUuids
                ?.any { it.uuid == SERVICE_UUID } ?: false
            val cand = Candidate(device.address, name, result.rssi, hasSvc)
            val prev = seen[device.address]
            if (prev == null || prev.name != cand.name ||
                prev.advertisesService != cand.advertisesService) {
                seen[device.address] = cand
                listener.onCandidate(cand)
            }
        }

        override fun onScanFailed(errorCode: Int) {
            LogBus.log("ble: scan failed error=$errorCode " +
                "(location services off? scan permission?)")
        }
    }

    fun startScan() {
        val scanner = adapter?.bluetoothLeScanner
        if (adapter == null || !adapter.isEnabled || scanner == null) {
            LogBus.log("ble: adapter unavailable/off")
            return
        }
        seen.clear()
        try {
            scanner.startScan(
                null, // unfiltered: see class doc
                ScanSettings.Builder()
                    .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
                    .build(),
                scanCallback,
            )
            LogBus.log("ble: scanning (unfiltered; pick the watch, " +
                "Nothing X must be disconnected)")
            handler.postDelayed({ stopScan() }, 30_000)
        } catch (e: SecurityException) {
            LogBus.log("ble: scan SecurityException ${e.message}")
        }
    }

    fun stopScan() {
        try {
            adapter?.bluetoothLeScanner?.stopScan(scanCallback)
        } catch (_: Exception) {
        }
    }

    // -- connect --------------------------------------------------------
    fun connect(address: String) {
        stopScan()
        val device = try {
            adapter?.getRemoteDevice(address)
        } catch (e: IllegalArgumentException) {
            LogBus.log("ble: bad address $address")
            null
        } ?: return
        disconnect()
        LogBus.log("ble: connecting to $address")
        gatt = if (Build.VERSION.SDK_INT >= 23) {
            device.connectGatt(context, false, gattCallback,
                BluetoothDevice.TRANSPORT_LE)
        } else {
            device.connectGatt(context, false, gattCallback)
        }
    }

    fun disconnect() {
        ready = false
        writeQueue.clear()
        writeInFlight = false
        try {
            gatt?.disconnect()
            gatt?.close()
        } catch (_: Exception) {
        }
        gatt = null
        writeChar = null
        connectedAddress = null
    }

    private val gattCallback = object : BluetoothGattCallback() {
        override fun onConnectionStateChange(g: BluetoothGatt, status: Int,
                                             newState: Int) {
            when (newState) {
                BluetoothProfile.STATE_CONNECTED -> {
                    connectedAddress = g.device.address
                    LogBus.log("ble: connected ${g.device.address}, " +
                        "requesting MTU $MTU_REQUEST")
                    if (!g.requestMtu(MTU_REQUEST)) {
                        LogBus.log("ble: requestMtu refused; discovering anyway")
                        g.discoverServices()
                    }
                }
                BluetoothProfile.STATE_DISCONNECTED -> {
                    val addr = connectedAddress
                    LogBus.log("ble: disconnected addr=$addr status=$status")
                    ready = false
                    writeChar = null
                    connectedAddress = null
                    writeQueue.clear()
                    writeInFlight = false
                    try { g.close() } catch (_: Exception) {}
                    if (gatt === g) gatt = null
                    listener.onDisconnected(addr, status)
                }
            }
        }

        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
            this@BleClient.mtu = mtu
            LogBus.log("ble: MTU=$mtu status=$status " +
                if (mtu >= 131) "(128B frame fits one packet)"
                else "(WARNING: frame will fragment; voice impractical)")
            g.discoverServices()
        }

        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
            val svc = g.getService(SERVICE_UUID)
            if (status != BluetoothGatt.GATT_SUCCESS || svc == null) {
                LogBus.log("ble: Muse service $SERVICE_UUID not found " +
                    "(status=$status). Wrong device, or loader BLE build " +
                    "not running on the watch.")
                listener.onDisconnected(g.device.address, status)
                disconnect()
                return
            }
            writeChar = svc.getCharacteristic(WRITE_UUID)
            val notifyChar = svc.getCharacteristic(NOTIFY_UUID)
            if (writeChar == null || notifyChar == null) {
                LogBus.log("ble: write/notify characteristic missing")
                disconnect()
                return
            }
            g.setCharacteristicNotification(notifyChar, true)
            val ccc = notifyChar.getDescriptor(CCC_UUID)
            if (ccc != null) {
                val value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                if (Build.VERSION.SDK_INT >= 33) {
                    g.writeDescriptor(ccc, value)
                } else {
                    @Suppress("DEPRECATION")
                    ccc.value = value
                    @Suppress("DEPRECATION")
                    g.writeDescriptor(ccc)
                }
            }
            ready = true
            LogBus.log("ble: service ready, notify subscribed, MTU=$mtu")
            listener.onConnected(g.device.address, mtu)
        }

        @Deprecated("deprecated in API 33")
        override fun onCharacteristicChanged(
            g: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
        ) {
            if (characteristic.uuid == NOTIFY_UUID) {
                @Suppress("DEPRECATION")
                characteristic.value?.let { listener.onFrame(it.copyOf()) }
            }
        }

        override fun onCharacteristicChanged(
            g: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
            value: ByteArray,
        ) {
            if (characteristic.uuid == NOTIFY_UUID) {
                listener.onFrame(value.copyOf())
            }
        }

        override fun onCharacteristicWrite(
            g: BluetoothGatt,
            characteristic: BluetoothGattCharacteristic,
            status: Int,
        ) {
            if (status != BluetoothGatt.GATT_SUCCESS) {
                LogBus.log("ble: write status=$status")
            }
            writeInFlight = false
            pumpWrites()
        }
    }

    // -- write queue: one frame per write-without-response --------------
    fun send(frame: ByteArray): Boolean {
        if (!ready) return false
        require(frame.size <= Wire.FRAME_MAX) { "frame ${frame.size} > 128" }
        writeQueue.add(frame)
        pumpWrites()
        return true
    }

    @Synchronized
    private fun pumpWrites() {
        if (writeInFlight) return
        val frame = writeQueue.poll() ?: return
        val g = gatt ?: return
        val ch = writeChar ?: return
        writeInFlight = true
        val ok = try {
            if (Build.VERSION.SDK_INT >= 33) {
                g.writeCharacteristic(
                    ch, frame,
                    BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE,
                ) == BluetoothGatt.GATT_SUCCESS
            } else {
                @Suppress("DEPRECATION")
                ch.value = frame
                ch.writeType =
                    BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
                @Suppress("DEPRECATION")
                g.writeCharacteristic(ch)
            }
        } catch (e: SecurityException) {
            LogBus.log("ble: write SecurityException ${e.message}")
            false
        }
        if (!ok) {
            // Stack busy: retry the SAME frame after a short delay,
            // keeping writeInFlight so FIFO order is preserved
            // (audio seq continuity depends on it).
            handler.postDelayed({
                writeInFlight = false
                writeQueue.add(frame)
                // Move it back to the head by rotating: simpler and
                // order-safe is to retry inline before newer frames.
                val rest = ArrayList<ByteArray>()
                while (true) {
                    val f = writeQueue.poll() ?: break
                    if (f !== frame) rest.add(f)
                }
                writeQueue.add(frame)
                writeQueue.addAll(rest)
                pumpWrites()
            }, 30)
            return
        }
        // Write-without-response normally still callbacks; guard
        // against a stack that doesn't, so the queue can't stall.
        handler.postDelayed({
            if (writeInFlight) {
                writeInFlight = false
                pumpWrites()
            }
        }, 120)
    }
}
