package com.mv.wallpapers.plugin

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.core.content.FileProvider
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject

/**
 * Checks the private mv-walls-admin releases for a newer build and installs it with the system installer.
 * The repo is private, so both the check and the download use the GitHub token from Settings.
 */
object UpdateChecker {
    private val LATEST = if (BuildConfig.ADMIN) "https://api.github.com/repos/markoman013/mv-walls-admin/releases/latest"
        else "https://api.github.com/repos/markoman013/mv-walls/releases/latest"

    data class Update(val version: String, val apkUrl: String, val fileName: String, val bytes: Long)

    /** Returns the newer release, or null if up to date / offline. Call off the main thread. */
    /** Why the last check failed (null = it worked). Shown instead of a false "up to date". */
    @Volatile var lastError: String? = null

    fun check(): Update? {
        lastError = null
        return try {
            val connection = URL(LATEST).openConnection() as HttpURLConnection
            val body = try {
                connection.connectTimeout = 10_000
                connection.readTimeout = 15_000
                connection.useCaches = false
                connection.setRequestProperty("Accept", "application/vnd.github+json")
                if (BuildConfig.ADMIN) connection.setRequestProperty("Authorization", "Bearer " +
                    (GitHubApi.token ?: run { lastError = "no GitHub token added"; return null }))
                if (connection.responseCode != HttpURLConnection.HTTP_OK) {
                    lastError = when (connection.responseCode) {
                        401 -> "token not accepted, check it was pasted fully"
                        403, 404 -> "token can't see mv-walls-admin, give it access to that repo"
                        else -> "GitHub answered ${connection.responseCode}"
                    }; return null
                }
                connection.inputStream.bufferedReader().use { it.readText() }
            } finally {
                connection.disconnect()
            }
            val root = JSONObject(body)
            val version = root.getString("tag_name").substringAfter("v", "")
            // Compare build numbers (from the release notes); fall back to version names.
            val build = Regex("Build: (\\d+)").find(root.optString("body", ""))?.groupValues?.get(1)?.toIntOrNull()
            val newer = if (build != null) build > BuildConfig.VERSION_CODE else isNewer(version, BuildConfig.VERSION_NAME)
            if (!newer) return null
            val assets = root.getJSONArray("assets")
            for (i in 0 until assets.length()) {
                val a = assets.getJSONObject(i)
                val name = a.getString("name")
                if (name.endsWith(".apk")) {
                    // API asset URL: works for private repos (browser_download_url does not).
                    return Update(version, a.getString("url"), name, a.optLong("size", 0))
                }
            }
            null
        } catch (e: Exception) {
            lastError = "no connection to GitHub"
            null
        }
    }

    fun isNewer(remote: String, local: String): Boolean {
        val r = remote.split('.').map { it.toIntOrNull() ?: 0 }
        val l = local.split('.').map { it.toIntOrNull() ?: 0 }
        for (i in 0 until maxOf(r.size, l.size)) {
            val a = r.getOrElse(i) { 0 }
            val b = l.getOrElse(i) { 0 }
            if (a != b) return a > b
        }
        return false
    }

    /** Deletes downloaded update files. Runs on every start and right after the app is updated. */
    fun cleanup(context: android.content.Context) {
        File(context.cacheDir, "updates").deleteRecursively()
    }

    /** Downloads the APK into the cache. Call off the main thread. */
    fun download(activity: Activity, update: Update, progress: (Int) -> Unit): File {
        val dir = File(activity.cacheDir, "updates").apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() }
        val file = File(dir, update.fileName)
        val connection = URL(update.apkUrl).openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 15_000
            connection.readTimeout = 60_000
            connection.instanceFollowRedirects = true
            // Asks GitHub for the file itself; it redirects to a signed download link
            // (the token is not sent on to that other host).
            connection.setRequestProperty("Accept", "application/octet-stream")
            if (BuildConfig.ADMIN) GitHubApi.token?.let { connection.setRequestProperty("Authorization", "Bearer $it") }
            val total = connection.contentLengthLong.takeIf { it > 0 } ?: update.bytes
            connection.inputStream.use { input ->
                file.outputStream().use { output ->
                    val buffer = ByteArray(64 * 1024)
                    var done = 0L
                    while (true) {
                        val n = input.read(buffer)
                        if (n < 0) break
                        output.write(buffer, 0, n)
                        done += n
                        if (total > 0) progress((done * 100 / total).toInt())
                    }
                }
            }
        } finally {
            connection.disconnect()
        }
        return file
    }

    /** Opens Android's installer. First time, sends the user to allow installs from this app. */
    fun install(activity: Activity, file: File) {
        if (Build.VERSION.SDK_INT >= 26 && !activity.packageManager.canRequestPackageInstalls()) {
            Toast.makeText(activity, "Allow " + activity.getString(R.string.app_name) + " to install apps, then press Update again", Toast.LENGTH_LONG).show()
            try {
                activity.startActivity(
                    Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + activity.packageName))
                )
            } catch (_: ActivityNotFoundException) {
                Toast.makeText(activity, "Settings > Apps > Special app access > Install unknown apps", Toast.LENGTH_LONG).show()
            }
            return
        }
        val uri = FileProvider.getUriForFile(activity, activity.packageName + ".updates", file)
        val intent = Intent(Intent.ACTION_VIEW)
            .setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        activity.startActivity(intent)
    }
}

// Builds are signed with the original key (secret MV_KEYSTORE_BASE64).
