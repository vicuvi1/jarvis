package app.jarvis.phone.logic

import org.json.JSONException
import org.json.JSONObject

/*
 * The messages between the page and the app (the page's side: plugins/companion/web/in-app.js), and the
 * ones the PC sends over the live line (voice/live_call.py). All are JSON. Whatever doesn't fit exactly
 * is dropped: null.
 */

/** What the page asks of the app. */
sealed interface FromPage {
    data class Look(val dark: Boolean) : FromPage
    data class Microphone(val byName: Boolean) : FromPage
    data object Listens : FromPage
    data class Open(val byName: Boolean, val token: String) : FromPage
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
            "open" -> FromPage.Open(message.optBoolean("byName"), token(message))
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

/** What the app tells the page. */
object ToPage {
    fun insets(top: Int, right: Int, bottom: Int, left: Int) =
        json("insets", "top" to top, "right" to right, "bottom" to bottom, "left" to left)

    fun microphone(ok: Boolean) = json("microphone", "ok" to ok)

    fun listens(on: Boolean) = json("listens", "on" to on)

    fun opened() = json("open", "ok" to true)

    fun notOpened(status: Int, error: String) = json("open", "ok" to false, "status" to status, "error" to error)

    fun state(name: String, words: String) = json("state", "state" to name, "words" to words)

    fun heard(text: String, requestId: String) = json("heard", "text" to text, "request_id" to requestId)

    fun level(loud: Double) = json("level", "level" to loud)

    fun ended() = json("ended")

    fun unpaired() = json("unpaired")

    fun version(name: String) = json("version", "version" to name)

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
