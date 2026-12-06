package app.instasaver

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MediaParserTest {

    @Test fun `api carousel keeps order and picks the largest version`() {
        val item = JSONObject(
            """
            {"media_type":8,"user":{"username":"alice"},"caption":{"text":"hello"},
             "carousel_media":[
               {"media_type":1,"image_versions2":{"candidates":[
                  {"url":"https://cdn/small.jpg","width":320,"height":320},
                  {"url":"https://cdn/big.jpg","width":1080,"height":1080}]}},
               {"media_type":2,"video_versions":[
                  {"url":"https://cdn/v720.mp4","width":720,"height":1280},
                  {"url":"https://cdn/v480.mp4","width":480,"height":854}],
                "image_versions2":{"candidates":[{"url":"https://cdn/cover.jpg","width":1080,"height":1920}]}}
             ]}
            """,
        )
        val post = MediaParser.fromApiItem(item, "CODE")!!
        assertEquals("alice", post.owner)
        assertEquals("hello", post.caption)
        assertEquals(listOf(MediaItem("https://cdn/big.jpg", false), MediaItem("https://cdn/v720.mp4", true)), post.items)
    }

    @Test fun `api single video with a null caption`() {
        val item = JSONObject(
            """{"media_type":2,"caption":null,"user":{"username":"bob"},
                "video_versions":[{"url":"https://cdn/r.mp4","width":1080,"height":1920}]}""",
        )
        val post = MediaParser.fromApiItem(item, "R")!!
        assertNull(post.caption)
        assertEquals(listOf(MediaItem("https://cdn/r.mp4", true)), post.items)
    }

    @Test fun `graphql sidecar`() {
        val media = JSONObject(
            """
            {"__typename":"XDTGraphSidecar","owner":{"username":"carol"},
             "edge_media_to_caption":{"edges":[{"node":{"text":"cap"}}]},
             "display_url":"https://cdn/first-cover.jpg",
             "edge_sidecar_to_children":{"edges":[
               {"node":{"is_video":false,"display_url":"https://cdn/a.jpg",
                        "display_resources":[{"src":"https://cdn/a640.jpg","config_width":640},
                                             {"src":"https://cdn/a1080.jpg","config_width":1080}]}},
               {"node":{"is_video":true,"video_url":"https://cdn/b.mp4","display_url":"https://cdn/b.jpg"}}
             ]}}
            """,
        )
        val post = MediaParser.fromGraphql(media, "S")!!
        assertEquals("carol", post.owner)
        assertEquals("cap", post.caption)
        assertEquals(listOf(MediaItem("https://cdn/a1080.jpg", false), MediaItem("https://cdn/b.mp4", true)), post.items)
    }

    @Test fun `graphql single photo without caption`() {
        val media = JSONObject("""{"is_video":false,"display_url":"https://cdn/p.jpg","owner":{"username":"d"},"edge_media_to_caption":{"edges":[]}}""")
        val post = MediaParser.fromGraphql(media, "P")!!
        assertNull(post.caption)
        assertEquals(listOf(MediaItem("https://cdn/p.jpg", false)), post.items)
    }

    @Test fun `embed page with contextJSON`() {
        val ctx = JSONObject().put(
            "gql_data",
            JSONObject().put(
                "shortcode_media",
                JSONObject("""{"is_video":true,"video_url":"https://cdn/e.mp4?a=1&b=2","owner":{"username":"eve"}}"""),
            ),
        ).toString()
        // The page holds that JSON as a JSON string value inside a script.
        val html = """<html><script>s.handle({"contextJSON":${JSONObject.quote(ctx)},"x":1});</script></html>"""
        val post = MediaParser.fromEmbedHtml(html, "E")!!
        assertEquals("eve", post.owner)
        assertEquals(listOf(MediaItem("https://cdn/e.mp4?a=1&b=2", true)), post.items)
    }

    @Test fun `embed page photo falls back to the largest srcset image`() {
        val html = """
            <a class="UsernameText" href="#">frank</a>
            <img class="EmbeddedMediaImage" alt="x" src="https://cdn/s.jpg?a=1&amp;b=2"
                 srcset="https://cdn/s640.jpg?a=1&amp;b=2 640w,https://cdn/s1080.jpg?a=1&amp;b=2 1080w" />
        """
        val post = MediaParser.fromEmbedHtml(html, "F")!!
        assertEquals("frank", post.owner)
        assertEquals(listOf(MediaItem("https://cdn/s1080.jpg?a=1&b=2", false)), post.items)
    }

    @Test fun `embed page of a video without data yields nothing rather than its cover`() {
        val html = """<img class="EmbeddedMediaImage" src="https://cdn/cover.jpg"><script>{"is_video":true}</script>"""
        assertNull(MediaParser.fromEmbedHtml(html, "V"))
    }

    @Test fun `embed page with nothing usable`() {
        assertNull(MediaParser.fromEmbedHtml("<html>login</html>", "N"))
    }
}
