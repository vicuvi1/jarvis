package app.jarvis.phone

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import app.jarvis.phone.logic.Session

const val LISTENING_NOTICE = 1
const val AGAIN_NOTICE = 2
private const val LISTENING_CHANNEL = "listening"
private const val AGAIN_CHANNEL = "again"

/** The app's two notifications: the one that stays while Jarvis listens, and the offer after a restart. */
class Notices(private val context: Context) {
    private val manager = context.getSystemService(NotificationManager::class.java)

    init {
        manager.createNotificationChannel(NotificationChannel(LISTENING_CHANNEL, context.getString(R.string.channel_listening),
            NotificationManager.IMPORTANCE_LOW).apply { setShowBadge(false) })
        manager.createNotificationChannel(NotificationChannel(AGAIN_CHANNEL, context.getString(R.string.channel_again),
            NotificationManager.IMPORTANCE_DEFAULT))
    }

    /** What Jarvis is doing now, in plain words, with the button that ends it. */
    fun listening(session: Session): Notification {
        val stop = PendingIntent.getService(context, 0,
            Intent(context, LineService::class.java).setAction(LineService.STOP), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(context, LISTENING_CHANNEL)
            .setSmallIcon(R.drawable.ic_mark_small)
            .setColor(context.getColor(R.color.accent))
            .setContentTitle(session.title)
            .setContentText(session.words)
            .setContentIntent(openApp())
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setCategory(Notification.CATEGORY_SERVICE)
            .setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
            .addAction(Notification.Action.Builder(null, session.stopWords, stop).build())
            .build()
    }

    fun show(session: Session) = manager.notify(LISTENING_NOTICE, listening(session))

    /** After the phone restarted: Android lets the microphone start only from the open app. */
    fun offerToListenAgain() {
        if (!manager.areNotificationsEnabled()) return
        manager.notify(AGAIN_NOTICE, Notification.Builder(context, AGAIN_CHANNEL)
            .setSmallIcon(R.drawable.ic_mark_small)
            .setColor(context.getColor(R.color.accent))
            .setContentTitle(context.getString(R.string.again_title))
            .setContentText(context.getString(R.string.again_text))
            .setContentIntent(openApp())
            .setAutoCancel(true)
            .build())
    }

    fun dropOffer() = manager.cancel(AGAIN_NOTICE)

    private fun openApp(): PendingIntent = PendingIntent.getActivity(context, 0,
        Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
}
