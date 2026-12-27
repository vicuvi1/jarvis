package app.jarvis.phone

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Handler
import android.os.Looper
import app.jarvis.phone.logic.ToPage
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import kotlin.concurrent.thread

private const val LARGEST = 300L * 1024 * 1024

/**
 * "New update ready": fetches the newer app from the PC (it came with Jarvis there) and gives it to
 * Android, which puts it in the place of this one. Android takes only an app with the same name that is
 * signed with the same key and isn't older; it closes this app for it (BootReceiver tells when it is done).
 */
object AppUpdate {
    /** Where the page hears how it goes (ToPage.update); null while there is no window. */
    var toPage: ((String) -> Unit)? = null
    private val main = Handler(Looper.getMainLooper())
    private var fetching = false

    fun start(context: Context, origin: String) {
        if (fetching) return
        fetching = true
        val app = context.applicationContext
        thread(name = "jarvis-update") {
            try {
                fetchAndInstall(app, origin)
            } catch (_: IOException) {
                over(app.getString(R.string.update_not_fetched))
            } catch (_: SecurityException) { // the phone's owner or its maker doesn't allow it at all
                over(app.getString(R.string.update_blocked))
            }
            main.post { fetching = false }
        }
    }

    private fun fetchAndInstall(app: Context, origin: String) {
        val installer = app.packageManager.packageInstaller
        installer.mySessions.forEach { installer.abandonSession(it.sessionId) } // left over from an earlier try
        val request = URI("$origin/Jarvis.apk").toURL().openConnection() as HttpURLConnection
        try {
            request.connectTimeout = 15000
            request.readTimeout = 30000
            val size = request.contentLengthLong
            if (request.responseCode != HttpURLConnection.HTTP_OK || size !in 1..LARGEST) throw IOException("no app")
            val wanted = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
                setAppPackageName(app.packageName)
                setSize(size)
                setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
            }
            installer.openSession(installer.createSession(wanted)).use { session ->
                session.openWrite("Jarvis.apk", 0, size).use { place ->
                    val piece = ByteArray(64 * 1024)
                    var done = 0L
                    var told = -1
                    while (true) {
                        val read = request.inputStream.read(piece)
                        if (read < 0) break
                        place.write(piece, 0, read)
                        done += read
                        val percent = (done * 99 / size).toInt() // 100 is: Android has it
                        if (percent != told) tell(ToPage.update(percent))
                        told = percent
                    }
                    if (done != size) throw IOException("only a part came")
                    session.fsync(place)
                }
                tell(ToPage.update(100))
                // Mutable, because Android writes into it how it went
                session.commit(PendingIntent.getBroadcast(app, 0, Intent(app, UpdateReceiver::class.java),
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE).intentSender)
            }
        } finally {
            request.disconnect()
        }
    }

    /** It ended without an update. Without a problem: the user said no. */
    fun over(problem: String = "") = tell(ToPage.update(0, over = true, problem = problem))

    private fun tell(json: String) {
        main.post { toPage?.invoke(json) }
    }
}

/** What Android says about the update: it wants to ask the user first, or it didn't take it. */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_SUCCESS -> return
            PackageInstaller.STATUS_PENDING_USER_ACTION ->
                intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                    ?.let { context.startActivity(it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
            PackageInstaller.STATUS_FAILURE_ABORTED -> AppUpdate.over()
            PackageInstaller.STATUS_FAILURE_BLOCKED -> AppUpdate.over(context.getString(R.string.update_blocked))
            PackageInstaller.STATUS_FAILURE_STORAGE -> AppUpdate.over(context.getString(R.string.update_no_room))
            PackageInstaller.STATUS_FAILURE_CONFLICT, PackageInstaller.STATUS_FAILURE_INCOMPATIBLE ->
                AppUpdate.over(context.getString(R.string.update_refused))
            else -> AppUpdate.over(context.getString(R.string.update_failed))
        }
    }
}
