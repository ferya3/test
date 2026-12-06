package app.instasaver

import android.app.DownloadManager
import android.content.Context
import android.net.Uri
import android.os.Environment

/** One file handed to the system DownloadManager, which shows its own notification and survives the app closing. */
data class Queued(val id: Long, val fileName: String, val isVideo: Boolean)

data class Progress(val status: Int, val done: Long, val total: Long)

class Downloader(context: Context, private val userAgent: String) {
    private val manager = context.getSystemService(DownloadManager::class.java)

    fun enqueue(post: Post): List<Queued> {
        val stamp = System.currentTimeMillis() / 1000
        val who = post.owner?.replace(Regex("[^A-Za-z0-9._]"), "") ?: "instagram"
        return post.items.mapIndexed { i, item ->
            val suffix = if (post.items.size > 1) "_${i + 1}" else ""
            val ext = extension(item)
            val name = "${who}_${post.shortcode}${suffix}_$stamp.$ext"
            val dir = if (item.isVideo) Environment.DIRECTORY_MOVIES else Environment.DIRECTORY_PICTURES
            val request = DownloadManager.Request(Uri.parse(item.url))
                .addRequestHeader("User-Agent", userAgent)
                .addRequestHeader("Referer", "https://www.instagram.com/")
                .setTitle(name)
                .setMimeType(if (item.isVideo) "video/mp4" else "image/" + (if (ext == "jpg") "jpeg" else ext))
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalPublicDir(dir, "$FOLDER/$name")
            Queued(manager.enqueue(request), name, item.isVideo)
        }
    }

    fun progress(ids: List<Long>): Map<Long, Progress> {
        if (ids.isEmpty()) return emptyMap()
        val out = HashMap<Long, Progress>()
        manager.query(DownloadManager.Query().setFilterById(*ids.toLongArray()))?.use { c ->
            val idCol = c.getColumnIndexOrThrow(DownloadManager.COLUMN_ID)
            val statusCol = c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS)
            val doneCol = c.getColumnIndexOrThrow(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR)
            val totalCol = c.getColumnIndexOrThrow(DownloadManager.COLUMN_TOTAL_SIZE_BYTES)
            while (c.moveToNext()) {
                out[c.getLong(idCol)] = Progress(c.getInt(statusCol), c.getLong(doneCol), c.getLong(totalCol))
            }
        }
        return out
    }

    private fun extension(item: MediaItem): String {
        val path = Uri.parse(item.url).path.orEmpty().lowercase()
        val ext = path.substringAfterLast('.', "")
        return when {
            item.isVideo -> "mp4"
            ext in setOf("jpg", "jpeg", "png", "webp", "heic") -> ext
            else -> "jpg"
        }
    }

    companion object {
        const val FOLDER = "InstaSaver"
    }
}
