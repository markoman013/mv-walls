package com.mv.wallpapers.plugin

import android.app.Activity
import android.widget.Toast
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONArray
import org.json.JSONObject

/**
 * Public app: suggestions, sent to the MV Walls Worker. Each becomes (or adds to the tally of) a GitHub
 * issue that the maintainer reviews by hand; nothing changes automatically. Sent: the photo or collection, the
 * suggestion, the app version and the TV model. Nothing personal.
 *
 * Photo (Hold OK on a photo → Suggest changes):
 *   - Collections & seasons: tick where it belongs, then Send suggestion (Back cancels).
 *   - Fix the crop: show more on top / bottom / left / right.
 *   - Report a problem: watermark or text, blurry, people, looks AI-made.
 * Collection (Hold OK on a collection card): Suggest more photos.
 */
object Suggest {
    /** Shown under every suggestion list. */
    const val NOTE = "Suggestions are sent to the GitHub repo issues page.\n" +
        "What is sent: the photo, your suggestion, app version and device model. No personal data is ever saved or sent."

    fun row(activity: Activity, lib: Library, item: LibraryItem): MenuDialog.Row =
        MenuDialog.Row(R.drawable.ic_edit, "Suggest changes", note = NOTE, children = {
            listOf(
                collectionsRow(activity, lib, item),
                MenuDialog.Row(R.drawable.ic_crop, "Fix cropping", note = NOTE, children = {
                    listOf("top", "bottom", "left", "right").map { side ->
                        MenuDialog.Row(R.drawable.ic_crop, "Show more on the $side") {
                            send(activity, lib, JSONObject().put("kind", "crop").put("file", item.path).put("detail", side))
                        }
                    }
                }),
                MenuDialog.Row(R.drawable.ic_warning, "Report image issue", note = NOTE, children = {
                    listOf(
                        "watermark" to "Watermark or text on it",
                        "blurry" to "Blurry or low quality",
                        "people" to "People in it",
                        "ai" to "Looks AI-made or fake",
                    ).map { (id, label) ->
                        MenuDialog.Row(R.drawable.ic_warning, label) {
                            send(activity, lib, JSONObject().put("kind", "problem").put("file", item.path).put("detail", id))
                        }
                    }
                }),
                BugReport.row(activity, lib),
            )
        })

    /** Hold OK on a collection card. */
    fun moreRow(activity: Activity, lib: Library, c: LibraryCollection): MenuDialog.Row =
        MenuDialog.Row(R.drawable.ic_add_photo, "Suggest more photos") {
            send(activity, lib, JSONObject().put("kind", "more").put("collection", c.id))
        }

    private fun collectionsRow(activity: Activity, lib: Library, item: LibraryItem): MenuDialog.Row {
        val now = item.memberships.toSet()
        val chosen = now.toMutableSet()
        val folders = lib.collections.filter { !it.season }.sortedBy { it.name.lowercase() }
        val seasons = lib.collections.filter { it.season }
            .sortedBy { WallpaperLibrary.SEASON_ORDER.indexOf(it.id).let { i -> if (i < 0) 99 else i } }
        return MenuDialog.Row(
            R.drawable.ic_folder, "Collections & seasons", note = NOTE,
            children = {
                (folders + seasons).map { c ->
                    MenuDialog.Row(if (c.id in chosen) R.drawable.check_white_on else R.drawable.check_white_off,
                        if (c.season) "${c.name}  (season)" else c.name,
                        stay = true, dividerBefore = c.id == seasons.firstOrNull()?.id) {
                        if (c.id in chosen) chosen -= c.id else chosen += c.id
                    }
                } + MenuDialog.Row(R.drawable.ic_send, "Send suggestion", dividerBefore = true) {
                    when {
                        chosen == now -> Toast.makeText(activity, "Nothing changed yet: tick or untick something first", Toast.LENGTH_LONG).show()
                        chosen.none { id -> folders.any { it.id == id } } ->
                            Toast.makeText(activity, "Pick at least one collection (not only seasons)", Toast.LENGTH_LONG).show()
                        else -> send(activity, lib, JSONObject().put("kind", "collections").put("file", item.path)
                            .put("now", JSONArray(item.memberships)).put("want", JSONArray(chosen.toList())))
                    }
                    chosen.clear(); chosen += now
                }
            },
            // Back cancels: nothing is sent and the ticks reset.
            onLeave = { chosen.clear(); chosen += now; false }
        )
    }

    private fun send(activity: Activity, lib: Library, body: JSONObject) {
        val url = lib.suggest
        if (url.isEmpty()) {
            Toast.makeText(activity, "Suggestions aren't open yet. Thanks anyway!", Toast.LENGTH_LONG).show()
            return
        }
        body.put("app", BuildConfig.VERSION_NAME).put("model", CheckIn.model())
        Toast.makeText(activity, "Sending…", Toast.LENGTH_SHORT).show()
        Thread {
            val ok = try {
                val bytes = body.toString().toByteArray()
                val c = URL(url).openConnection() as HttpURLConnection
                try {
                    c.requestMethod = "POST"
                    c.doOutput = true
                    c.connectTimeout = 10_000
                    c.readTimeout = 20_000
                    c.setRequestProperty("Content-Type", "application/json")
                    c.outputStream.use { it.write(bytes) }
                    c.responseCode in 200..299
                } finally {
                    c.disconnect()
                }
            } catch (_: Exception) {
                false
            }
            activity.runOnUiThread {
                Toast.makeText(activity,
                    if (ok) "Thanks! Sent for review." else "Couldn't send it. Try again later.",
                    Toast.LENGTH_LONG).show()
            }
        }.start()
    }
}
