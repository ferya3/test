package app.instasaver

import java.math.BigInteger

/** Finds the Instagram link in whatever text was pasted or shared, and the post's shortcode in it. */
object LinkParser {

    private val URL_RE = Regex(
        """(?:https?://)?(?:www\.|m\.)?(?:instagram\.com|instagr\.am)/[^\s"'<>]+""",
        RegexOption.IGNORE_CASE,
    )
    private val CODE_RE = Regex("""/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)""")
    private val SHARE_RE = Regex("""/share/""")
    private val STORY_RE = Regex("""/stories/""")

    private const val ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"

    /** The first Instagram URL in [text], always with an https:// scheme, or null. */
    fun findUrl(text: String): String? {
        val raw = URL_RE.find(text)?.value ?: return null
        return if (raw.startsWith("http", ignoreCase = true)) raw.replaceFirst("http://", "https://")
        else "https://$raw"
    }

    /** `/share/...` links are redirects whose code is not the post's own; they must be followed first. */
    fun isShareLink(url: String) = SHARE_RE.containsMatchIn(pathOf(url))

    fun isStory(url: String) = STORY_RE.containsMatchIn(pathOf(url))

    fun shortcode(url: String): String? =
        if (isShareLink(url)) null else CODE_RE.find(pathOf(url))?.groupValues?.get(1)

    /**
     * The numeric media id behind a shortcode: the shortcode is that number in a base64 alphabet.
     * Private posts append 28 characters of something else, which are not part of it.
     */
    fun mediaPk(shortcode: String): String {
        val code = if (shortcode.length > 28) shortcode.dropLast(28) else shortcode
        var pk = BigInteger.ZERO
        for (c in code) {
            val i = ALPHABET.indexOf(c)
            require(i >= 0) { "not a shortcode: $shortcode" }
            pk = pk.shiftLeft(6).add(BigInteger.valueOf(i.toLong()))
        }
        return pk.toString()
    }

    private fun pathOf(url: String) = url.substringBefore('?').substringBefore('#')
}
