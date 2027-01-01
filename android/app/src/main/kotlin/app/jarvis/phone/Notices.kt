package app.jarvis.phone

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Person
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import app.jarvis.phone.logic.FromInbox
import app.jarvis.phone.logic.Session

const val LISTENING_NOTICE = 1
const val AGAIN_NOTICE = 2
const val WAITING_NOTICE = 3
private const val RING_NOTICE = 4
private const val NOTE = "note" // each note stays until it is read; one with a tag takes the place of the one before
private const val LISTENING_CHANNEL = "listening"
private const val AGAIN_CHANNEL = "again"
private const val WAITING_CHANNEL = "waiting"
private const val CALLS_CHANNEL = "calls"
private const val NOTES_CHANNEL = "notes"
private val BUZZ = longArrayOf(0, 700, 400, 700, 1400)

/**
 * The app's notifications: the two that stay (while Jarvis listens, and while it waits for calls), Jarvis's
 * calls and notes, and the offer after a restart or an update.
 */
class Notices(private val context: Context) {
    private val manager = context.getSystemService(NotificationManager::class.java)

    init {
        manager.createNotificationChannel(NotificationChannel(LISTENING_CHANNEL, context.getString(R.string.channel_listening),
            NotificationManager.IMPORTANCE_LOW).apply { setShowBadge(false) })
        manager.createNotificationChannel(NotificationChannel(AGAIN_CHANNEL, context.getString(R.string.channel_again),
            NotificationManager.IMPORTANCE_DEFAULT))
        manager.createNotificationChannel(NotificationChannel(WAITING_CHANNEL, context.getString(R.string.channel_waiting),
            NotificationManager.IMPORTANCE_LOW).apply { setShowBadge(false) })
        manager.createNotificationChannel(NotificationChannel(NOTES_CHANNEL, context.getString(R.string.channel_notes),
            NotificationManager.IMPORTANCE_HIGH))
        manager.createNotificationChannel(NotificationChannel(CALLS_CHANNEL, context.getString(R.string.channel_calls),
            NotificationManager.IMPORTANCE_HIGH).apply {
            setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE), AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            enableVibration(true)
            vibrationPattern = BUZZ
        })
    }

    /** Stays while Jarvis may call this phone: Android's price for a connection that isn't cut off. */
    fun waiting(): Notification = plain(WAITING_CHANNEL, context.getString(R.string.waiting_title), context.getString(R.string.waiting_text))
        .setContentIntent(openApp())
        .setOngoing(true)
        .setCategory(Notification.CATEGORY_SERVICE)
        .build()

    /**
     * Jarvis calls: the phone's ringtone until it is answered or over, with the call's own two buttons. `plainly`
     * shows the same without Android's own look of a call.
     */
    fun ring(call: FromInbox.Ring, plainly: Boolean = false) {
        val screen = PendingIntent.getActivity(context, 1,
            Intent(context, RingActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)
        val answer = PendingIntent.getActivity(context, 2, MainActivity.answerIntent(context, call.id),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val decline = PendingIntent.getService(context, 3, RingService.declineIntent(context), PendingIntent.FLAG_IMMUTABLE)
        val calling = context.getString(R.string.calling)
        val shown = plain(CALLS_CHANNEL, calling, call.words.ifEmpty { calling })
            .setContentIntent(screen)
            .setFullScreenIntent(screen, true)
            .setCategory(Notification.CATEGORY_CALL)
            .setOngoing(true)
            .setTimeoutAfter(call.secs * 1000L)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setPublicVersion(plain(CALLS_CHANNEL, calling, "").build())
        if (plainly) {
            shown.addAction(Notification.Action.Builder(null, context.getString(R.string.decline), decline).build())
                .addAction(Notification.Action.Builder(null, context.getString(R.string.answer), answer).build())
        } else {
            val jarvis = Person.Builder().setName(context.getString(R.string.app_name)).setImportant(true).build()
            shown.setStyle(Notification.CallStyle.forIncomingCall(jarvis, decline, answer))
        }
        val ringing = shown.build()
        ringing.flags = ringing.flags or Notification.FLAG_INSISTENT // the ringtone again and again
        manager.notify(RING_NOTICE, ringing)
    }

    fun silence() = manager.cancel(RING_NOTICE)

    /** Whether Android really shows the ringing call. */
    fun rings() = manager.activeNotifications.any { it.id == RING_NOTICE }

    /** A timer, an answer, a finished task. A tap opens the app. */
    fun note(note: FromInbox.Notice) {
        val id = if (note.tag.isEmpty()) (System.currentTimeMillis() % Int.MAX_VALUE).toInt() else 0
        manager.notify("$NOTE ${note.tag}", id, plain(NOTES_CHANNEL, note.title, note.body)
            .setStyle(Notification.BigTextStyle().bigText(note.body))
            .setContentIntent(openApp())
            .setCategory(Notification.CATEGORY_MESSAGE)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setAutoCancel(true)
            .build())
    }

    private fun plain(channel: String, title: String, text: String) = Notification.Builder(context, channel)
        .setSmallIcon(R.drawable.ic_mark_small)
        .setColor(context.getColor(R.color.accent))
        .setContentTitle(title)
        .setContentText(text)

    /** What Jarvis is doing now, in plain words, with the button that ends it. */
    fun listening(session: Session): Notification {
        val stop = PendingIntent.getService(context, 0,
            Intent(context, LineService::class.java).setAction(LineService.STOP), PendingIntent.FLAG_IMMUTABLE)
        return plain(LISTENING_CHANNEL, session.title, session.words)
            .setContentIntent(openApp())
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(Notification.CATEGORY_SERVICE)
            .setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
            .addAction(Notification.Action.Builder(null, session.stopWords, stop).build())
            .build()
    }

    fun show(session: Session) = manager.notify(LISTENING_NOTICE, listening(session))

    /** To open the app again: Android lets neither the app nor the microphone start by itself. */
    fun offer(title: Int, text: Int) {
        if (!manager.areNotificationsEnabled()) return
        manager.notify(AGAIN_NOTICE, plain(AGAIN_CHANNEL, context.getString(title), context.getString(text))
            .setContentIntent(openApp())
            .setAutoCancel(true)
            .build())
    }

    fun dropOffer() = manager.cancel(AGAIN_NOTICE)

    private fun openApp(): PendingIntent = PendingIntent.getActivity(context, 0,
        Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
}
