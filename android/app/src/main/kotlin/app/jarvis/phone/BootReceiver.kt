package app.jarvis.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** The phone was restarted. If it was listening for "Jarvis", a notification offers to go on. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        if (Kept(context).listening) Notices(context).offerToListenAgain()
    }
}
