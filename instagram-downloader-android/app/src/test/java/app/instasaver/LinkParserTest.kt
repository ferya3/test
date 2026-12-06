package app.instasaver

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LinkParserTest {

    @Test fun `finds the link inside shared text`() {
        val shared = "Check out this post by someone https://www.instagram.com/p/C1a2B3c4D5e/?igsh=MWx0ZnF5 nice"
        assertEquals("https://www.instagram.com/p/C1a2B3c4D5e/?igsh=MWx0ZnF5", LinkParser.findUrl(shared))
    }

    @Test fun `adds a scheme to a bare link`() {
        assertEquals("https://instagram.com/reel/AbC_-12/", LinkParser.findUrl("instagram.com/reel/AbC_-12/"))
    }

    @Test fun `reads the shortcode of every post kind`() {
        assertEquals("C1a2B3c4D5e", LinkParser.shortcode("https://www.instagram.com/p/C1a2B3c4D5e/?img_index=2"))
        assertEquals("DAbc-_9", LinkParser.shortcode("https://www.instagram.com/reel/DAbc-_9/"))
        assertEquals("DAbc", LinkParser.shortcode("https://www.instagram.com/reels/DAbc"))
        assertEquals("Xyz", LinkParser.shortcode("https://www.instagram.com/tv/Xyz/"))
        assertEquals("Xyz", LinkParser.shortcode("https://www.instagram.com/some.user/p/Xyz/"))
    }

    @Test fun `share links are followed, not read`() {
        val url = "https://www.instagram.com/share/p/BAJk3x9Qz/"
        assertTrue(LinkParser.isShareLink(url))
        assertNull(LinkParser.shortcode(url))
    }

    @Test fun `stories and profiles are not posts`() {
        assertTrue(LinkParser.isStory("https://www.instagram.com/stories/someone/3412345678901234567/"))
        assertNull(LinkParser.shortcode("https://www.instagram.com/someone/"))
        assertNull(LinkParser.findUrl("no link here"))
        assertFalse(LinkParser.isShareLink("https://www.instagram.com/p/abc/"))
    }

    @Test fun `media pk is the shortcode read in base64`() {
        assertEquals("0", LinkParser.mediaPk("A"))
        assertEquals("1", LinkParser.mediaPk("B"))
        assertEquals("64", LinkParser.mediaPk("BA"))
        assertEquals("63", LinkParser.mediaPk("_"))
        // 11 characters is 66 bits: beyond a Long's sign bit, so this checks the BigInteger path.
        assertEquals("73786976294838206463", LinkParser.mediaPk("___________"))
        // A private post's 28 trailing characters are not part of the id.
        assertEquals(LinkParser.mediaPk("Bx"), LinkParser.mediaPk("Bx" + "A".repeat(27) + "Z"))
    }
}
