package app.jarvis.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * The phone was restarted, or this app was updated (Android closes it for that). If it was listening for
 * "Jarvis", a notification offers to go on; after an update there is one in any case, to open it again.
 * Waiting for Jarvis's calls goes on by itself: that needs no microphone. Every quarter of an hour the
 * phone's alarm comes here too, to look whether that waiting still runs (RingService.lookAgainLater).
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val kept = Kept(context)
        val listening = kept.listening
        if (kept.token.isNotEmpty() && intent.action in setOf(Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED, RingService.LOOK)) {
            RingService.start(context)
            RingService.lookAgainLater(context)
        }
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED ->
                if (listening) Notices(context).offer(R.string.again_title, R.string.again_text)
            Intent.ACTION_MY_PACKAGE_REPLACED ->
                Notices(context).offer(R.string.updated_title, if (listening) R.string.updated_listen else R.string.updated_text)
        }
    }
}
