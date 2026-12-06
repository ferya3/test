package app.instasaver

import android.webkit.CookieManager

/** The WebView's own cookie jar: the session made in [LoginActivity] is the one the client sends. */
class WebkitCookies : CookieStore {
    private val manager: CookieManager = CookieManager.getInstance()

    override fun header(url: String): String? = manager.getCookie(url)

    override fun store(url: String, setCookie: String) {
        manager.setCookie(url, setCookie)
    }

    fun flush() = manager.flush()

    fun clear(done: () -> Unit) {
        manager.removeAllCookies { manager.flush(); done() }
    }
}
