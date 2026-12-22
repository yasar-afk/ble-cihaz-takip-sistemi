package com.hastane.blealici

import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

enum class AppMode {
    FIXED_GATEWAY,
    HAND_RADAR
}

class KalmanFilter1D(
    private val q: Double = 0.08,
    private val r: Double = 1.60
) {
    private var estimate: Double? = null
    private var errorCov: Double = 1.0

    fun update(measurement: Double): Double {
        val prev = estimate
        if (prev == null) {
            estimate = measurement
            return measurement
        }
        errorCov += q
        val k = errorCov / (errorCov + r)
        val next = prev + k * (measurement - prev)
        estimate = next
        errorCov = (1.0 - k) * errorCov
        return next
    }
}

fun rssiToDistance(rssi: Double, rssi1m: Double = -59.0, n: Double = 2.4): Double {
    val exp = (rssi1m - rssi) / (10.0 * n)
    val d = 10.0.pow(exp)
    return max(0.20, min(d, 25.0))
}

data class TagSnapshot(
    val mac: String,
    val name: String,
    val rawRssi: Int,
    val kalmanRssi: Double,
    val distanceM: Double,
    val ageSec: Double,
    val isTestBeacon: Boolean
)

data class ServiceStatusSnapshot(
    val scanning: Boolean = false,
    val mode: AppMode = AppMode.FIXED_GATEWAY,
    val serverUrl: String = "http://192.168.137.1:8000",
    val rssi1mPhone: Double = -59.0,
    val statusText: String = "Hazır (Tarama kapalı)",
    val httpText: String = "—",
    val tags: List<TagSnapshot> = emptyList()
)

object ScanStateBus {
    @Volatile
    var snapshot: ServiceStatusSnapshot = ServiceStatusSnapshot()
}
