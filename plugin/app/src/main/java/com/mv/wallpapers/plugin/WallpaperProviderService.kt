package com.mv.wallpapers.plugin

import android.app.Service
import android.content.Intent
import android.os.Binder
import android.os.IBinder
import android.os.SystemClock
import android.util.Log
import tv.projectivy.plugin.wallpaperprovider.api.Event
import tv.projectivy.plugin.wallpaperprovider.api.IWallpaperProviderService
import tv.projectivy.plugin.wallpaperprovider.api.Wallpaper

class WallpaperProviderService : Service() {
    override fun onCreate() {
        super.onCreate()
        PreferencesManager.init(this)
        BugReport.install(this)
    }

    override fun onBind(intent: Intent): IBinder = binder

    private val binder = object : IWallpaperProviderService.Stub() {
        override fun getWallpapers(event: Event?): List<Wallpaper> {
            val caller = callerPackage()
            val newBatch = isManualRefresh(caller, event)
            Log.i(TAG, "getWallpapers from $caller, event=${event?.eventType}, newBatch=$newBatch")
            // Projectivy: only the timer. Monet also sends its refresh button through here.
            if (event != null && event !is Event.TimeElapsed) return emptyList()
            return try {
                if (!BuildConfig.ADMIN) WallpaperLibrary.load(applicationContext, allowNetwork = false)
                    ?.let { CheckIn.maybe(applicationContext, it.suggest) }
                WallpaperLibrary.nextBatch(applicationContext, newBatch)
            } catch (e: Exception) {
                Log.e(TAG, "Could not build wallpaper batch", e)
                BugReport.log(applicationContext, e)
                emptyList()
            }
        }

        override fun getPreferences(): String = PreferencesManager.export()

        override fun setPreferences(params: String) {
            PreferencesManager.import(params)
        }
    }

    private fun callerPackage(): String =
        packageManager.getPackagesForUid(Binder.getCallingUid())?.firstOrNull() ?: "unknown"

    /**
     * Launchers ask about once a minute (items cache = 60 s) and get the same batch for an hour.
     * Monet's Refresh button asks again straight away: a Monet call well inside the minute
     * (or with no event at all) means "give me new wallpapers now".
     */
    private fun isManualRefresh(caller: String, event: Event?): Boolean {
        if (!caller.startsWith(MONET)) return false
        val now = SystemClock.elapsedRealtime()
        synchronized(lastCall) {
            val prev = lastCall[caller]
            lastCall[caller] = now
            if (now - lastRefresh < 10_000) return false // one refresh per press
            val manual = event == null || (prev != null && now - prev < EARLY_MS)
            if (manual) lastRefresh = now
            return manual
        }
    }

    companion object {
        private const val TAG = "MVWallpapers"
        private const val MONET = "com.klevico.monet"
        private const val EARLY_MS = 45_000L
        private val lastCall = HashMap<String, Long>()
        private var lastRefresh = 0L
    }
}
