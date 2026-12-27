package app.jarvis.phone.logic

/**
 * How long to wait before each new call after the line dropped. The first ones are the page's own
 * (CALL_BACK_MS in call.js); a PC that sleeps all night is then asked only twice a minute, for the battery.
 */
private val WAITS_MS = longArrayOf(300, 1000, 2000, 4000, 8000, 15000, 30000)
private const val SPREAD = 0.2 // of the wait, so many phones (or one after a network change) don't all call in the same instant

/**
 * chance: a number from 0 to 1 (Random.nextDouble()); 0.5 is the plain wait. The wait is never longer
 * than a fifth more and never shorter than a fifth less.
 */
fun waitBeforeTry(tries: Int, chance: Double = 0.5): Long {
    val plain = WAITS_MS[tries.coerceIn(0, WAITS_MS.lastIndex)]
    return (plain * (1 + SPREAD * (chance.coerceIn(0.0, 1.0) * 2 - 1))).toLong()
}
