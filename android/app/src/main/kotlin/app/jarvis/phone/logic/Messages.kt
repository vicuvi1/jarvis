package app.jarvis.phone.logic

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/*
 * The messages between the page and the app (the page's side: plugins/companion/web/in-app.js), and the
 * ones the PC sends over the live line (voice/live_call.py). All are JSON. Whatever doesn't fit exactly
 * is dropped: null.
 */

/** Questions of the page that came after 0.9.8: "session" (where the service is), "settings" (Android's page for
 *  this app) and "ring" (wait for Jarvis's calls and notes). */
val CAN = listOf("session", "settings", "ring")

/** What the page asks of the app. */
sealed interface FromPage {
    data class Look(val dark: Boolean) : FromPage
    data class Microphone(val byName: Boolean) : FromPage
    data object Listens : FromPage
    /** n: the page's number for this "open"; the answer carries it, so a late one is never taken for the newest. */
    data class Open(val byName: Boolean, val token: String, val n: Int = 0) : FromPage
    /** Wait for calls and notes, or stop that. ask: with Android's question when notifications aren't allowed. */
    data class Ring(val on: Boolean, val ask: Boolean, val token: String) : FromPage
    /** The page rings for this call of Jarvis itself; "" when it went behind another app or the lock and no longer does. */
    data class Rings(val id: String) : FromPage
    /** A call that Jarvis began is over: the app needn't stay over the lock screen. */
    data object Done : FromPage
    data object Session : FromPage
    data object AppSettings : FromPage
    data object Quiet : FromPage
    data object Close : FromPage
    data object Forget : FromPage
    data object Tailscale : FromPage
    data object Version : FromPage
    data object Update : FromPage
    data class Save(val id: String, val name: String, val token: String) : FromPage
}

private val TOKEN = Regex("^[A-Za-z0-9_-]{20,200}$") // it goes into a header: nothing else may be in it
private val FILE_ID = Regex("^[0-9a-f]{16}$")
private const val LONGEST = 100_000

fun readFromPage(text: String): FromPage? {
    if (text.length > LONGEST) return null
    return try {
        val message = JSONObject(text)
        when (message.getString("do")) {
            "look" -> FromPage.Look(message.getBoolean("dark"))
            "microphone" -> FromPage.Microphone(message.optBoolean("byName"))
            "listens" -> FromPage.Listens
            "open" -> FromPage.Open(message.optBoolean("byName"), token(message), message.optInt("n").coerceAtLeast(0))
            "ring" -> FromPage.Ring(message.getBoolean("on"), message.optBoolean("ask"), token(message))
            "rings" -> FromPage.Rings(message.getString("id").let { if (it.isEmpty()) it else ringId(message) })
            "done" -> FromPage.Done
            "session" -> FromPage.Session
            "settings" -> FromPage.AppSettings
            "quiet" -> FromPage.Quiet
            "close" -> FromPage.Close
            "forget" -> FromPage.Forget
            "tailscale" -> FromPage.Tailscale
            "version" -> FromPage.Version
            "update" -> FromPage.Update
            "save" -> FromPage.Save(fileId(message), fileName(message.getString("name")), token(message))
            else -> null
        }
    } catch (_: JSONException) {
        null
    }
}

private fun token(message: JSONObject): String =
    message.getString("token").takeIf { TOKEN.matches(it) } ?: throw JSONException("no token")

private fun fileId(message: JSONObject): String =
    message.getString("id").takeIf { FILE_ID.matches(it) } ?: throw JSONException("no file")

/** Only the name itself: never a folder, and nothing Android can't write. */
fun fileName(name: String): String {
    val plain = name.substringAfterLast('/').substringAfterLast('\\').filter { it >= ' ' && it !in "<>:\"|?*" }.trim().trim('.')
    return plain.take(120).ifEmpty { "file" }
}

/** What the PC says over the line. */
sealed interface FromPc {
    data class State(val name: String) : FromPc
    data class Heard(val text: String, val requestId: String) : FromPc
}

val PC_STATES = setOf("waiting", "listening", "hearing", "thinking", "speaking")

fun readFromPc(text: String): FromPc? {
    if (text.length > LONGEST) return null
    return try {
        val message = JSONObject(text)
        when (message.getString("type")) {
            "state" -> message.getString("state").takeIf { it in PC_STATES }?.let { FromPc.State(it) }
            "heard" -> FromPc.Heard(message.getString("text"), message.getString("request_id"))
            else -> null
        }
    } catch (_: JSONException) {
        null
    }
}

/** What the PC sends to the closed app (plugins/companion/server.py, events). */
sealed interface FromInbox {
    /** Jarvis calls. secs: how long it still rings. */
    data class Ring(val id: String, val words: String, val secs: Int) : FromInbox
    data class Over(val id: String) : FromInbox
    /** tag: a newer one with the same tag takes its place. id: the PC's number for it, higher than those before; 0 from an older PC. */
    data class Notice(val title: String, val body: String, val tab: String, val tag: String, val id: Long = 0) : FromInbox
    /** This phone has now heard of everything up to this note. */
    data class Seen(val id: Long) : FromInbox
    data object Unpaired : FromInbox
}

private val RING_ID = Regex("^[A-Za-z0-9_-]{16,64}$")
private val TAB = Regex("^[a-z]{1,20}$")
private const val LONGEST_RING_SECS = 120

/** One line of the event stream; null for the "still here" lines and for what doesn't fit. */
fun readInbox(line: String): FromInbox? {
    if (!line.startsWith("data: ") || line.length > LONGEST) return null
    return try {
        val message = JSONObject(line.removePrefix("data: "))
        when (message.getString("type")) {
            "ring" -> FromInbox.Ring(ringId(message), message.optString("words").take(600),
                message.optInt("secs", 30).coerceIn(1, LONGEST_RING_SECS))
            "ring_over" -> FromInbox.Over(ringId(message))
            "notice" -> FromInbox.Notice(message.getString("title").take(100), message.getString("body").take(1000),
                message.optString("tab").takeIf { TAB.matches(it) } ?: "home", message.optString("tag").take(40), message.optLong("id"))
            "seen" -> FromInbox.Seen(message.getLong("id"))
            "bye" -> FromInbox.Unpaired
            else -> null
        }
    } catch (_: JSONException) {
        null
    }
}

private fun ringId(message: JSONObject): String =
    message.getString("id").takeIf { RING_ID.matches(it) } ?: throw JSONException("no ring")

/** A ring's id as it comes back from a notification, or null. */
fun goodRing(id: String?): String? = id?.takeIf { RING_ID.matches(it) }

/** What the app tells the page. */
object ToPage {
    fun rings(on: Boolean) = json("ring", "on" to on)

    /** "Answer" on the phone's own call screen: the page takes the call (ring.js). */
    fun answer(ring: String) = json("answer", "id" to ring)

    fun insets(top: Int, right: Int, bottom: Int, left: Int) =
        json("insets", "top" to top, "right" to right, "bottom" to bottom, "left" to left)

    fun microphone(ok: Boolean) = json("microphone", "ok" to ok)

    fun listens(on: Boolean) = json("listens", "on" to on)

    fun opened(n: Int = 0) = json("open", "ok" to true, "n" to n)

    fun notOpened(status: Int, error: String, n: Int = 0) =
        json("open", "ok" to false, "status" to status, "error" to error, "n" to n)

    /** Where the service really is, for a page that comes back: on false when nothing listens and no call runs. */
    fun session(now: Session?) = if (now == null) json("session", "on" to false)
    else json("session", "on" to true, "byName" to now.byName, "state" to now.stateForPage, "words" to now.words)

    fun state(name: String, words: String) = json("state", "state" to name, "words" to words)

    fun heard(text: String, requestId: String) = json("heard", "text" to text, "request_id" to requestId)

    fun level(loud: Double) = json("level", "level" to loud)

    fun ended() = json("ended")

    fun unpaired() = json("unpaired")

    /** can: what the page may ask of this app that an older one would not understand (CAN). */
    fun version(name: String) = json("version", "version" to name, "can" to JSONArray(CAN))

    /** How far the app's own update is. over: it ended without one; problem: why, "" when the user said no. */
    fun update(percent: Int, over: Boolean = false, problem: String = "") =
        json("update", "percent" to percent, "over" to over, "problem" to problem)

    fun toast(text: String, bad: Boolean = false) = json("toast", "text" to text, "bad" to bad)

    private fun json(type: String, vararg fields: Pair<String, Any>): String {
        val message = JSONObject().put("type", type)
        for ((name, value) in fields) message.put(name, value)
        return message.toString()
    }
}

/** The offer for a live line, as POST /api/call/offer wants it. */
fun offerBody(sdp: String, byName: Boolean): String =
    JSONObject().put("type", "offer").put("sdp", sdp).put("by_name", byName).toString()

/** The PC's answer to the offer: its side of the line, or null. */
fun readAnswer(text: String): String? = try {
    val answer = JSONObject(text)
    answer.getString("sdp").takeIf { answer.getString("type") == "answer" && it.isNotEmpty() }
} catch (_: JSONException) {
    null
}

/** The sentence the PC gives with a refusal ({"error": "..."}), or "". */
fun readProblem(text: String): String = try {
    JSONObject(text).optString("error").take(200)
} catch (_: JSONException) {
    ""
}
