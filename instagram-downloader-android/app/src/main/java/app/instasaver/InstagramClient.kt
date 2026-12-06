package app.instasaver

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/** Why a link could not be turned into downloads; the activity words each one for the user. */
enum class Failure { BAD_LINK, STORY, NOT_FOUND, LOGIN_REQUIRED, RATE_LIMITED, NETWORK, UNKNOWN }

class InstagramException(val failure: Failure) : Exception(failure.name)

/** Cookies shared with the login WebView, so one sign-in serves both. */
interface CookieStore {
    fun header(url: String): String?
    fun store(url: String, setCookie: String)
    fun value(url: String, name: String): String? =
        header(url)?.split(';')?.map { it.trim() }
            ?.firstOrNull { it.startsWith("$name=") }
            ?.substringAfter('=')
            ?.takeIf { it.isNotEmpty() }
}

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

    suspend fun fetchPost(input: String): Post = withContext(Dispatchers.IO) {
        var url = LinkParser.findUrl(input) ?: throw InstagramException(Failure.BAD_LINK)
        val trouble = Trouble()

        if (LinkParser.isShareLink(url)) {
            url = try {
                get(url, emptyMap()).finalUrl
            } catch (e: IOException) {
                throw InstagramException(Failure.NETWORK)
            }
        }
        if (LinkParser.isStory(url)) throw InstagramException(Failure.STORY)
        val code = LinkParser.shortcode(url) ?: throw InstagramException(Failure.BAD_LINK)
        val pk = LinkParser.mediaPk(code)

        if (isLoggedIn()) attempt(trouble) { viaApi(code, pk, trouble) }?.let { return@withContext it }
        attempt(trouble) { viaGraphql(code, pk, trouble) }?.let { return@withContext it }
        attempt(trouble) { viaEmbed(code, trouble) }?.let { return@withContext it }

        throw InstagramException(
            when {
                !trouble.reachedServer && trouble.network -> Failure.NETWORK
                trouble.rateLimited -> Failure.RATE_LIMITED
                trouble.notFound -> Failure.NOT_FOUND
                !isLoggedIn() -> Failure.LOGIN_REQUIRED
                trouble.loginWall -> Failure.LOGIN_REQUIRED
                else -> Failure.UNKNOWN
            },
        )
    }

    private inline fun attempt(trouble: Trouble, block: () -> Post?): Post? = try {
        block()
    } catch (e: IOException) {
        trouble.network = true
        null
    } catch (e: org.json.JSONException) {
        // Instagram answered with an HTML login page instead of JSON.
        trouble.loginWall = true
        null
    }

    // --- the three routes --------------------------------------------------------------------------

    private fun viaApi(code: String, pk: String, trouble: Trouble): Post? {
        for (host in listOf("https://www.instagram.com", "https://i.instagram.com")) {
            val r = get("$host/api/v1/media/$pk/info/", apiHeaders(code))
            note(r, trouble)
            if (r.code != 200) continue
            val item = JSONObject(r.body).optJSONArray("items")?.optJSONObject(0) ?: continue
            MediaParser.fromApiItem(item, code)?.let { return it }
        }
        return null
    }

    private fun viaGraphql(code: String, pk: String, trouble: Trouble): Post? {
        if (cookies.value(WEB, "csrftoken") == null) {
            // Either of these hands out the csrftoken cookie GraphQL wants back as a header.
            runCatching { get("$WEB/api/v1/web/get_ruling_for_content/?content_type=MEDIA&target_id=$pk", apiHeaders(code)) }
            if (cookies.value(WEB, "csrftoken") == null) runCatching { get("$WEB/", pageHeaders()) }
        }
        val variables = """{"shortcode":"$code"}"""
        val headers = apiHeaders(code)

        for (docId in DOC_IDS) {
            val query = "doc_id=$docId&variables=${enc(variables)}"
            for (r in listOf(
                { get("$WEB/graphql/query/?$query", headers) },
                { post("$WEB/graphql/query", headers, query) },
            )) {
                val resp = r()
                note(resp, trouble)
                if (resp.code != 200) continue
                val data = JSONObject(resp.body).optJSONObject("data") ?: continue
                val media = data.optJSONObject("xdt_shortcode_media") ?: data.optJSONObject("shortcode_media")
                if (media == null) {
                    // "ok" with no media: private, deleted, or age-gated, which a login may open.
                    trouble.loginWall = true
                    return null
                }
                MediaParser.fromGraphql(media, code)?.let { return it }
            }
        }
        // The older query_hash form, still answered on some accounts.
        val legacy = get("$WEB/graphql/query/?query_hash=$LEGACY_QUERY_HASH&variables=${enc(variables)}", headers)
        note(legacy, trouble)
        if (legacy.code == 200) {
            val media = JSONObject(legacy.body).optJSONObject("data")?.optJSONObject("shortcode_media")
            if (media != null) return MediaParser.fromGraphql(media, code)
        }
        return null
    }

    private fun viaEmbed(code: String, trouble: Trouble): Post? {
        val r = get("$WEB/p/$code/embed/captioned/", pageHeaders())
        note(r, trouble)
        if (r.code != 200) return null
        return MediaParser.fromEmbedHtml(r.body, code)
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
        "Accept-Language" to "en-US,en;q=0.9",
    )

    private fun get(url: String, headers: Map<String, String>) = request("GET", url, headers, null)

    private fun post(url: String, headers: Map<String, String>, form: String) =
        request("POST", url, headers + ("Content-Type" to "application/x-www-form-urlencoded"), form)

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

        // Instagram rotates this; when it stops answering, the embed page is still tried.
        private val DOC_IDS = listOf("8845758582119845")
        private const val LEGACY_QUERY_HASH = "b3055c01b4b222b8a47dc12b090e4e64"
    }
}
