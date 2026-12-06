package app.instasaver

import org.json.JSONArray
import org.json.JSONObject

data class MediaItem(val url: String, val isVideo: Boolean)

data class Post(
    val shortcode: String,
    val owner: String?,
    val caption: String?,
    val items: List<MediaItem>,
)

/**
 * Turns Instagram's three shapes of answer into a [Post]:
 * the private API's `items[0]`, the web GraphQL `shortcode_media`, and the embed page's HTML.
 * Pure functions on JSON and strings, so they are unit-tested without a network.
 */
object MediaParser {

    // --- /api/v1/media/{pk}/info/ (needs a logged-in session) ---------------------------------

    fun fromApiItem(item: JSONObject, shortcode: String): Post? {
        val carousel = item.optJSONArray("carousel_media")
        val nodes = if (carousel != null && carousel.length() > 0) carousel.objects() else listOf(item)
        val items = nodes.mapNotNull(::apiNodeItem)
        if (items.isEmpty()) return null
        return Post(
            shortcode = shortcode,
            owner = item.optJSONObject("user")?.str("username"),
            caption = item.optJSONObject("caption")?.str("text"),
            items = items,
        )
    }

    private fun apiNodeItem(node: JSONObject): MediaItem? {
        biggest(node.optJSONArray("video_versions"))?.let { return MediaItem(it, true) }
        biggest(node.optJSONObject("image_versions2")?.optJSONArray("candidates"))?.let { return MediaItem(it, false) }
        return null
    }

    /** The URL of the candidate with the most pixels; Instagram usually, but not always, lists it first. */
    private fun biggest(candidates: JSONArray?): String? =
        candidates?.objects()
            ?.filter { it.str("url") != null }
            ?.maxByOrNull { it.optLong("width") * it.optLong("height") }
            ?.str("url")

    // --- /graphql/query (works logged out for public posts, while the doc_id lives) ---------------

    fun fromGraphql(media: JSONObject, shortcode: String): Post? {
        val children = media.optJSONObject("edge_sidecar_to_children")?.optJSONArray("edges")
        val nodes = if (children != null && children.length() > 0) {
            children.objects().mapNotNull { it.optJSONObject("node") }
        } else {
            listOf(media)
        }
        val items = nodes.mapNotNull(::graphqlNodeItem)
        if (items.isEmpty()) return null
        val caption = media.optJSONObject("edge_media_to_caption")
            ?.optJSONArray("edges")?.optJSONObject(0)
            ?.optJSONObject("node")?.str("text")
        return Post(
            shortcode = shortcode,
            owner = media.optJSONObject("owner")?.str("username"),
            caption = caption,
            items = items,
        )
    }

    private fun graphqlNodeItem(node: JSONObject): MediaItem? {
        if (node.optBoolean("is_video")) {
            node.str("video_url")?.let { return MediaItem(it, true) }
        }
        val best = node.optJSONArray("display_resources")?.objects()
            ?.filter { it.str("src") != null }
            ?.maxByOrNull { it.optLong("config_width") }
            ?.str("src")
        return (best ?: node.str("display_url"))?.let { MediaItem(it, false) }
    }

    // --- /p/{code}/embed/captioned/ (last resort, logged out) --------------------------------------

    fun fromEmbedHtml(html: String, shortcode: String): Post? {
        // The embed page carries the same GraphQL object, JSON-encoded inside a JSON string.
        contextJson(html)?.let { ctx ->
            val media = ctx.optJSONObject("gql_data")?.optJSONObject("shortcode_media")
                ?: ctx.optJSONObject("context")?.optJSONObject("media")
            media?.let { fromGraphql(it, shortcode) }?.let { return it }
        }
        // Without it, only a photo can be read off the page. A video's embed shows just its cover,
        // and handing that over as "the post" would be wrong, so a video post yields nothing here.
        if (html.contains("\"is_video\":true") || html.contains("\\\"is_video\\\":true")) return null
        val img = Regex("""<img[^>]*class="[^"]*EmbeddedMediaImage[^"]*"[^>]*>""").find(html)?.value ?: return null
        val src = bestFromSrcset(img) ?: Regex("""\ssrc="([^"]+)"""").find(img)?.groupValues?.get(1) ?: return null
        val owner = Regex("""class="[^"]*UsernameText[^"]*"[^>]*>([^<]+)<""").find(html)?.groupValues?.get(1)?.trim()
        return Post(shortcode, owner?.takeIf { it.isNotEmpty() }, null, listOf(MediaItem(unescapeHtml(src), false)))
    }

    private fun bestFromSrcset(img: String): String? {
        val srcset = Regex("""srcset="([^"]+)"""").find(img)?.groupValues?.get(1) ?: return null
        return srcset.split(",")
            .mapNotNull { part ->
                val bits = part.trim().split(Regex("""\s+"""))
                val w = bits.getOrNull(1)?.removeSuffix("w")?.toIntOrNull() ?: return@mapNotNull null
                bits[0] to w
            }
            .maxByOrNull { it.second }?.first
    }

    private fun contextJson(html: String): JSONObject? {
        val key = "\"contextJSON\":"
        val at = html.indexOf(key)
        if (at < 0) return null
        val start = html.indexOf('"', at + key.length)
        if (start < 0) return null
        // Walk the JSON string literal to its closing quote, skipping escaped characters.
        var i = start + 1
        while (i < html.length && html[i] != '"') i += if (html[i] == '\\') 2 else 1
        if (i >= html.length) return null
        return try {
            val decoded = JSONObject("{\"v\":${html.substring(start, i + 1)}}").getString("v")
            JSONObject(decoded)
        } catch (_: Exception) {
            null
        }
    }

    private fun unescapeHtml(s: String) = s
        .replace("&amp;", "&").replace("&quot;", "\"").replace("&#39;", "'")
        .replace("&lt;", "<").replace("&gt;", ">")

    // --- any JSON Instagram's own web page receives or embeds ----------------------------------------

    /**
     * Finds the post in a JSON document of unknown shape: a GraphQL answer, an API answer, or the
     * Relay data a page embeds, however deeply nested. Accepts the `for (;;);` guard and
     * newline-separated streams. Objects naming another shortcode (related posts) are skipped.
     */
    fun fromAnyJson(text: String, shortcode: String): Post? {
        for (doc in jsonDocuments(text)) findPost(doc, shortcode, 0)?.let { return it }
        return null
    }

    /** The post page's server-rendered `<script type="application/json">` blocks, searched in turn. */
    fun fromPageHtml(html: String, shortcode: String): Post? {
        for (m in SCRIPT_JSON_RE.findAll(html)) {
            val body = m.groupValues[1]
            if (MEDIA_HINTS.none { body.contains(it) }) continue
            fromAnyJson(body, shortcode)?.let { return it }
        }
        return null
    }

    /** The anti-CSRF token the logged-out web app sends with its GraphQL queries. */
    fun lsdToken(html: String): String? =
        LSD_RES.firstNotNullOfOrNull { it.find(html)?.groupValues?.get(1) }

    /** Words found only in JSON that carries media; the web bridge filters on the same list. */
    val MEDIA_HINTS = listOf("shortcode_media", "video_versions", "image_versions2", "display_resources")

    private val SCRIPT_JSON_RE = Regex("""<script type="application/json"[^>]*>(.*?)</script>""", RegexOption.DOT_MATCHES_ALL)
    private val LSD_RES = listOf(
        Regex(""""LSD",\[],\{"token":"([^"]+)""""),
        Regex(""""lsd":"([^"]+)""""),
        Regex("""name="lsd" value="([^"]+)""""),
    )

    /** The text as one document, then line by line: org.json stops after the first object of a stream. */
    private fun jsonDocuments(text: String): Sequence<Any> {
        val t = text.trim().removePrefix("for (;;);").trim()
        val whole = sequenceOf(t).mapNotNull(::parseJson)
        if (!t.contains('\n')) return whole
        return whole + t.lineSequence().drop(1).mapNotNull { parseJson(it.trim()) }
    }

    private fun parseJson(s: String): Any? = try {
        when {
            s.startsWith("{") -> JSONObject(s)
            s.startsWith("[") -> JSONArray(s)
            else -> null
        }
    } catch (_: Exception) {
        null
    }

    private fun findPost(node: Any?, code: String, depth: Int): Post? {
        if (depth > 60) return null
        when (node) {
            is JSONObject -> {
                for (key in listOf("xdt_shortcode_media", "shortcode_media")) {
                    val media = node.optJSONObject(key) ?: continue
                    if (sameCode(media, code)) fromGraphql(media, code)?.let { return it }
                }
                node.optJSONArray("items")?.objects()?.forEach { item ->
                    if (item.has("media_type") && sameCode(item, code)) fromApiItem(item, code)?.let { return it }
                }
                val keys = node.keys()
                while (keys.hasNext()) findPost(node.opt(keys.next()), code, depth + 1)?.let { return it }
            }
            is JSONArray -> for (i in 0 until node.length()) findPost(node.opt(i), code, depth + 1)?.let { return it }
        }
        return null
    }

    private fun sameCode(o: JSONObject, code: String): Boolean {
        val own = o.str("shortcode") ?: o.str("code") ?: return true
        return own == code
    }

    // --- helpers -----------------------------------------------------------------------------------

    private fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }

    /** A string field, or null when absent, JSON null or empty (org.json would give "" or "null"). */
    private fun JSONObject.str(key: String): String? =
        if (!has(key) || isNull(key)) null else optString(key).takeIf { it.isNotEmpty() }
}
