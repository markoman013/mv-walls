package com.mv.wallpapers.plugin

import android.annotation.SuppressLint
import android.content.Context
import android.os.Build
import android.provider.Settings
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import org.json.JSONObject

/**
 * Public app only: an anonymous check-in, at most once a day, so installs and active TVs can be counted.
 * Sends a scrambled (SHA-256) device ID, the app version and the TV model. The raw ID never leaves the TV,
 * and the Worker stores no IP address. Kept in its own small file, outside the settings backup.
 */
object CheckIn {
    private const val DAY_MS = 24 * 60 * 60 * 1000L

    fun maybe(context: Context, workerUrl: String) {
        if (BuildConfig.ADMIN || workerUrl.isEmpty()) return
        val prefs = context.getSharedPreferences("mv_walls_checkin", Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        if (now - prefs.getLong("last", 0L) < DAY_MS) return
        prefs.edit().putLong("last", now).apply() // one try a day, even if it fails
        Thread {
            try {
                val body = JSONObject()
                    .put("id", deviceHash(context))
                    .put("app", BuildConfig.VERSION_NAME)
                    .put("model", model())
                    .toString().toByteArray()
                val c = URL(workerUrl.trimEnd('/') + "/checkin").openConnection() as HttpURLConnection
                try {
                    c.requestMethod = "POST"; c.doOutput = true
                    c.connectTimeout = 10_000; c.readTimeout = 15_000
                    c.setRequestProperty("Content-Type", "application/json")
                    c.outputStream.use { it.write(body) }
                    c.responseCode
                } finally { c.disconnect() }
            } catch (_: Exception) { }
        }.start()
    }

    /** TV model, e.g. "Google Chromecast" (manufacturer not repeated). */
    fun model(): String {
        val m = Build.MODEL.orEmpty().trim()
        val maker = Build.MANUFACTURER.orEmpty().trim().replaceFirstChar { it.uppercase() }
        return if (m.startsWith(maker, ignoreCase = true)) m else "$maker $m".trim()
    }

    @SuppressLint("HardwareIds")
    private fun deviceHash(context: Context): String {
        val raw = Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID) ?: "unknown"
        val digest = MessageDigest.getInstance("SHA-256").digest("mv-walls:$raw".toByteArray())
        return digest.joinToString("") { "%02x".format(it) }.take(32)
    }
}
