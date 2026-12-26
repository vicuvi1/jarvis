package app.jarvis.phone.logic

/**
 * How long to wait before each new call after the line dropped. The first ones are the page's own
 * (CALL_BACK_MS in call.js); a PC that sleeps all night is then asked only twice a minute, for the battery.
 */
private val WAITS_MS = longArrayOf(300, 1000, 2000, 4000, 8000, 15000, 30000)

fun waitBeforeTry(tries: Int): Long = WAITS_MS[tries.coerceIn(0, WAITS_MS.lastIndex)]
