package app.jarvis.phone

import android.os.Handler
import android.os.Looper
import app.jarvis.phone.logic.FromPc
import app.jarvis.phone.logic.offerBody
import app.jarvis.phone.logic.readAnswer
import app.jarvis.phone.logic.readFromPc
import app.jarvis.phone.logic.readProblem
import org.webrtc.AudioSource
import org.webrtc.AudioTrack
import org.webrtc.DataChannel
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.PeerConnection
import org.webrtc.PeerConnection.PeerConnectionState
import org.webrtc.PeerConnectionFactory
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.nio.ByteBuffer
import kotlin.concurrent.thread

private const val GATHER_MS = 2000L
private const val LINE_MS = 12000L // the PC may have to load its speech recognition first
private const val SHAKY_MS = 4000L // a line that stopped may come back by itself
private const val ANSWER_MS = 25000

/**
 * One live line to the PC: this phone's microphone there and Jarvis's voice back, at the same time
 * (WebRTC, straight between the two over Tailscale). The same steps as the page's own line
 * (plugins/companion/web/live.js); the PC's side is voice/live_call.py.
 *
 * Everything here happens on the main thread; what WebRTC and the network report on their own threads
 * is handed over first. A line is used once: after lost() or close() make a new one.
 */
class Line(private val factory: PeerConnectionFactory, private val origin: String, private val token: String,
           private val byName: Boolean, private val on: Events) {

    interface Events {
        fun joined()
        fun said(message: FromPc)
        /** status: the PC's HTTP answer to the offer, 0 when there was none. */
        fun lost(status: Int, problem: String)
    }

    private val main = Handler(Looper.getMainLooper())
    private var over = false
    private var offered = false
    private var joined = false
    private var connection: PeerConnection? = null
    private var messages: DataChannel? = null
    private var microphone: AudioSource? = null
    private var sound: AudioTrack? = null

    fun open() {
        val settings = PeerConnection.RTCConfiguration(emptyList()).apply {
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
        }
        val made = factory.createPeerConnection(settings, Watching()) ?: return lost(0, "")
        connection = made
        messages = made.createDataChannel("jarvis", DataChannel.Init()).also { it.registerObserver(Messages(it)) }
        val wanted = MediaConstraints().apply {
            for (name in listOf("googEchoCancellation", "googNoiseSuppression", "googAutoGainControl", "googHighpassFilter")) {
                mandatory.add(MediaConstraints.KeyValuePair(name, "true"))
            }
        }
        microphone = factory.createAudioSource(wanted)
        sound = factory.createAudioTrack("microphone", microphone)
        made.addTrack(sound, listOf("jarvis"))
        made.createOffer(Step { offer ->
            made.setLocalDescription(Step {
                main.postDelayed(::sendOffer, GATHER_MS) // by then the phone knows its own addresses
            }, offer)
        }, MediaConstraints())
    }

    /** A tap while Jarvis speaks: it stops. */
    fun quiet() {
        val channel = messages ?: return
        if (channel.state() != DataChannel.State.OPEN) return
        channel.send(DataChannel.Buffer(ByteBuffer.wrap("""{"type":"quiet"}""".toByteArray()), false))
    }

    fun close() {
        if (over) return
        over = true
        main.removeCallbacksAndMessages(null)
        messages?.unregisterObserver()
        messages?.dispose()
        connection?.dispose()
        sound?.dispose()
        microphone?.dispose()
        messages = null
        connection = null
        sound = null
        microphone = null
    }

    private fun lost(status: Int, problem: String) {
        if (over) return
        close()
        on.lost(status, problem)
    }

    private fun sendOffer() {
        val offer = connection?.localDescription
        if (over || offered || offer == null) return
        offered = true
        thread(name = "jarvis-offer") {
            val (status, text) = post("$origin/api/call/offer", offerBody(offer.description, byName))
            main.post { takeAnswer(status, text) }
        }
    }

    private fun takeAnswer(status: Int, text: String) {
        if (over) return
        val answer = if (status == HttpURLConnection.HTTP_OK) readAnswer(text) else null
        if (answer == null) return lost(status, readProblem(text))
        connection?.setRemoteDescription(Step {}, SessionDescription(SessionDescription.Type.ANSWER, answer))
        main.postDelayed({ if (!joined) lost(0, "") }, LINE_MS)
    }

    /** status 0: the PC didn't answer at all. */
    private fun post(address: String, body: String): Pair<Int, String> {
        val request = URI(address).toURL().openConnection() as HttpURLConnection
        return try {
            request.requestMethod = "POST"
            request.connectTimeout = ANSWER_MS
            request.readTimeout = ANSWER_MS
            request.doOutput = true
            request.setRequestProperty("Authorization", "Bearer $token")
            request.setRequestProperty("Content-Type", "application/json")
            request.outputStream.use { it.write(body.toByteArray()) }
            val status = request.responseCode
            val stream = if (status < 400) request.inputStream else request.errorStream
            status to (stream?.bufferedReader()?.use { it.readText() } ?: "")
        } catch (_: IOException) {
            0 to ""
        } finally {
            request.disconnect()
        }
    }

    private fun connectionIs(state: PeerConnectionState) {
        if (over) return
        main.removeCallbacks(shaky)
        when (state) {
            PeerConnectionState.CONNECTED -> if (!joined) {
                joined = true
                on.joined()
            }
            PeerConnectionState.FAILED, PeerConnectionState.CLOSED -> lost(0, "")
            PeerConnectionState.DISCONNECTED -> main.postDelayed(shaky, SHAKY_MS)
            else -> Unit
        }
    }

    private val shaky = Runnable { lost(0, "") }

    /** One step of setting the line up; a step that fails ends the line. */
    private inner class Step(private val then: (SessionDescription) -> Unit) : SdpObserver {
        override fun onCreateSuccess(made: SessionDescription) {
            main.post { if (!over) then(made) }
        }

        override fun onSetSuccess() {
            main.post { if (!over) connection?.localDescription?.let(then) }
        }

        override fun onCreateFailure(why: String?) {
            main.post { lost(0, "") }
        }

        override fun onSetFailure(why: String?) {
            main.post { lost(0, "") }
        }
    }

    private inner class Watching : PeerConnection.Observer {
        override fun onConnectionChange(state: PeerConnectionState) {
            main.post { connectionIs(state) }
        }

        override fun onIceGatheringChange(state: PeerConnection.IceGatheringState) {
            if (state == PeerConnection.IceGatheringState.COMPLETE) main.post(::sendOffer)
        }

        override fun onSignalingChange(state: PeerConnection.SignalingState) = Unit
        override fun onIceConnectionChange(state: PeerConnection.IceConnectionState) = Unit
        override fun onIceConnectionReceivingChange(receiving: Boolean) = Unit
        override fun onIceCandidate(candidate: IceCandidate) = Unit
        override fun onIceCandidatesRemoved(candidates: Array<out IceCandidate>) = Unit
        override fun onAddStream(stream: MediaStream) = Unit
        override fun onRemoveStream(stream: MediaStream) = Unit
        override fun onDataChannel(channel: DataChannel) = Unit
        override fun onRenegotiationNeeded() = Unit
    }

    private inner class Messages(private val channel: DataChannel) : DataChannel.Observer {
        override fun onMessage(buffer: DataChannel.Buffer) {
            if (buffer.binary) return
            val bytes = ByteArray(buffer.data.remaining())
            buffer.data.get(bytes)
            val message = readFromPc(String(bytes)) ?: return
            main.post { if (!over) on.said(message) }
        }

        override fun onStateChange() {
            val closed = channel.state() == DataChannel.State.CLOSED
            if (closed) main.post { if (joined) lost(0, "") }
        }

        override fun onBufferedAmountChange(before: Long) = Unit
    }
}
