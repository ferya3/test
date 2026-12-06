package app.instasaver

import android.webkit.CookieManager

/** The WebView's own cookie jar, so the HTTP client and the hidden browser are one visitor. */
class WebkitCookies : CookieStore {
    private val manager: CookieManager = CookieManager.getInstance()

    override fun header(url: String): String? = manager.getCookie(url)

    override fun store(url: String, setCookie: String) {
        manager.setCookie(url, setCookie)
    }

    fun flush() = manager.flush()

    /** Logs out: drops the session along with every other Instagram cookie. */
    fun clear(done: () -> Unit) {
        manager.removeAllCookies { manager.flush(); done() }
    }
}
