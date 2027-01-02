package com.mv.wallpapers.plugin

import android.Manifest
import android.app.Activity
import android.content.ContentValues
import android.content.pm.PackageManager
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.widget.Toast
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * Download photo(s) to Downloads → MV Walls. Android 10+ needs no permission; older Android asks for
 * storage access only when Download is pressed.
 */
object Downloads {
    private const val FOLDER = "MV Walls"
    private const val REQUEST = 4711

    fun row(activity: Activity, library: Library, items: List<LibraryItem>, label: String): MenuDialog.Row =
        MenuDialog.Row(R.drawable.ic_download, label) { start(activity, library, items) }

    /** A whole collection or season, into Downloads > MV Walls > <name>, after a size check. */
    fun collectionRow(activity: Activity, library: Library, collectionId: String, name: String): MenuDialog.Row =
        MenuDialog.Row(R.drawable.ic_download, "Download collection") {
            val items = WallpaperLibrary.itemsIn(library, collectionId)
            if (items.isEmpty()) return@Row
            val gb = items.sumOf { it.bytes } / 1_000_000_000.0
            val size = if (gb >= 1) String.format(java.util.Locale.US, "%.1f GB", gb)
                else "${(items.sumOf { it.bytes } / 1_000_000).coerceAtLeast(1)} MB"
            Popup.show(activity, "Download $name?", "${items.size} photos, about $size.\nSaved to Downloads > $FOLDER > $name.",
                icon = R.drawable.ic_download, confirm = "Download") {
                start(activity, library, items, "$FOLDER/$name")
            }
        }

    private fun start(activity: Activity, library: Library, items: List<LibraryItem>, folder: String = FOLDER) {
        if (items.isEmpty()) return
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q &&
            activity.checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            activity.requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE), REQUEST)
            Toast.makeText(activity, "Allow storage access, then press Download again.", Toast.LENGTH_LONG).show()
            return
        }
        Toast.makeText(activity, if (items.size == 1) "Downloading…" else "Downloading ${items.size} photos…", Toast.LENGTH_SHORT).show()
        Thread {
            var done = 0
            var reason: String? = null
            for (item in items) {
                try {
                    val bytes = fetch(WallpaperLibrary.url(library, item.path))
                    save(activity, item.path.substringAfterLast('/'), bytes, folder)
                    done++
                } catch (e: Exception) {
                    reason = e.message?.takeIf { it.isNotBlank() && it.length < 80 }
                    BugReport.log(activity, e)
                }
            }
            activity.runOnUiThread {
                val where = folder.replace("/", " > ")
                val msg = when {
                    done == items.size && done == 1 -> "Downloaded to Downloads > $where"
                    done == items.size -> "Downloaded $done photos to Downloads > $where"
                    done > 0 -> "Downloaded $done of ${items.size} to Downloads > $where"
                    reason != null -> "Download failed: $reason"
                    else -> "Download failed"
                }
                Toast.makeText(activity, msg, Toast.LENGTH_LONG).show()
            }
        }.start()
    }

    private fun fetch(url: String): ByteArray {
        val c = URL(url).openConnection() as HttpURLConnection
        try {
            c.connectTimeout = 15_000; c.readTimeout = 60_000
            if (c.responseCode != 200) throw IllegalStateException("server answered ${c.responseCode}")
            return c.inputStream.use { it.readBytes() }
        } finally { c.disconnect() }
    }

    private fun save(activity: Activity, name: String, bytes: ByteArray, folder: String) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.MIME_TYPE, "image/jpeg")
                put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/" + folder)
            }
            val uri = activity.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw IllegalStateException("no space in Downloads")
            activity.contentResolver.openOutputStream(uri)?.use { it.write(bytes) } ?: throw IllegalStateException("can't write")
        } else {
            @Suppress("DEPRECATION")
            val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), folder)
            if (!dir.exists() && !dir.mkdirs()) throw IllegalStateException("can't create the folder")
            File(dir, name).writeBytes(bytes)
        }
    }
}
