package app.instasaver

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.annotation.MainThread
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume

/**
 * The fallback that needs no Instagram internals: open the post page in an invisible WebView,
 * as a logged-out visitor's browser would, and read the post out of the data Instagram's own
 * page fetches or embeds. Its query ids and tokens are always current, whatever Instagram changes.
 */
class WebExtractor(private val host: ViewGroup) {

    @MainThread
    suspend fun extract(code: String, timeoutMs: Long = 25_000): Post? = withTimeoutOrNull(timeoutMs) {
        suspendCancellableCoroutine { cont ->
            val web = WebView(host.context)
            var finished = false

            fun finish(post: Post?) {
                if (finished) return
                finished = true
                host.removeView(web)
                web.stopLoading()
                web.destroy()
                if (cont.isActive) cont.resume(post)
            }

            // Called on WebView's own background thread, so parsing stays off the UI thread.
            val bridge = object {
                @JavascriptInterface
                fun onData(text: String) {
                    val post = MediaParser.fromAnyJson(text, code) ?: return
                    host.post { finish(post) }
                }
            }
            setUp(web, bridge)
            // Laid out at a phone's size so the page behaves normally, but never seen.
            host.addView(web, FrameLayout.LayoutParams(1080, 1920))
            cont.invokeOnCancellation { host.post { finish(null) } }
            web.loadUrl("${InstagramClient.WEB}/p/$code/")
        }
    }

    @SuppressLint("SetJavaScriptEnabled", "JavascriptInterface")
    private fun setUp(web: WebView, bridge: Any) {
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            blockNetworkImage = true // the page's pictures are not needed, only its data
            mediaPlaybackRequiresUserGesture = true
        }
        web.addJavascriptInterface(bridge, BRIDGE)

        val earlyHook = WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)
        if (earlyHook) WebViewCompat.addDocumentStartJavaScript(web, HOOK_JS, setOf(InstagramClient.WEB))

        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                // Stay in the page: no intent:// hand-off to the Instagram app, no other sites.
                return request.url.scheme != "https"
            }

            override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
                // Older WebViews have no document-start scripts; this is later, but usually in time.
                if (!earlyHook) view.evaluateJavascript(HOOK_JS, null)
            }

            override fun onPageFinished(view: WebView, url: String) {
                view.evaluateJavascript(SCAN_JS, null)
                // Data loaded after "finished" still arrives through the hook; scan once more too.
                view.postDelayed({ view.evaluateJavascript(SCAN_JS, null) }, 2500)
            }
        }
    }

    private companion object {
        const val BRIDGE = "InstaSaverBridge"

        val HINTS = MediaParser.MEDIA_HINTS.joinToString(",") { "'$it'" }

        /** Passes on media-bearing JSON the page embeds. */
        val SCAN_JS = """
            (function(){
              var hints=[$HINTS];
              var s=document.querySelectorAll('script[type="application/json"]');
              for(var i=0;i<s.length;i++){
                var t=s[i].textContent||'';
                for(var j=0;j<hints.length;j++){ if(t.indexOf(hints[j])>=0){ $BRIDGE.onData(t); break; } }
              }
            })();
        """.trimIndent()

        /** Passes on media-bearing responses of the page's own fetch() and XMLHttpRequest calls. */
        val HOOK_JS = """
            (function(){
              if(window.__instaSaverHooked) return; window.__instaSaverHooked=true;
              var hints=[$HINTS];
              function send(t){
                try{ if(!t) return;
                  for(var j=0;j<hints.length;j++){ if(t.indexOf(hints[j])>=0){ $BRIDGE.onData(t); return; } }
                }catch(e){}
              }
              var f=window.fetch;
              if(f){ window.fetch=function(){
                return f.apply(this,arguments).then(function(r){
                  try{ r.clone().text().then(send,function(){}); }catch(e){}
                  return r;
                });
              }; }
              var xs=XMLHttpRequest.prototype.send;
              XMLHttpRequest.prototype.send=function(){
                this.addEventListener('load',function(){
                  try{ if(this.responseType===''||this.responseType==='text') send(this.responseText); }catch(e){}
                });
                return xs.apply(this,arguments);
              };
              document.addEventListener('DOMContentLoaded',function(){ $SCAN_JS });
            })();
        """.trimIndent()
    }
}
