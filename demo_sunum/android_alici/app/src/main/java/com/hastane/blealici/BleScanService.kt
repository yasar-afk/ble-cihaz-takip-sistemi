package com.hastane.blealici

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.bluetooth.le.BluetoothLeScanner
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import androidx.core.app.NotificationCompat
import org.json.JSONArray
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

class BleScanService : Service() {

    companion object {
        const val ACTION_START = "com.hastane.blealici.START"
        const val ACTION_STOP = "com.hastane.blealici.STOP"
        const val ACTION_UPDATE_CONFIG = "com.hastane.blealici.UPDATE_CONFIG"
        const val EXTRA_URL = "server_url"
        const val EXTRA_MODE = "app_mode"
        const val EXTRA_RSSI_1M = "rssi_1m"

        private const val CHANNEL_ID = "hastane_ble_channel"
        private const val NOTIF_ID = 1001
        private const val TAG_TTL_MS = 5000L
        private const val PREFS_NAME = "hastane_ble_prefs"
        private const val LABELS_CACHE_KEY = "labels_cache_json"
    }

    private data class MutableTag(
        val mac: String,
        var name: String,
        var rawRssi: Int,
        val kalman: KalmanFilter1D,
        var kalmanRssi: Double,
        var lastSeenElapsedMs: Long,
        var isTestBeacon: Boolean
    )

    private val tagsMap = ConcurrentHashMap<String, MutableTag>()
    private val labelCache = ConcurrentHashMap<String, String>()
    private val mainHandler = Handler(Looper.getMainLooper())
    private val httpExecutor = Executors.newSingleThreadExecutor()

    private var scanner: BluetoothLeScanner? = null
    private var scanning = false
    private var currentMode = AppMode.FIXED_GATEWAY
    private var serverUrl = "http://192.168.137.1:8000"
    private var rssi1mPhone = -59.0
    private var lastLabelSyncMs = 0L
    private var lastHttpInfo = "Henüz gönderilmedi"

    private val scanCallback = object : ScanCallback() {
        @SuppressLint("MissingPermission")
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            val device = result.device ?: return
            val mac = (device.address ?: return).uppercase()
            val devName = try {
                result.scanRecord?.deviceName ?: device.name ?: ""
            } catch (_: SecurityException) {
                result.scanRecord?.deviceName ?: ""
            }

            val upper = devName.uppercase()
            val isHospitalTag = upper.contains("JDY") || upper.contains("TAG") || upper.contains("HASTANE")
            val isGatewayBeacon = upper.contains("GW-KAPI")
            val knownExisting = tagsMap.containsKey(mac)

            if (!isHospitalTag && !isGatewayBeacon && !knownExisting) return

            val rssi = result.rssi
            val nowMs = SystemClock.elapsedRealtime()
            val entry = tagsMap[mac]
            if (entry == null) {
                val kf = KalmanFilter1D()
                val smoothed = kf.update(rssi.toDouble())
                tagsMap[mac] = MutableTag(
                    mac = mac,
                    name = if (devName.isNotBlank()) devName else "JDY-23",
                    rawRssi = rssi,
                    kalman = kf,
                    kalmanRssi = smoothed,
                    lastSeenElapsedMs = nowMs,
                    isTestBeacon = isGatewayBeacon
                )
            } else {
                if (devName.isNotBlank()) entry.name = devName
                entry.rawRssi = rssi
                entry.kalmanRssi = entry.kalman.update(rssi.toDouble())
                entry.lastSeenElapsedMs = nowMs
                if (isGatewayBeacon) entry.isTestBeacon = true
            }
        }

        override fun onScanFailed(errorCode: Int) {
            updateBus("BLE tarama hatası (kod=$errorCode)")
        }
    }

    private val tickRunnable = object : Runnable {
        override fun run() {
            if (!scanning) return
            val nowMs = SystemClock.elapsedRealtime()

            // Eski etiketleri temizle (15 sn'den uzun süredir yoksa listeden düş)
            val staleKeys = tagsMap.entries
                .filter { (nowMs - it.value.lastSeenElapsedMs) > 15000L }
                .map { it.key }
            staleKeys.forEach { tagsMap.remove(it) }

            if (currentMode == AppMode.FIXED_GATEWAY) {
                postTelemetryAsync(nowMs)
                updateBus("Sabit Mod aktif — 3. köşe verisi gönderiliyor")
            } else {
                lastHttpInfo = "El Radarı (Sunucuya gönderilmiyor)"
                updateBus("El Radarı aktif — Sade mesafe taraması")
            }

            if ((nowMs - lastLabelSyncMs) >= 4500L) {
                lastLabelSyncMs = nowMs
                syncLabelsAsync()
            }

            mainHandler.postDelayed(this, 1000L)
        }
    }

    override fun onCreate() {
        super.onCreate()
        loadCachedLabels()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        intent?.getStringExtra(EXTRA_URL)?.let {
            if (it.isNotBlank()) serverUrl = it.trim().trimEnd('/')
        }
        intent?.getStringExtra(EXTRA_MODE)?.let {
            currentMode = runCatching { AppMode.valueOf(it) }.getOrDefault(AppMode.FIXED_GATEWAY)
        }
        if (intent?.hasExtra(EXTRA_RSSI_1M) == true) {
            rssi1mPhone = intent.getDoubleExtra(EXTRA_RSSI_1M, -59.0)
        }

        when (intent?.action) {
            ACTION_STOP -> {
                stopBleScan()
                stopForegroundCompat()
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_UPDATE_CONFIG -> {
                updateBus(if (scanning) "Ayar güncellendi" else "Hazır (Tarama kapalı)")
                return START_STICKY
            }
            else -> {
                startForegroundCompat()
                startBleScan()
                return START_STICKY
            }
        }
    }

    override fun onDestroy() {
        stopBleScan()
        httpExecutor.shutdownNow()
        super.onDestroy()
    }

    private fun startForegroundCompat() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val ch = NotificationChannel(
                CHANNEL_ID,
                "Hastane BLE Tarama",
                NotificationManager.IMPORTANCE_LOW
            )
            nm.createNotificationChannel(ch)
        }

        val launchIntent = Intent(this, MainActivity::class.java)
        val pending = PendingIntent.getActivity(
            this,
            0,
            launchIntent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )

        val notif: Notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("Hastane BLE Alıcı Çalışıyor")
            .setContentText("Etiket sinyalleri taranıyor")
            .setSmallIcon(R.drawable.ic_ble_badge)
            .setContentIntent(pending)
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        } else {
            startForeground(NOTIF_ID, notif)
        }
    }

    private fun stopForegroundCompat() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            stopForeground(STOP_FOREGROUND_REMOVE)
        } else {
            @Suppress("DEPRECATION")
            stopForeground(true)
        }
    }

    @SuppressLint("MissingPermission")
    private fun startBleScan() {
        if (scanning) {
            updateBus("Tarama zaten aktif")
            return
        }
        val bm = getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
        val adapter: BluetoothAdapter? = bm.adapter
        if (adapter == null || !adapter.isEnabled) {
            scanning = false
            updateBus("Bluetooth kapalı! Lütfen Bluetooth'u açın.")
            return
        }

        scanner = adapter.bluetoothLeScanner
        if (scanner == null) {
            scanning = false
            updateBus("BLE tarayıcı bulunamadı.")
            return
        }

        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()

        try {
            scanner?.startScan(null, settings, scanCallback)
            scanning = true
            mainHandler.removeCallbacks(tickRunnable)
            mainHandler.post(tickRunnable)
        } catch (se: SecurityException) {
            scanning = false
            updateBus("Bluetooth/Konum izni eksik.")
        }
    }

    @SuppressLint("MissingPermission")
    private fun stopBleScan() {
        mainHandler.removeCallbacks(tickRunnable)
        if (scanning) {
            try {
                scanner?.stopScan(scanCallback)
            } catch (_: Exception) {
            }
        }
        scanning = false
        lastHttpInfo = "Durduruldu"
        updateBus("Tarama durduruldu")
    }

    private fun postTelemetryAsync(nowMs: Long) {
        val targetUrl = "$serverUrl/api/gateway_telemetry"
        val tagsArr = JSONArray()
        for (tag in tagsMap.values) {
            if (tag.isTestBeacon) continue // GW-KAPI test sinyalini sunucu etiket listesine karıştırma
            if ((nowMs - tag.lastSeenElapsedMs) > TAG_TTL_MS) continue
            val obj = JSONObject()
            obj.put("mac", tag.mac.lowercase())
            obj.put("name", tag.name)
            obj.put("raw_rssi", tag.rawRssi)
            obj.put("kalman_rssi", String.format(java.util.Locale.US, "%.1f", tag.kalmanRssi).toDouble())
            tagsArr.put(obj)
        }

        val bodyJson = JSONObject()
        bodyJson.put("gateway_id", "GW-TELEFON")
        bodyJson.put("tags", tagsArr)
        val payload = bodyJson.toString()
        val count = tagsArr.length()

        httpExecutor.execute {
            var conn: HttpURLConnection? = null
            try {
                conn = (URL(targetUrl).openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"
                    connectTimeout = 2000
                    readTimeout = 2000
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json; charset=UTF-8")
                }
                OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(payload) }
                val code = conn.responseCode
                lastHttpInfo = "HTTP $code (Gönderilen etiket: $count)"
            } catch (e: Exception) {
                lastHttpInfo = "Bağlantı hatası: ${e.javaClass.simpleName}"
            } finally {
                conn?.disconnect()
            }
            mainHandler.post {
                if (scanning && currentMode == AppMode.FIXED_GATEWAY) {
                    updateBus("Sabit Mod aktif — 3. köşe verisi gönderiliyor")
                }
            }
        }
    }

    private fun loadCachedLabels() {
        val prefs = getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val raw = prefs.getString(LABELS_CACHE_KEY, null) ?: return
        runCatching {
            val obj = JSONObject(raw)
            val keys = obj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                labelCache[k.uppercase()] = obj.getString(k)
            }
        }
    }

    private fun syncLabelsAsync() {
        val targetUrl = "$serverUrl/api/state"
        httpExecutor.execute {
            var conn: HttpURLConnection? = null
            try {
                conn = (URL(targetUrl).openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 1500
                    readTimeout = 1500
                }
                if (conn.responseCode == 200) {
                    val text = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
                    val root = JSONObject(text)
                    val arr = root.optJSONArray("tags") ?: return@execute
                    val cacheObj = JSONObject()
                    for (i in 0 until arr.length()) {
                        val item = arr.getJSONObject(i)
                        val mac = item.optString("mac", "").uppercase()
                        val label = item.optString("label", "")
                        if (mac.isNotBlank() && label.isNotBlank()) {
                            labelCache[mac] = label
                            cacheObj.put(mac, label)
                        }
                    }
                    getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
                        .edit()
                        .putString(LABELS_CACHE_KEY, cacheObj.toString())
                        .apply()
                }
            } catch (_: Exception) {
            } finally {
                conn?.disconnect()
            }
        }
    }

    private fun updateBus(statusText: String) {
        val nowMs = SystemClock.elapsedRealtime()
        val list = tagsMap.values
            .filter {
                if (currentMode == AppMode.FIXED_GATEWAY && it.isTestBeacon) false
                else (nowMs - it.lastSeenElapsedMs) <= 10000L
            }
            .map {
                val ageSec = (nowMs - it.lastSeenElapsedMs) / 1000.0
                val dist = rssiToDistance(it.kalmanRssi, rssi1mPhone, 2.4)
                val friendly = labelCache[it.mac]
                TagSnapshot(
                    mac = it.mac,
                    name = if (!friendly.isNullOrBlank()) friendly else it.name,
                    rawRssi = it.rawRssi,
                    kalmanRssi = it.kalmanRssi,
                    distanceM = dist,
                    ageSec = ageSec,
                    isTestBeacon = it.isTestBeacon
                )
            }
            .sortedByDescending { it.kalmanRssi }

        ScanStateBus.snapshot = ServiceStatusSnapshot(
            scanning = scanning,
            mode = currentMode,
            serverUrl = serverUrl,
            rssi1mPhone = rssi1mPhone,
            statusText = statusText,
            httpText = lastHttpInfo,
            tags = list
        )
    }
}
