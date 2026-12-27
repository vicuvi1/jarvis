package app.jarvis.phone

import android.annotation.SuppressLint
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.Network
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import app.jarvis.phone.logic.FromPc
import app.jarvis.phone.logic.Happened
import app.jarvis.phone.logic.NOT_PAIRED
import app.jarvis.phone.logic.Phase
import app.jarvis.phone.logic.Session
import app.jarvis.phone.logic.ToPage
import app.jarvis.phone.logic.after
import app.jarvis.phone.logic.waitBeforeTry
import org.webrtc.PeerConnectionFactory
import org.webrtc.audio.JavaAudioDeviceModule
import kotlin.math.sqrt
import kotlin.random.Random

private const val LEVEL_EVERY = 8 // pieces of 10 ms of sound: the ring on the page moves twelve times a second

/**
 * Keeps the live line to the PC while the screen is off or another app is open: Android lets an app use
 * the microphone in the background only as a "foreground service" with a notification that stays. The
 * notification says what Jarvis is doing and has the button that ends it.
 *
 * The page asks for a line (Bridge.kt): to listen for the name, or for a call. Listening for the name
 * goes on, through lost networks, a sleeping PC and phone calls, until the user ends it.
 */
class LineService : Service() {

    companion object {
        const val STOP = "app.jarvis.phone.STOP"

        /** The service while it runs, for the app's own window. */
        var now: LineService? = null
            private set

        /** The window's ear for what the page should hear (JSON from ToPage); null while it is closed. */
        var toPage: ((String) -> Unit)? = null

        /** The window is on the screen, so the ring on the page may follow the voice. */
        @Volatile
        var showLevel = false

        private var wanted: Wanted? = null

        /** Only while the app is in front: Android's rule for starting the microphone. */
        fun start(context: Context, origin: String, token: String, byName: Boolean, n: Int = 0) {
            wanted = Wanted(origin, token, byName, n)
            context.startForegroundService(Intent(context, LineService::class.java))
        }
    }

    private class Wanted(val origin: String, val token: String, val byName: Boolean, val n: Int)

    var session: Session? = null
        private set
    private val main = Handler(Looper.getMainLooper())
    private lateinit var notices: Notices
    private lateinit var kept: Kept
    private lateinit var sounds: AudioManager
    private lateinit var networks: ConnectivityManager
    private lateinit var awake: PowerManager.WakeLock
    private var factory: PeerConnectionFactory? = null
    private var device: JavaAudioDeviceModule? = null
    private var asked: Wanted? = null
    private var line: Line? = null
    private var tries = 0
    private var quieter: AudioFocusRequest? = null
    private var pieces = 0
    private val callAgain = Runnable { call() }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        now = this
        notices = Notices(this)
        kept = Kept(this)
        sounds = getSystemService(AudioManager::class.java)
        networks = getSystemService(ConnectivityManager::class.java)
        awake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "jarvis:line")
        awake.setReferenceCounted(false)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val want = wanted
        wanted = null
        when {
            intent?.action == STOP -> end(byUser = true)
            want == null -> if (session == null) stopSelf() // Android started it again by itself: without the app in front it may not listen
            else -> begin(want)
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        end()
        device?.release()
        factory?.dispose()
        if (now === this) now = null
        super.onDestroy()
    }

    /** The app was swiped away: listening for the name goes on, a call ends. */
    override fun onTaskRemoved(rootIntent: Intent?) {
        if (session?.byName != true) end()
    }

    private fun begin(want: Wanted) {
        if (session != null) unhook()
        asked = want
        tries = 0
        val first = Session(want.byName)
        session = first
        try {
            startForeground(LISTENING_NOTICE, notices.listening(first), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        } catch (_: RuntimeException) { // Android says no: the app isn't in front, or has no microphone permission
            session = null
            asked = null
            toPage?.invoke(ToPage.notOpened(0, getString(R.string.open_first), want.n))
            return stopSelf()
        }
        notices.dropOffer()
        if (want.byName) {
            kept.listening = true
            toPage?.invoke(ToPage.opened(want.n))
        }
        sounds.addOnModeChangedListener(mainExecutor, phoneCalls)
        networks.registerDefaultNetworkCallback(network)
        if (sounds.mode == AudioManager.MODE_NORMAL) call() else took(Happened.PhoneCallBegan)
        show()
    }

    /** Tells the page again where the line is: it was closed and is open again. */
    fun tellPage() {
        val current = session ?: return
        toPage?.invoke(ToPage.state(current.stateForPage, current.words))
    }

    fun quiet() = line?.quiet()

    /** byUser: not ended by the page (the notification's button, the PC's no), so the page has to hear of it. */
    fun end(byUser: Boolean = false) {
        val current = session ?: return stopSelf()
        session = null
        unhook()
        if (current.byName) kept.listening = false
        if (byUser) toPage?.invoke(ToPage.ended())
        asked = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun unhook() {
        endLine()
        main.removeCallbacks(callAgain)
        sounds.removeOnModeChangedListener(phoneCalls)
        networks.unregisterNetworkCallback(network)
    }

    @SuppressLint("WakelockTimeout") // listening has no end of its own: endLine() lets go
    private fun call() {
        val want = asked ?: return
        main.removeCallbacks(callAgain)
        endLine()
        if (!awake.isHeld) awake.acquire()
        line = Line(webrtc(), want.origin, want.token, want.byName, object : Line.Events {
            override fun joined() {
                tries = 0
                took(Happened.Joined)
            }

            override fun said(message: FromPc) = when (message) {
                is FromPc.State -> took(Happened.PcSaid(message.name))
                is FromPc.Heard -> toPage?.invoke(ToPage.heard(message.text, message.requestId)) ?: Unit
            }

            override fun lost(status: Int, problem: String) = lineLost(status, problem)
        }).also { it.open() }
    }

    private fun lineLost(status: Int, problem: String) {
        val before = session ?: return
        line = null
        took(Happened.Dropped(status, problem))
        if (session?.phase == Phase.OVER) {
            if (status == NOT_PAIRED) toPage?.invoke(ToPage.unpaired()) // the PC has forgotten this phone
            else if (!before.joinedOnce) toPage?.invoke(ToPage.notOpened(status, problem, asked?.n ?: 0))
            else if (problem.isNotEmpty()) toPage?.invoke(ToPage.toast(problem, bad = true))
            return end(byUser = before.joinedOnce)
        }
        main.postDelayed(callAgain, waitBeforeTry(tries, Random.nextDouble()))
        tries += 1
    }

    /** The session after what happened, shown in the notification and on the page. */
    private fun took(event: Happened) {
        val before = session ?: return
        val after = before.after(event)
        session = after
        if (after.phase == Phase.ON && !before.joinedOnce && !after.byName) toPage?.invoke(ToPage.opened(asked?.n ?: 0))
        if (after.phase == Phase.PAUSED) {
            main.removeCallbacks(callAgain)
            endLine()
        }
        if (after.phase == Phase.OVER || after == before) return
        show()
    }

    private fun show() {
        val current = session ?: return
        notices.show(current)
        tellPage()
        quieten(current.speaking)
        if (!current.awake && awake.isHeld) awake.release()
    }

    private fun endLine() {
        line?.close()
        line = null
        quieten(false)
        if (awake.isHeld) awake.release()
    }

    /** A phone call, or a call in another app, needs the microphone: the line rests until it is over. */
    private val phoneCalls = AudioManager.OnModeChangedListener { mode ->
        if (mode != AudioManager.MODE_NORMAL) took(Happened.PhoneCallBegan)
        else if (session?.phase == Phase.PAUSED) {
            took(Happened.PhoneCallEnded)
            tries = 0
            call()
        }
    }

    /** Another network (Wi-Fi to mobile data, Tailscale back on): call at once instead of waiting. */
    private val network = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(found: Network) {
            main.post {
                if (session?.phase != Phase.CALLING_BACK) return@post
                tries = 0
                call()
            }
        }
    }

    /** Music gets quieter while Jarvis speaks, and comes back after. */
    private fun quieten(others: Boolean) {
        if (others == (quieter != null)) return
        if (!others) {
            quieter?.let { sounds.abandonAudioFocusRequest(it) }
            quieter = null
            return
        }
        quieter = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(voice()).build()
            .also { sounds.requestAudioFocus(it) }
    }

    /** Jarvis's voice plays like music does: on the loudspeaker, or in the headphones when there are some. */
    private fun voice(): AudioAttributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()

    /**
     * WebRTC, made once. It takes Jarvis's own voice out of what the microphone hears (echo cancelling)
     * and noise too, in software: the phone's own filters only work in its call mode, which would make
     * music sound like a phone call for as long as Jarvis listens.
     */
    private fun webrtc(): PeerConnectionFactory {
        factory?.let { return it }
        PeerConnectionFactory.initialize(PeerConnectionFactory.InitializationOptions.builder(applicationContext).createInitializationOptions())
        val sound = JavaAudioDeviceModule.builder(applicationContext)
            .setUseHardwareAcousticEchoCanceler(false)
            .setUseHardwareNoiseSuppressor(false)
            .setAudioAttributes(voice())
            .setSamplesReadyCallback { samples -> if (showLevel) heard(samples.data) }
            .createAudioDeviceModule()
        device = sound
        return PeerConnectionFactory.builder().setAudioDeviceModule(sound).createPeerConnectionFactory().also { factory = it }
    }

    /** How loud the microphone is (0 to 1), for the ring on the page. Runs on WebRTC's sound thread. */
    private fun heard(sound: ByteArray) {
        pieces = (pieces + 1) % LEVEL_EVERY
        if (pieces != 0 || sound.size < 2) return
        var sum = 0.0
        for (at in 0 until sound.size - 1 step 2) {
            val sample = (sound[at + 1].toInt() shl 8) or (sound[at].toInt() and 0xff)
            sum += sample.toDouble() * sample
        }
        val loud = sqrt(sum / (sound.size / 2)) / Short.MAX_VALUE
        main.post { toPage?.invoke(ToPage.level(loud)) }
    }
}
