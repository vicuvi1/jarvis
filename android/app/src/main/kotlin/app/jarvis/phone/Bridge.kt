package app.jarvis.phone

import android.annotation.SuppressLint
import android.net.Uri
import android.webkit.WebView
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import app.jarvis.phone.logic.FromPage
import app.jarvis.phone.logic.readFromPage

/**
 * The only door between the page and the app: window.jarvisApp in the page
 * (plugins/companion/web/in-app.js). Android puts it only into pages of the PC's own address, and every
 * message is checked before anything is done with it (readFromPage).
 */
class Bridge(page: WebView, private val origin: String, private val take: (FromPage) -> Unit) {
    private var answerTo: JavaScriptReplyProxy? = null

    init {
        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            WebViewCompat.addWebMessageListener(page, "jarvisApp", setOf(origin)) { _, message, from, mainFrame, reply ->
                receive(message, from, mainFrame, reply)
            }
        }
    }

    private fun receive(message: WebMessageCompat, from: Uri, mainFrame: Boolean, reply: JavaScriptReplyProxy) {
        if (!mainFrame || from.toString().trimEnd('/') != origin || message.type != WebMessageCompat.TYPE_STRING) return
        val asked = readFromPage(message.data ?: return) ?: return
        answerTo = reply
        take(asked)
    }

    /** JSON from ToPage, to the page that spoke last. Nothing before it has spoken. */
    @SuppressLint("RequiresFeature") // there is only somebody to answer where the listener above exists
    fun tell(json: String) {
        answerTo?.postMessage(json)
    }
}
