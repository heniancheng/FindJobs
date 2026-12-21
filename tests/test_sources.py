import unittest
from unittest.mock import patch

from findjobs import sources


class SourcesTest(unittest.TestCase):
    def test_reject_untrusted_addresses(self):
        for url in ("file:///etc/passwd", "https://mp.weixin.qq.com@localhost/",
                    "https://mp.weixin.qq.com:8080/", "https://localhost/"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                sources.validate_article_url(url)

    def test_discovery_keeps_listing_when_search_fails(self):
        page = '<a href="https://www.cdtc.edu.cn/info/1042/62095.htm">招聘公告</a>'
        with patch.object(sources, "fetch", return_value=page.encode()), \
             patch.object(sources, "search_links", side_effect=OSError("unavailable")):
            self.assertEqual(sources.discover(search=True),
                             ["https://www.cdtc.edu.cn/info/1042/62095.htm"])

    def test_wechat_body_and_attachment(self):
        page = ('<h1 id="activity-name">招聘</h1><span id="js_name">学校</span>'
                '<div id="js_content">岗位要求<a href="/jobs.xlsx">附件</a></div>')
        with patch.object(sources, "fetch", return_value=page.encode()):
            article = sources.read_article("https://mp.weixin.qq.com/s/example")
        self.assertEqual(article["status"], "read")
        self.assertEqual(article["organization"], "学校")
        self.assertEqual(article["attachments"], ["https://mp.weixin.qq.com/jobs.xlsx"])

    def test_domain_search_supplements_listing(self):
        direct = "https://rsc.scu.edu.cn/info/1102/3074.htm"
        extra = "https://rsc.scu.edu.cn/info/1102/3000.htm"

        def fetch(url, hosts):
            if url.startswith("https://www.bing.com/"):
                return (f"<rss><channel><item><link>{extra}</link></item>"
                        "<item><link>https://example.org/other.htm</link></item>"
                        "</channel></rss>").encode()
            return f'<meta charset="utf-8"><a href="{direct}">招聘公告</a>'.encode()

        with patch.object(sources, "fetch", side_effect=fetch):
            self.assertEqual(sources.discover(search=True), [direct, extra])
