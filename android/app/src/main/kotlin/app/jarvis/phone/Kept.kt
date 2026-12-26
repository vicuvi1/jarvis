package app.jarvis.phone

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit

/**
 * The few things the app keeps on the phone: the PC's address, whether it listens for the name, and
 * how the page looked last. Never the device's token: that stays with the page, and with the line's
 * service only in memory while it runs.
 */
class Kept(context: Context) {
    private val store: SharedPreferences = context.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    /** "https://name.tailnet.ts.net:8765", or "" before the first start. */
    var address: String
        get() = store.getString("address", "") ?: ""
        set(value) = store.edit { putString("address", value) }

    /** Listening for the name is on until the user ends it; after a restart of the phone it is offered again. */
    var listening: Boolean
        get() = store.getBoolean("listening", false)
        set(value) = store.edit { putBoolean("listening", value) }

    /** The page's theme the last time, so the app opens in the same colours; null before the page said. */
    var dark: Boolean?
        get() = if (store.contains("dark")) store.getBoolean("dark", false) else null
        set(value) = store.edit { if (value == null) remove("dark") else putBoolean("dark", value) }

    /** The question about the battery is asked once. */
    var askedAboutBattery: Boolean
        get() = store.getBoolean("asked_battery", false)
        set(value) = store.edit { putBoolean("asked_battery", value) }

    fun forgetEverything() = store.edit { clear() }
}
