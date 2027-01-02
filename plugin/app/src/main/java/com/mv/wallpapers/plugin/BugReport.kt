package com.mv.wallpapers.plugin

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.os.Build
import android.widget.Toast
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONArray
import org.json.JSONObject

/**
 * Public app: Suggest changes → Report bug.
 *  - Quick bug report: pick what's wrong; sends the Android version, launcher + version, app version,
 *    TV model and the last few app errors. Becomes a GitHub issue (label "bug"), reviewed by hand.
 *  - Fill in bug report: QR code + link to GitHub's new-issue page, to describe it on a phone.
 * Errors are kept as type + short message only (no files, no personal data), at most [MAX] of them.
 */
object BugReport {
    private const val MAX = 5
    private const val PREFS = "mv_walls_errors"
    private const val ISSUE_URL = "https://github.com/markoman013/mv-walls/issues/new"

    const val NOTE = "Quick bug report sends: your Android version, launcher version, app version, device model, " +
        "recent app errors (if any). No personal data is sent."

    /** Remember an error (type and first line of the message, trimmed). */
    fun log(context: Context, e: Throwable) {
        try {
            val line = (e.javaClass.simpleName + ": " + (e.message ?: "").lineSequence().firstOrNull().orEmpty())
                .take(160)
            val p = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            val list = JSONArray(p.getString("e", "[]"))
            val out = JSONArray().put(line)
            for (i in 0 until minOf(list.length(), MAX - 1)) out.put(list.getString(i))
            p.edit().putString("e", out.toString()).apply()
        } catch (_: Exception) { }
    }

    /** Catches crashes too (then lets Android handle them as usual). */
    fun install(context: Context) {
        val app = context.applicationContext
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        if (previous is Handler) return
        Thread.setDefaultUncaughtExceptionHandler(Handler(app, previous))
    }

    private class Handler(val context: Context, val previous: Thread.UncaughtExceptionHandler?) : Thread.UncaughtExceptionHandler {
        override fun uncaughtException(t: Thread, e: Throwable) {
            log(context, e)
            previous?.uncaughtException(t, e)
        }
    }

    fun row(activity: Activity, lib: Library): MenuDialog.Row =
        MenuDialog.Row(R.drawable.ic_bug, "Report bug", note = NOTE, children = {
            listOf(
                MenuDialog.Row(R.drawable.ic_bug, "Quick bug report", note = NOTE, children = {
                    listOf(
                        "rotation" to "Wallpapers don't change",
                        "loading" to "Photos don't load or look broken",
                        "crash" to "App crashes or freezes",
                        "menus" to "Menus or buttons misbehave",
                        "settings" to "Settings don't save",
                        "other" to "Something else",
                    ).map { (id, label) ->
                        MenuDialog.Row(R.drawable.ic_bug, label) { send(activity, lib, id) }
                    }
                }),
                MenuDialog.Row(R.drawable.ic_edit, "Fill in bug report") {
                    Popup.show(activity, "Bug report", ISSUE_URL.removePrefix("https://"),
                        image = R.drawable.qr_issues, centered = true, confirm = "Open link", cancel = "Close") {
                        try {
                            activity.startActivity(Intent(Intent.ACTION_VIEW, android.net.Uri.parse(ISSUE_URL)))
                        } catch (_: Exception) {
                            Toast.makeText(activity, "No web browser on this TV. Scan the code with your phone.", Toast.LENGTH_LONG).show()
                        }
                    }
                },
            )
        })

    private fun launcher(context: Context): String = try {
        val home = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
        val pkg = context.packageManager.resolveActivity(home, 0)?.activityInfo?.packageName ?: "unknown"
        val info = context.packageManager.getPackageInfo(pkg, 0)
        val label = info.applicationInfo?.loadLabel(context.packageManager)?.toString() ?: pkg
        "$label ${info.versionName ?: ""}".trim()
    } catch (_: Exception) { "unknown" }

    private fun send(activity: Activity, lib: Library, detail: String) {
        val url = lib.suggest
        if (url.isEmpty()) return
        val errors = try {
            JSONArray(activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("e", "[]"))
        } catch (_: Exception) { JSONArray() }
        val body = JSONObject()
            .put("kind", "bug").put("detail", detail)
            .put("android", "${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
            .put("launcher", launcher(activity))
            .put("app", BuildConfig.VERSION_NAME).put("model", CheckIn.model())
            .put("errors", errors)
        Toast.makeText(activity, "Sending…", Toast.LENGTH_SHORT).show()
        Thread {
            val ok = try {
                val c = URL(url).openConnection() as HttpURLConnection
                try {
                    c.requestMethod = "POST"; c.doOutput = true
                    c.connectTimeout = 10_000; c.readTimeout = 20_000
                    c.setRequestProperty("Content-Type", "application/json")
                    c.outputStream.use { it.write(body.toString().toByteArray()) }
                    c.responseCode in 200..299
                } finally { c.disconnect() }
            } catch (_: Exception) { false }
            activity.runOnUiThread {
                Toast.makeText(activity, if (ok) "Thanks! Bug report sent." else "Couldn't send it. Try again later.",
                    Toast.LENGTH_LONG).show()
            }
        }.start()
    }
}
