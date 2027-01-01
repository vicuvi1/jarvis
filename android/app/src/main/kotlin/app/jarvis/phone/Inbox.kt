package app.jarvis.phone

import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import app.jarvis.phone.logic.FromInbox
import app.jarvis.phone.logic.readInbox
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import kotlin.concurrent.thread

private const val CONNECT_MS = 15000
private const val DECLINE_TRIES = 4
private const val DECLINE_AGAIN_MS = 1500L
const val SILENCE_MS = 10 * 60000 // the PC says something every four minutes (APP_BEAT_SECS in server.py)

/**
 * One quiet connection to the PC on which calls and notes arrive while the app is closed (GET
 * /api/app/events). Used once: after it is over make a new one. Both functions are called on the main thread.
 * since: the newest note this phone has seen; the PC first sends those it missed.
 */
class Inbox(private val origin: String, private val token: String, private val since: Long,
            private val got: (FromInbox) -> Unit, private val over: (status: Int) -> Unit) {
    private val main = Handler(Looper.getMainLooper())

    @Volatile private var line: HttpURLConnection? = null
    @Volatile private var closed = false
    @Volatile var heardAt = SystemClock.elapsedRealtime()
        private set

    fun open() {
        thread(name = "jarvis-inbox") {
            var status = 0
            try {
                val ours = request(origin, token, "/api/app/events?since=$since").also { line = it }
                ours.readTimeout = SILENCE_MS
                status = ours.responseCode
                if (status == HttpURLConnection.HTTP_OK) ours.inputStream.bufferedReader().forEachLine(::take)
            } catch (_: IOException) { // no network, a sleeping PC, or it ended in the middle
            } finally {
                line?.disconnect()
            }
            main.post { if (!closed) over(status) }
        }
    }

    private fun take(text: String) {
        heardAt = SystemClock.elapsedRealtime()
        val message = readInbox(text) ?: return
        main.post { if (!closed) got(message) }
    }

    fun close() {
        closed = true
        thread(name = "jarvis-inbox-close") { line?.disconnect() }
    }

    companion object {
        private fun request(origin: String, token: String, path: String) =
            (URI("$origin$path").toURL().openConnection() as HttpURLConnection).apply {
                connectTimeout = CONNECT_MS
                setRequestProperty("Authorization", "Bearer $token")
            }

        /** Tells the PC that the user doesn't take this call. A phone that just woke up may have no network yet. */
        fun decline(origin: String, token: String, ring: String) {
            thread(name = "jarvis-decline") {
                repeat(DECLINE_TRIES) {
                    if (declined(origin, token, ring)) return@thread
                    Thread.sleep(DECLINE_AGAIN_MS)
                }
            }
        }

        private fun declined(origin: String, token: String, ring: String): Boolean = try {
            request(origin, token, "/api/ring/decline").run {
                readTimeout = CONNECT_MS
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
                outputStream.use { it.write(JSONObject().put("id", ring).toString().toByteArray()) }
                responseCode
                disconnect()
                true
            }
        } catch (_: IOException) {
            false
        }
    }
}
