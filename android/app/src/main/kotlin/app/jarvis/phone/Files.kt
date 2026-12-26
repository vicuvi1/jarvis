package app.jarvis.phone

import android.app.Activity
import android.content.ClipData
import android.content.ContentValues
import android.content.Intent
import android.net.Uri
import android.provider.MediaStore
import androidx.core.content.FileProvider
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import kotlin.concurrent.thread

private const val FILE_MS = 10 * 60000

/** Files between the page and the phone: a photo from the camera for the page, a file from the PC for the phone. */
object Files {

    /** An empty place in the app's own cache for the camera's next photo. */
    fun newPhoto(activity: Activity): Uri {
        val folder = File(activity.cacheDir, "photos").apply { mkdirs() }
        val photo = File(folder, "photo.jpg").apply { delete() }
        return FileProvider.getUriForFile(activity, "${activity.packageName}.files", photo)
    }

    /**
     * A file Jarvis made (Documents\Jarvis on the PC, by its id) goes into the phone's Downloads; then
     * Android offers what can open or send it. said(sentence, bad): for the page's small message.
     */
    fun save(activity: Activity, origin: String, id: String, name: String, token: String, said: (String, Boolean) -> Unit) {
        thread(name = "jarvis-file") {
            val saved = try {
                fetch(activity, "$origin/api/files/$id", name, token)
            } catch (_: IOException) {
                null
            }
            activity.runOnUiThread {
                if (saved == null) return@runOnUiThread said(activity.getString(R.string.not_saved), true)
                said(activity.getString(R.string.saved), false)
                val send = Intent(Intent.ACTION_SEND).setType(saved.second).putExtra(Intent.EXTRA_STREAM, saved.first)
                    .putExtra(Intent.EXTRA_TITLE, name).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                send.clipData = ClipData.newRawUri(name, saved.first) // so the sheet may read and show the file's name
                activity.startActivity(Intent.createChooser(send, name))
            }
        }
    }

    /** Where it is in Downloads and what kind of file it is, or null when the PC didn't give it. */
    private fun fetch(activity: Activity, address: String, name: String, token: String): Pair<Uri, String>? {
        val request = URI(address).toURL().openConnection() as HttpURLConnection
        try {
            request.connectTimeout = 15000
            request.readTimeout = FILE_MS
            request.setRequestProperty("Authorization", "Bearer $token")
            if (request.responseCode != HttpURLConnection.HTTP_OK) return null
            val kind = request.contentType?.substringBefore(';')?.trim() ?: "application/octet-stream"
            val files = activity.contentResolver
            val place = files.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, kind)
                put(MediaStore.Downloads.IS_PENDING, 1)
            }) ?: return null
            try {
                files.openOutputStream(place)?.use { request.inputStream.copyTo(it) } ?: throw IOException("no place")
            } catch (problem: IOException) {
                files.delete(place, null, null)
                throw problem
            }
            files.update(place, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
            return place to kind
        } finally {
            request.disconnect()
        }
    }
}
