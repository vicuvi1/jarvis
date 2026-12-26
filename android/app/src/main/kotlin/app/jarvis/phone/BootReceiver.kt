package app.jarvis.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * The phone was restarted, or this app was updated (Android closes it for that). If it was listening for
 * "Jarvis", a notification offers to go on; after an update there is one in any case, to open it again.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val listening = Kept(context).listening
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED ->
                if (listening) Notices(context).offer(R.string.again_title, R.string.again_text)
            Intent.ACTION_MY_PACKAGE_REPLACED ->
                Notices(context).offer(R.string.updated_title, if (listening) R.string.updated_listen else R.string.updated_text)
        }
    }
}
