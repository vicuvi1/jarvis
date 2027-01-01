package app.jarvis.phone

import android.app.AlarmManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import app.jarvis.phone.logic.FromInbox
import app.jarvis.phone.logic.NOT_PAIRED
import app.jarvis.phone.logic.waitBeforeTry
import kotlin.random.Random

private const val LOOK_EVERY_MS = 15 * 60000L
private const val STEADY_MS = 60000L // a connection that held this long was a good one: the next wait is short again
private const val A_MOMENT_MS = 10000L
private const val PAGE_MS = 1500L // how long the open page has to say that it rings itself
private const val LOOK_MS = 700L // Android shows a call within half a second
private const val LOOKS = 4

/**
 * Jarvis can call this phone, and its notes arrive, while the app is closed. A browser has its maker's push
 * service for that; an app would need Google's, which would read along. So this service keeps a connection of
 * its own to the PC, like the app ntfy does, and Android wants a notification that stays for it.
 *
 * It starts with the page (Bridge.kt, "ring"), after a restart of the phone and after an update. Android may
 * put the phone to sleep: a word from the PC wakes it, and every quarter of an hour it looks whether the
 * connection still lives.
 *
 * While the page is on the screen it rings itself. This service rings unless the page says so: a page can look
 * open and still be behind the lock already, and then nobody would ring.
 */
class RingService : Service() {

    companion object {
        const val LOOK = "app.jarvis.phone.LOOK"
        private const val DECLINE = "app.jarvis.phone.DECLINE"

        /** The call this service rings for now; null when it doesn't. */
        var ringing: FromInbox.Ring? = null
            private set

        /** The screen of the incoming call, which closes when it stops ringing. */
        var onSilence: (() -> Unit)? = null

        /** Lets the app's window show over the lock screen: needed before it is opened there, or Android keeps it behind. */
        var overTheLock: (() -> Unit)? = null

        /** Whether the page is on the screen and will probably ring itself (ring.js); null without a window. */
        var pageIsOpen: (() -> Boolean)? = null

        private var now: RingService? = null

        /** Android refuses this from the background, except after a restart, an update, or without battery limits. */
        fun start(context: Context) {
            try {
                context.startForegroundService(Intent(context, RingService::class.java))
            } catch (_: IllegalStateException) { // the next time the app opens
            }
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, RingService::class.java))
        }

        /** Every quarter of an hour BootReceiver looks whether this still runs, and sets the next look: also
         *  when Android closed it or doesn't let it start just now. */
        fun lookAgainLater(context: Context) {
            val look = PendingIntent.getBroadcast(context, 0, Intent(context, BootReceiver::class.java).setAction(LOOK), PendingIntent.FLAG_IMMUTABLE)
            context.getSystemService(AlarmManager::class.java)
                .setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, SystemClock.elapsedRealtime() + LOOK_EVERY_MS, look)
        }

        fun declineIntent(context: Context): Intent = Intent(context, RingService::class.java).setAction(DECLINE)

        /** The user answered, here or in the page: quiet at once, before the PC says so. */
        fun silence() = now?.stopRinging()

        /** The page rings for this call; "" when it no longer does. */
        fun pageRings(id: String) = now?.byPage(id)
    }

    private val main = Handler(Looper.getMainLooper())
    private lateinit var kept: Kept
    private lateinit var notices: Notices
    private lateinit var awake: PowerManager.WakeLock
    private var token = ""
    private var inbox: Inbox? = null
    private var openedAt = 0L
    private var tries = 0
    private var network: Network? = null
    private var call: FromInbox.Ring? = null // Jarvis calls now: this service or the page rings for it
    private var rungByPage = ""
    private var done = "" // the call that is over or taken: its ring may still arrive once more
    private var looks = 0
    private val ringNow = Runnable { ringHere() }
    private val look = Runnable { lookWhetherItShows() }
    private val again = Runnable { connect() }
    private val late = Runnable { stopRinging() }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        now = this
        kept = Kept(this)
        notices = Notices(this)
        awake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "jarvis:ring")
        awake.setReferenceCounted(false)
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(networks)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            startForeground(WAITING_NOTICE, notices.waiting(), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } catch (_: RuntimeException) { // Android started it again by itself and doesn't allow it now
            stopSelf()
            return START_NOT_STICKY
        }
        val before = token
        token = kept.token
        if (token.isEmpty() || kept.address.isEmpty()) {
            stopSelf()
            return START_NOT_STICKY
        }
        when {
            intent?.action == DECLINE -> ringing?.let {
                Inbox.decline(kept.address, token, it.id)
                stopRinging()
            }
            inbox == null || token != before || SystemClock.elapsedRealtime() - (inbox?.heardAt ?: 0) > SILENCE_MS -> connect()
        }
        lookAgainLater(this)
        return START_STICKY
    }

    override fun onDestroy() {
        now = null
        main.removeCallbacksAndMessages(null)
        getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(networks)
        inbox?.close()
        stopRinging()
        if (awake.isHeld) awake.release()
        super.onDestroy()
    }

    private fun connect() {
        Log.i("JarvisRing", "connect, before: ${inbox != null}")
        main.removeCallbacks(again)
        inbox?.close()
        openedAt = SystemClock.elapsedRealtime()
        awake.acquire(A_MOMENT_MS)
        inbox = Inbox(kept.address, token, kept.lastNote, ::got, ::lost).also { it.open() }
    }

    private fun lost(status: Int) {
        Log.i("JarvisRing", "lost $status")
        inbox = null
        if (status == NOT_PAIRED) { // the PC has forgotten this phone
            kept.token = ""
            return stopSelf()
        }
        if (SystemClock.elapsedRealtime() - openedAt > STEADY_MS) tries = 0
        main.postDelayed(again, waitBeforeTry(tries, Random.nextDouble()))
        tries += 1
    }

    private fun got(message: FromInbox) {
        Log.i("JarvisRing", "got ${message::class.simpleName}")
        awake.acquire(A_MOMENT_MS)
        when (message) {
            is FromInbox.Ring -> ring(message)
            is FromInbox.Over -> if (message.id == call?.id) stopRinging()
            is FromInbox.Notice -> {
                notices.note(message)
                if (message.id > 0) kept.lastNote = message.id
            }
            is FromInbox.Seen -> kept.lastNote = message.id
            FromInbox.Unpaired -> {
                kept.token = ""
                stopSelf()
            }
        }
    }

    private fun ring(calls: FromInbox.Ring) {
        Log.i("JarvisRing", "ring, known ${calls.id == call?.id || calls.id == done}, by page ${rungByPage == calls.id}, page open ${pageIsOpen?.invoke()}")
        if (calls.id == call?.id || calls.id == done) return
        call = calls
        awake.acquire(calls.secs * 1000L)
        main.removeCallbacks(late)
        main.postDelayed(late, calls.secs * 1000L) // the PC says when it is over; without a network it never does
        when {
            rungByPage == calls.id -> Unit
            pageIsOpen?.invoke() == true -> main.postDelayed(ringNow, PAGE_MS)
            else -> ringHere()
        }
    }

    private fun ringHere() {
        Log.i("JarvisRing", "ring here, call ${call != null}, ringing ${ringing != null}")
        main.removeCallbacks(ringNow)
        val calls = call?.takeIf { it.id != ringing?.id } ?: return
        ringing = calls
        looks = 0
        notices.ring(calls)
        main.postDelayed(look, LOOK_MS)
    }

    /**
     * Android can throw a call away without a word: the first one after an install, an update or another theme
     * ("Cannot fix notification" in its log, a mistake in Android's own look of a call). So the app looks whether
     * the call is there, and shows it again: once more as a call, then as an ordinary notification.
     */
    private fun lookWhetherItShows() {
        val calls = ringing ?: return
        Log.i("JarvisRing", "look $looks: shown ${notices.rings()}")
        if (notices.rings() || looks == LOOKS) return
        looks += 1
        notices.ring(calls, plainly = looks > 1)
        main.postDelayed(look, LOOK_MS)
    }

    private fun byPage(id: String) {
        Log.i("JarvisRing", "by page ${id.isNotEmpty()}")
        rungByPage = id
        if (id.isEmpty()) return ringHere()
        main.removeCallbacks(ringNow)
        if (ringing?.id == id) quiet()
    }

    private fun stopRinging() {
        Log.i("JarvisRing", "stop ringing", Throwable())
        main.removeCallbacks(late)
        main.removeCallbacks(ringNow)
        done = call?.id ?: done
        call = null
        quiet()
    }

    private fun quiet() {
        main.removeCallbacks(look)
        ringing = null
        notices.silence()
        onSilence?.invoke()
    }

    /** Another network: the old connection is dead, though nobody says so. */
    private val networks = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(found: Network) {
            Log.i("JarvisRing", "network $found, before $network")
            main.post {
                val changed = network != null && network != found
                network = found
                if (token.isNotEmpty() && (changed || inbox == null)) {
                    tries = 0
                    connect()
                }
            }
        }
    }
}
