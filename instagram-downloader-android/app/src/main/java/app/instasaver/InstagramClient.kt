package app.instasaver

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/** Why a link could not be turned into downloads; the activity words each one for the user. */
enum class Failure { BAD_LINK, SHARE_LINK, STORY, NOT_FOUND, PRIVATE, RATE_LIMITED, NETWORK, UNKNOWN }

class InstagramException(val failure: Failure) : Exception(failure.name)

/** Cookies shared with the login page and the hidden WebView: one sign-in serves all three. */
interface CookieStore {
    fun header(url: String): String?
    fun store(url: String, setCookie: String)
    fun value(url: String, name: String): String? =
        header(url)?.split(';')?.map { it.trim() }
            ?.firstOrNull { it.startsWith("$name=") }
            ?.substringAfter('=')
            ?.takeIf { it.isNotEmpty() }
}

/**
 * Reads a post over plain HTTP: with the account's session through the media API when the user has
 * logged in, and through the logged-out web routes otherwise. When every route here fails,
 * [WebExtractor] still has the post page itself to try, with the same cookies.
 */
class InstagramClient(
    private val cookies: CookieStore,
    private val userAgent: String,
) {
    private class Response(val code: Int, val body: String, val finalUrl: String)

    /** What went wrong along the way, so the final error names the likeliest cause. */
    private class Trouble {
        var network = false
        var rateLimited = false
        var loginWall = false
        var notFound = false
        var reachedServer = false
    }

    fun isLoggedIn() = cookies.value(WEB, "sessionid") != null

    /** The post's shortcode from pasted or shared text, following `/share/` redirects. */
    suspend fun shortcode(input: String): String = withContext(Dispatchers.IO) {
        var url = LinkParser.findUrl(input) ?: throw InstagramException(Failure.BAD_LINK)
        val shared = LinkParser.isShareLink(url)
        if (shared) {
            url = try {
                get(url, pageHeaders()).finalUrl
            } catch (e: IOException) {
                throw InstagramException(Failure.NETWORK)
            }
        }
        if (LinkParser.isStory(url)) throw InstagramException(Failure.STORY)
        // A share link Instagram did not redirect (it may answer with an error page or a login
        // page instead) is a share link problem, not a malformed link.
        LinkParser.shortcode(url) ?: throw InstagramException(if (shared) Failure.SHARE_LINK else Failure.BAD_LINK)
    }

    suspend fun fetchPost(code: String): Post = withContext(Dispatchers.IO) {
        val trouble = Trouble()
        var lsd: String? = null

        if (isLoggedIn()) attempt(trouble) { viaApi(code, trouble) }?.let { return@withContext it }

        attempt(trouble) {
            val r = get("$WEB/p/$code/", pageHeaders())
            note(r, trouble)
            if (r.code == 200) {
                lsd = MediaParser.lsdToken(r.body)
                MediaParser.fromPageHtml(r.body, code)
            } else {
                null
            }
        }?.let { return@withContext it }
        lsd?.let { token -> attempt(trouble) { viaGraphqlPost(code, token, trouble) } }?.let { return@withContext it }
        attempt(trouble) { viaGraphqlGet(code, trouble) }?.let { return@withContext it }
        attempt(trouble) { viaEmbed(code, trouble) }?.let { return@withContext it }

        throw InstagramException(
            when {
                !trouble.reachedServer && trouble.network -> Failure.NETWORK
                trouble.rateLimited -> Failure.RATE_LIMITED
                trouble.notFound -> Failure.NOT_FOUND
                trouble.loginWall -> Failure.PRIVATE
                else -> Failure.UNKNOWN
            },
        )
    }

    private inline fun attempt(trouble: Trouble, block: () -> Post?): Post? = try {
        block()
    } catch (e: IOException) {
        trouble.network = true
        null
    } catch (e: RuntimeException) {
        // Usually an HTML login page where JSON was expected.
        trouble.loginWall = true
        null
    }

    // --- the routes ---------------------------------------------------------------------------------

    /** The media API the website uses once logged in; answers private posts the account follows too. */
    private fun viaApi(code: String, trouble: Trouble): Post? {
        val pk = LinkParser.mediaPk(code)
        for (host in listOf(WEB, "https://i.instagram.com")) {
            val r = get("$host/api/v1/media/$pk/info/", apiHeaders(code))
            note(r, trouble)
            if (r.code == 200) answer(r.body, code, trouble)?.let { return it }
        }
        return null
    }

    /** The same query, with the same form fields, the logged-out web app itself sends. */
    private fun viaGraphqlPost(code: String, lsd: String, trouble: Trouble): Post? {
        val variables = """{"shortcode":"$code","fetch_tagged_user_count":null,"hoisted_comment_id":null,"hoisted_reply_id":null}"""
        val form = listOf(
            "av" to "0",
            "__d" to "www",
            "__user" to "0",
            "__a" to "1",
            "__comet_req" to "7",
            "lsd" to lsd,
            "jazoest" to "2" + lsd.sumOf { it.code },
            "fb_api_caller_class" to "RelayModern",
            "fb_api_req_friendly_name" to FRIENDLY_NAME,
            "variables" to variables,
            "server_timestamps" to "true",
            "doc_id" to DOC_ID,
        ).joinToString("&") { (k, v) -> "$k=${enc(v)}" }
        val headers = apiHeaders(code) + mapOf(
            "X-FB-LSD" to lsd,
            "X-FB-Friendly-Name" to FRIENDLY_NAME,
            "Content-Type" to "application/x-www-form-urlencoded",
        )
        val r = request("POST", "$WEB/graphql/query", headers, form)
        note(r, trouble)
        return if (r.code == 200) answer(r.body, code, trouble) else null
    }

    private fun viaGraphqlGet(code: String, trouble: Trouble): Post? {
        if (cookies.value(WEB, "csrftoken") == null) {
            // Hands out the csrftoken cookie GraphQL wants back as a header.
            runCatching { get("$WEB/api/v1/web/get_ruling_for_content/?content_type=MEDIA&target_id=${LinkParser.mediaPk(code)}", apiHeaders(code)) }
        }
        val variables = enc("""{"shortcode":"$code"}""")
        for (url in listOf(
            "$WEB/graphql/query/?doc_id=$DOC_ID&variables=$variables",
            "$WEB/graphql/query/?query_hash=$LEGACY_QUERY_HASH&variables=$variables",
        )) {
            val r = get(url, apiHeaders(code))
            note(r, trouble)
            if (r.code == 200) answer(r.body, code, trouble)?.let { return it }
        }
        return null
    }

    private fun viaEmbed(code: String, trouble: Trouble): Post? {
        val r = get("$WEB/p/$code/embed/captioned/", pageHeaders())
        note(r, trouble)
        if (r.code != 200) return null
        return MediaParser.fromEmbedHtml(r.body, code)
    }

    /** A 200 answer: the post, or a note that Instagram withheld it ("ok", but no media). */
    private fun answer(body: String, code: String, trouble: Trouble): Post? {
        val post = MediaParser.fromAnyJson(body, code)
        if (post == null && body.contains("\"data\"")) trouble.loginWall = true
        return post
    }

    private fun note(r: Response, trouble: Trouble) {
        trouble.reachedServer = true
        when (r.code) {
            401, 403 -> trouble.loginWall = true
            404 -> trouble.notFound = true
            429 -> trouble.rateLimited = true
        }
        if (r.finalUrl.contains("/accounts/login") || r.body.contains("\"require_login\":true")) trouble.loginWall = true
    }

    // --- HTTP ---------------------------------------------------------------------------------------

    private fun apiHeaders(code: String) = buildMap {
        put("Accept", "*/*")
        put("X-IG-App-ID", APP_ID)
        put("X-ASBD-ID", "198387")
        put("X-IG-WWW-Claim", "0")
        put("X-Requested-With", "XMLHttpRequest")
        put("Origin", WEB)
        put("Referer", "$WEB/p/$code/")
        cookies.value(WEB, "csrftoken")?.let { put("X-CSRFToken", it) }
    }

    private fun pageHeaders() = mapOf(
        "Accept" to "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    )

    private fun get(url: String, headers: Map<String, String>) = request("GET", url, headers, null)

    private fun request(method: String, url: String, headers: Map<String, String>, body: String?): Response {
        val conn = URL(url).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.instanceFollowRedirects = true
            conn.connectTimeout = 15_000
            conn.readTimeout = 20_000
            conn.setRequestProperty("User-Agent", userAgent)
            conn.setRequestProperty("Accept-Language", "en-US,en;q=0.9")
            headers.forEach { (k, v) -> conn.setRequestProperty(k, v) }
            cookies.header(url)?.let { conn.setRequestProperty("Cookie", it) }
            if (body != null) {
                conn.doOutput = true
                conn.outputStream.use { it.write(body.toByteArray()) }
            }
            val code = conn.responseCode
            conn.headerFields.forEach { (name, values) ->
                if (name != null && name.equals("Set-Cookie", ignoreCase = true)) {
                    values.forEach { cookies.store(WEB, it) }
                }
            }
            val stream = if (code >= 400) conn.errorStream else conn.inputStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            return Response(code, text, conn.url.toString())
        } finally {
            conn.disconnect()
        }
    }

    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8")

    companion object {
        const val WEB = "https://www.instagram.com"
        private const val APP_ID = "936619743392459"
        private const val FRIENDLY_NAME = "PolarisPostActionLoadPostQueryQuery"

        // Instagram rotates this; when it stops answering, WebExtractor still works, since the
        // page it loads always carries the current one.
        private const val DOC_ID = "8845758582119845"
        private const val LEGACY_QUERY_HASH = "b3055c01b4b222b8a47dc12b090e4e64"
    }
}
