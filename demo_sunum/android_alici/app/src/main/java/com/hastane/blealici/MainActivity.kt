package com.hastane.blealici

import android.Manifest
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.location.LocationManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.widget.SwitchCompat
import androidx.core.content.ContextCompat
import androidx.core.location.LocationManagerCompat
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.util.Locale
import java.util.concurrent.Executors
import kotlin.math.max
import kotlin.math.min

class MainActivity : AppCompatActivity() {

    private val prefs by lazy { getSharedPreferences("hastane_ble_prefs", Context.MODE_PRIVATE) }
    private val uiHandler = Handler(Looper.getMainLooper())
    private val discoveryExecutor = Executors.newSingleThreadExecutor()

    private lateinit var etServerUrl: EditText
    private lateinit var btnDiscoverServer: Button
    private lateinit var btnSaveUrl: Button
    private lateinit var btnModeFixed: Button
    private lateinit var btnModeRadar: Button
    private lateinit var btnToggleScan: Button
    private lateinit var swKeepScreen: SwitchCompat
    private lateinit var tvStatus: TextView
    private lateinit var tvTagHeader: TextView
    private lateinit var tvRefInfo: TextView
    private lateinit var btnRefMinus: Button
    private lateinit var btnRefPlus: Button
    private lateinit var llTagContainer: LinearLayout

    private var selectedMode: AppMode = AppMode.FIXED_GATEWAY
    private var rssi1mPhone: Double = -59.0

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        if (hasEssentialBlePermissions()) {
            startScanService()
        } else {
            Toast.makeText(
                this,
                "BLE taraması için Bluetooth (ve Konum) izinleri gerekli.",
                Toast.LENGTH_LONG
            ).show()
        }
    }

    private fun hasEssentialBlePermissions(): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_SCAN) == PackageManager.PERMISSION_GRANTED &&
                ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED
        } else {
            ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
        }
    }

    private val refreshRunnable = object : Runnable {
        override fun run() {
            renderSnapshot(ScanStateBus.snapshot)
            uiHandler.postDelayed(this, 450L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        etServerUrl = findViewById(R.id.etServerUrl)
        btnDiscoverServer = findViewById(R.id.btnDiscoverServer)
        btnSaveUrl = findViewById(R.id.btnSaveUrl)
        btnModeFixed = findViewById(R.id.btnModeFixed)
        btnModeRadar = findViewById(R.id.btnModeRadar)
        btnToggleScan = findViewById(R.id.btnToggleScan)
        swKeepScreen = findViewById(R.id.swKeepScreen)
        tvStatus = findViewById(R.id.tvStatus)
        tvTagHeader = findViewById(R.id.tvTagHeader)
        tvRefInfo = findViewById(R.id.tvRefInfo)
        btnRefMinus = findViewById(R.id.btnRefMinus)
        btnRefPlus = findViewById(R.id.btnRefPlus)
        llTagContainer = findViewById(R.id.llTagContainer)

        val savedUrl = prefs.getString("server_url", "http://192.168.137.1:8000")!!
        val savedModeStr = prefs.getString("mode", AppMode.FIXED_GATEWAY.name)!!
        selectedMode = runCatching { AppMode.valueOf(savedModeStr) }.getOrDefault(AppMode.FIXED_GATEWAY)
        rssi1mPhone = prefs.getFloat("rssi_1m_phone", -59.0f).toDouble()

        etServerUrl.setText(savedUrl)
        updateRefText()
        applyKeepScreen(swKeepScreen.isChecked)
        updateModeButtons()

        btnDiscoverServer.setOnClickListener {
            discoverServerViaUdp()
        }

        btnRefMinus.setOnClickListener {
            rssi1mPhone = max(-75.0, rssi1mPhone - 1.0)
            saveAndPushRef()
        }

        btnRefPlus.setOnClickListener {
            rssi1mPhone = min(-45.0, rssi1mPhone + 1.0)
            saveAndPushRef()
        }

        btnSaveUrl.setOnClickListener {
            val cleaned = etServerUrl.text.toString().trim().trimEnd('/')
            if (cleaned.isEmpty()) return@setOnClickListener
            etServerUrl.setText(cleaned)
            prefs.edit().putString("server_url", cleaned).apply()
            if (ScanStateBus.snapshot.scanning) {
                sendServiceAction(BleScanService.ACTION_UPDATE_CONFIG)
            }
            Toast.makeText(this, "Sunucu adresi kaydedildi", Toast.LENGTH_SHORT).show()
        }

        btnModeFixed.setOnClickListener {
            selectedMode = AppMode.FIXED_GATEWAY
            prefs.edit().putString("mode", selectedMode.name).apply()
            updateModeButtons()
            if (ScanStateBus.snapshot.scanning) {
                sendServiceAction(BleScanService.ACTION_UPDATE_CONFIG)
            }
        }

        btnModeRadar.setOnClickListener {
            selectedMode = AppMode.HAND_RADAR
            prefs.edit().putString("mode", selectedMode.name).apply()
            updateModeButtons()
            if (ScanStateBus.snapshot.scanning) {
                sendServiceAction(BleScanService.ACTION_UPDATE_CONFIG)
            }
        }

        swKeepScreen.setOnCheckedChangeListener { _, isChecked ->
            applyKeepScreen(isChecked)
        }

        btnToggleScan.setOnClickListener {
            if (ScanStateBus.snapshot.scanning) {
                sendServiceAction(BleScanService.ACTION_STOP)
            } else {
                ensurePermissionsAndStart()
            }
        }
    }

    override fun onResume() {
        super.onResume()
        uiHandler.post(refreshRunnable)
    }

    override fun onPause() {
        uiHandler.removeCallbacks(refreshRunnable)
        super.onPause()
    }

    private fun applyKeepScreen(keepOn: Boolean) {
        if (keepOn) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    private fun updateModeButtons() {
        if (selectedMode == AppMode.FIXED_GATEWAY) {
            btnModeFixed.setBackgroundColor(Color.parseColor("#0284C7"))
            btnModeFixed.setTextColor(Color.WHITE)
            btnModeRadar.setBackgroundColor(Color.parseColor("#334155"))
            btnModeRadar.setTextColor(Color.parseColor("#CBD5E1"))
        } else {
            btnModeRadar.setBackgroundColor(Color.parseColor("#0284C7"))
            btnModeRadar.setTextColor(Color.WHITE)
            btnModeFixed.setBackgroundColor(Color.parseColor("#334155"))
            btnModeFixed.setTextColor(Color.parseColor("#CBD5E1"))
        }
    }

    private fun ensurePermissionsAndStart() {
        val bm = getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
        val adapter: BluetoothAdapter? = bm.adapter
        if (adapter == null || !adapter.isEnabled) {
            Toast.makeText(this, "Lütfen telefonun Bluetooth'unu açın.", Toast.LENGTH_LONG).show()
            return
        }

        val needed = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_SCAN) != PackageManager.PERMISSION_GRANTED) {
                needed.add(Manifest.permission.BLUETOOTH_SCAN)
            }
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED) {
                needed.add(Manifest.permission.BLUETOOTH_CONNECT)
            }
        }
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            needed.add(Manifest.permission.ACCESS_FINE_LOCATION)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                needed.add(Manifest.permission.POST_NOTIFICATIONS)
            }
        }

        if (needed.isNotEmpty()) {
            permissionLauncher.launch(needed.toTypedArray())
        } else {
            startScanService()
        }
    }

    private fun updateRefText() {
        tvRefInfo.text = String.format(Locale.US, "Ref 1m: %.0f dBm", rssi1mPhone)
    }

    private fun saveAndPushRef() {
        prefs.edit().putFloat("rssi_1m_phone", rssi1mPhone.toFloat()).apply()
        updateRefText()
        if (ScanStateBus.snapshot.scanning) {
            sendServiceAction(BleScanService.ACTION_UPDATE_CONFIG)
        }
    }

    private fun discoverServerViaUdp() {
        btnDiscoverServer.isEnabled = false
        btnDiscoverServer.text = "..."
        discoveryExecutor.execute {
            var foundUrl: String? = null
            var sock: DatagramSocket? = null
            try {
                sock = DatagramSocket().apply {
                    broadcast = true
                    soTimeout = 1500
                }
                val data = "DISCOVER_BLE_SERVER".toByteArray(Charsets.UTF_8)
                val pkt = DatagramPacket(data, data.size, InetAddress.getByName("255.255.255.255"), 8001)
                sock.send(pkt)

                val rxBuf = ByteArray(128)
                val rxPkt = DatagramPacket(rxBuf, rxBuf.size)
                sock.receive(rxPkt)
                val resp = String(rxPkt.data, 0, rxPkt.length, Charsets.UTF_8).trim()
                if (resp.startsWith("BLE_SERVER_OK|")) {
                    val port = resp.substringAfter("|").trim()
                    val ip = rxPkt.address.hostAddress
                    if (!ip.isNullOrBlank()) {
                        foundUrl = "http://$ip:$port"
                    }
                }
            } catch (_: Exception) {
            } finally {
                sock?.close()
            }

            uiHandler.post {
                btnDiscoverServer.isEnabled = true
                btnDiscoverServer.text = "Bul"
                if (foundUrl != null) {
                    etServerUrl.setText(foundUrl)
                    prefs.edit().putString("server_url", foundUrl).apply()
                    if (ScanStateBus.snapshot.scanning) {
                        sendServiceAction(BleScanService.ACTION_UPDATE_CONFIG)
                    }
                    Toast.makeText(this, "Sunucu bulundu: $foundUrl", Toast.LENGTH_SHORT).show()
                } else {
                    Toast.makeText(this, "Ağda sunucu bulunamadı (aynı Wi-Fi & Firewall 8001 kontrol edin).", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun startScanService() {
        val lm = getSystemService(Context.LOCATION_SERVICE) as? LocationManager
        if (lm != null && !LocationManagerCompat.isLocationEnabled(lm)) {
            Toast.makeText(
                this,
                "Uyarı: Telefonun Konum (GPS) ayarı kapalı! Cihazlar görünmezse Konum'u açın.",
                Toast.LENGTH_LONG
            ).show()
        }
        val url = etServerUrl.text.toString().trim().trimEnd('/')
        prefs.edit().putString("server_url", url).putString("mode", selectedMode.name).apply()
        val intent = Intent(this, BleScanService::class.java).apply {
            action = BleScanService.ACTION_START
            putExtra(BleScanService.EXTRA_URL, url)
            putExtra(BleScanService.EXTRA_MODE, selectedMode.name)
            putExtra(BleScanService.EXTRA_RSSI_1M, rssi1mPhone)
        }
        ContextCompat.startForegroundService(this, intent)
    }

    private fun sendServiceAction(action: String) {
        val url = etServerUrl.text.toString().trim().trimEnd('/')
        val intent = Intent(this, BleScanService::class.java).apply {
            this.action = action
            putExtra(BleScanService.EXTRA_URL, url)
            putExtra(BleScanService.EXTRA_MODE, selectedMode.name)
            putExtra(BleScanService.EXTRA_RSSI_1M, rssi1mPhone)
        }
        startService(intent)
    }

    private fun renderSnapshot(snap: ServiceStatusSnapshot) {
        if (snap.scanning) {
            btnToggleScan.text = "Taramayı Durdur"
            btnToggleScan.setBackgroundColor(Color.parseColor("#DC2626"))
            tvStatus.setTextColor(Color.parseColor("#34D399"))
        } else {
            btnToggleScan.text = "Taramayı Başlat"
            btnToggleScan.setBackgroundColor(Color.parseColor("#10B981"))
            tvStatus.setTextColor(Color.parseColor("#FBBF24"))
        }
        tvStatus.text = "Durum: ${snap.statusText}\nSunucu: ${snap.httpText}"

        tvTagHeader.text = "Algılanan Etiketler (${snap.tags.size})"
        llTagContainer.removeAllViews()

        if (snap.tags.isEmpty()) {
            val emptyTv = TextView(this).apply {
                text = if (snap.scanning) {
                    "Henüz JDY-23 / HASTANE-TAG görülmedi. Etiketi yaklaştırın."
                } else {
                    "Başlamak için yukarıdan Taramayı Başlat butonuna basın."
                }
                setTextColor(Color.parseColor("#94A3B8"))
                textSize = 13f
                setPadding(16, 20, 16, 20)
                setBackgroundColor(Color.parseColor("#1E293B"))
            }
            llTagContainer.addView(emptyTv)
            return
        }

        val dp = resources.displayMetrics.density
        snap.tags.forEach { tag ->
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(Color.parseColor("#1E293B"))
                val pad = (12 * dp).toInt()
                setPadding(pad, pad, pad, pad)
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply {
                    bottomMargin = (8 * dp).toInt()
                }
            }

            val topRow = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
            }

            val titleTv = TextView(this).apply {
                val suffix = if (tag.isTestBeacon) " [Test Sinyali]" else ""
                text = "${tag.name}$suffix"
                setTextColor(Color.WHITE)
                textSize = 15f
                setTypeface(null, Typeface.BOLD)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }

            val distTv = TextView(this).apply {
                text = String.format(Locale.US, "%.2f m", tag.distanceM)
                setTextColor(Color.parseColor("#38BDF8"))
                textSize = 16f
                setTypeface(Typeface.MONOSPACE, Typeface.BOLD)
            }

            topRow.addView(titleTv)
            topRow.addView(distTv)

            val metaTv = TextView(this).apply {
                text = String.format(
                    Locale.US,
                    "%s  |  Kalman: %.1f dBm  |  Ham: %d dBm  (%.1f sn)",
                    tag.mac, tag.kalmanRssi, tag.rawRssi, tag.ageSec
                )
                setTextColor(Color.parseColor("#94A3B8"))
                textSize = 11f
                setPadding(0, (4 * dp).toInt(), 0, (6 * dp).toInt())
            }

            val pct = max(5, min(100, (((tag.kalmanRssi + 95.0) / 50.0) * 100.0).toInt()))
            val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
                max = 100
                progress = pct
            }

            card.addView(topRow)
            card.addView(metaTv)
            card.addView(bar)
            llTagContainer.addView(card)
        }
    }
}
