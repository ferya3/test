package app.instasaver

import android.Manifest
import android.app.DownloadManager
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.Menu
import android.view.MenuItem
import android.view.View
import android.view.inputmethod.EditorInfo
import android.webkit.WebSettings
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import app.instasaver.databinding.ActivityMainBinding
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class MainActivity : AppCompatActivity() {
    private lateinit var ui: ActivityMainBinding
    private lateinit var client: InstagramClient
    private lateinit var downloader: Downloader
    private lateinit var browser: WebExtractor
    private val cookies by lazy { WebkitCookies() }

    private var work: Job? = null
    private var pendingLink: String? = null

    private val login = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        showAccount()
        invalidateOptionsMenu()
        // Back from a successful login: retry the link that needed it.
        if (it.resultCode == RESULT_OK && ui.link.text?.isNotBlank() == true) start()
    }

    private val storagePermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val link = pendingLink
        pendingLink = null
        if (granted && link != null) start(link) else if (!granted) showError(getString(R.string.err_storage))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ui = ActivityMainBinding.inflate(layoutInflater)
        setContentView(ui.root)

        val userAgent = WebSettings.getDefaultUserAgent(this)
        client = InstagramClient(cookies, userAgent)
        downloader = Downloader(this, userAgent)
        browser = WebExtractor(ui.webHost)

        ui.paste.setOnClickListener { pasteClipboard() }
        ui.download.setOnClickListener { start() }
        ui.loginFromError.setOnClickListener { openLogin() }
        ui.link.setOnEditorActionListener { _, action, _ ->
            if (action == EditorInfo.IME_ACTION_GO) { start(); true } else false
        }

        showAccount()
        if (savedInstanceState == null) handleShare(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleShare(intent)
    }

    /** A link shared from the Instagram app starts downloading straight away. */
    private fun handleShare(intent: Intent?) {
        if (intent?.action != Intent.ACTION_SEND) return
        val text = intent.getStringExtra(Intent.EXTRA_TEXT) ?: return
        ui.link.setText(LinkParser.findUrl(text) ?: text)
        start()
    }

    private fun pasteClipboard() {
        val clip = getSystemService(ClipboardManager::class.java)?.primaryClip
        val text = clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this)?.toString()
        if (text.isNullOrBlank()) {
            showError(getString(R.string.err_clipboard_empty))
            return
        }
        ui.link.setText(LinkParser.findUrl(text) ?: text)
        start()
    }

    private fun start(link: String = ui.link.text?.toString().orEmpty()) {
        if (link.isBlank()) {
            ui.linkLayout.error = getString(R.string.err_empty)
            return
        }
        ui.linkLayout.error = null
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED
        ) {
            pendingLink = link
            storagePermission.launch(Manifest.permission.WRITE_EXTERNAL_STORAGE)
            return
        }

        work?.cancel()
        work = lifecycleScope.launch {
            setBusy(true)
            ui.postCard.visibility = View.GONE
            ui.loginFromError.visibility = View.GONE
            showStatus(getString(R.string.fetching))
            val post = try {
                fetch(link)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                setBusy(false)
                showFailure((e as? InstagramException)?.failure ?: Failure.UNKNOWN)
                return@launch
            }
            cookies.flush()

            val queued = try {
                downloader.enqueue(post)
            } catch (e: Exception) {
                setBusy(false)
                showError(getString(R.string.err_enqueue, e.message ?: ""))
                return@launch
            }
            showPost(post, queued)
            track(queued)
        }
    }

    /** Plain HTTP first, as it is quick; then the post page itself in the hidden browser. */
    private suspend fun fetch(link: String): Post {
        val code = client.shortcode(link)
        val first = try {
            return client.fetchPost(code)
        } catch (e: InstagramException) {
            e.failure
        }
        if (first == Failure.NETWORK) throw InstagramException(first)
        showStatus(getString(R.string.fetching_browser))
        return browser.extract(code) ?: throw InstagramException(first)
    }

    private fun showPost(post: Post, queued: List<Queued>) {
        ui.owner.text = post.owner?.let { "@$it" } ?: getString(R.string.unknown_owner)
        ui.caption.text = post.caption.orEmpty()
        ui.caption.visibility = if (post.caption.isNullOrBlank()) View.GONE else View.VISIBLE
        ui.files.removeAllViews()
        queued.forEachIndexed { i, q ->
            ui.files.addView(TextView(this).apply {
                tag = q.id
                textSize = 14f
                setPadding(0, 8, 0, 8)
                text = fileLine(i, q, null)
            })
        }
        ui.postCard.visibility = View.VISIBLE
        val photos = queued.count { !it.isVideo }
        val videos = queued.size - photos
        showStatus(getString(R.string.queued, queued.size, photos, videos))
    }

    /** Reads DownloadManager's progress while the screen is open; the downloads themselves don't need the app. */
    private suspend fun track(queued: List<Queued>) {
        val ids = queued.map { it.id }
        while (true) {
            val progress = downloader.progress(ids)
            queued.forEachIndexed { i, q ->
                (ui.files.findViewWithTag<TextView>(q.id))?.text = fileLine(i, q, progress[q.id])
            }
            val states = ids.map { progress[it]?.status }
            val finished = states.all { it == DownloadManager.STATUS_SUCCESSFUL || it == DownloadManager.STATUS_FAILED || it == null }
            if (finished) {
                setBusy(false)
                val failed = states.count { it != DownloadManager.STATUS_SUCCESSFUL }
                showStatus(
                    if (failed == 0) getString(R.string.all_done, Downloader.FOLDER)
                    else getString(R.string.some_failed, failed, ids.size),
                )
                return
            }
            delay(600)
        }
    }

    private fun fileLine(i: Int, q: Queued, p: Progress?): String {
        val kind = getString(if (q.isVideo) R.string.video else R.string.photo)
        val state = when (p?.status) {
            null, DownloadManager.STATUS_PENDING -> getString(R.string.st_pending)
            DownloadManager.STATUS_RUNNING ->
                if (p.total > 0) getString(R.string.st_percent, (p.done * 100 / p.total).toInt())
                else getString(R.string.st_running)
            DownloadManager.STATUS_PAUSED -> getString(R.string.st_paused)
            DownloadManager.STATUS_SUCCESSFUL -> getString(R.string.st_done)
            else -> getString(R.string.st_failed)
        }
        return "${i + 1}. $kind — $state"
    }

    private fun showFailure(f: Failure) {
        val msg = when (f) {
            Failure.BAD_LINK -> R.string.err_bad_link
            Failure.SHARE_LINK -> R.string.err_share_link
            Failure.STORY -> R.string.err_story
            Failure.NOT_FOUND -> R.string.err_not_found
            Failure.PRIVATE -> if (client.isLoggedIn()) R.string.err_private else R.string.err_login
            Failure.RATE_LIMITED -> R.string.err_rate
            Failure.NETWORK -> R.string.err_network
            Failure.UNKNOWN -> R.string.err_unknown
        }
        showError(getString(msg))
        // Logged out, every one of these is usually Instagram's login wall; offer the way past it.
        val offerLogin = !client.isLoggedIn() && f !in setOf(Failure.BAD_LINK, Failure.STORY, Failure.NETWORK)
        ui.loginFromError.visibility = if (offerLogin) View.VISIBLE else View.GONE
    }

    private fun showStatus(text: String) {
        ui.status.setTextColor(ContextCompat.getColor(this, R.color.text_primary))
        ui.status.text = text
        ui.status.visibility = View.VISIBLE
    }

    private fun showError(text: String) {
        ui.status.setTextColor(ContextCompat.getColor(this, R.color.error))
        ui.status.text = text
        ui.status.visibility = View.VISIBLE
    }

    private fun setBusy(busy: Boolean) {
        ui.busy.visibility = if (busy) View.VISIBLE else View.GONE
        ui.download.isEnabled = !busy
        ui.paste.isEnabled = !busy
    }

    private fun showAccount() {
        ui.account.text = getString(if (client.isLoggedIn()) R.string.account_in else R.string.account_out)
    }

    private fun openLogin() = login.launch(Intent(this, LoginActivity::class.java))

    override fun onCreateOptionsMenu(menu: Menu): Boolean {
        menu.add(0, MENU_ACCOUNT, 0, if (client.isLoggedIn()) R.string.logout else R.string.login)
            .setShowAsAction(MenuItem.SHOW_AS_ACTION_ALWAYS)
        return true
    }

    override fun onOptionsItemSelected(item: MenuItem): Boolean {
        if (item.itemId != MENU_ACCOUNT) return super.onOptionsItemSelected(item)
        if (!client.isLoggedIn()) {
            openLogin()
        } else {
            AlertDialog.Builder(this)
                .setMessage(R.string.logout_confirm)
                .setPositiveButton(R.string.logout) { _, _ ->
                    cookies.clear { runOnUiThread { showAccount(); invalidateOptionsMenu() } }
                }
                .setNegativeButton(android.R.string.cancel, null)
                .show()
        }
        return true
    }

    private companion object {
        const val MENU_ACCOUNT = 1
    }
}
