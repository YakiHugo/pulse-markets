"""Offline fixtures only. No test connects to a server."""

import io
import socket
import ssl
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock, patch

from pulse import rss


URL = "https://feeds.example.org/news/feed?lang=en"


def parse(xml):
    return rss._parse(xml.encode(), URL)


def answer(ip):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    return family, socket.SOCK_STREAM, 6, "", (ip, 443)


class FeedParsing(unittest.TestCase):
    def test_rss_dates_details_and_order(self):
        data = parse("""<rss version="2.0"><channel><title>A &amp; B</title>
            <item><title>No date</title><link>/none</link></item>
            <item><title>Earlier</title><pubDate>Wed, 03 Jan 2024 12:00:00 +0530</pubDate>
              <link>http://example.org/a</link></item>
            <item><title>Later</title><pubDate>Wed, 03 Jan 2024 09:00:00 GMT</pubDate>
              <link>/b</link><description><![CDATA[<b>Sales</b> &amp; taxes
                <script>ignore()</script><br>up]]></description></item>
            <item><title>Bad date</title><pubDate>?</pubDate>
              <guid>https://example.org/c</guid></item>
        </channel></rss>""")
        self.assertEqual(data["title"], "A & B")
        first, second, third, fourth = data["items"]
        self.assertEqual(set(first), {"id", "url", "title", "time", "detail"})
        self.assertEqual(first["title"], "Later")
        self.assertEqual(first["url"], "https://feeds.example.org/b")
        self.assertEqual(first["detail"], "Sales & taxes up")
        self.assertEqual(first["time"], "2024-01-03T09:00:00+00:00")
        self.assertEqual(second["time"], "2024-01-03T06:30:00+00:00")
        self.assertIsNone(third["time"])
        self.assertIsNone(fourth["time"])

    def test_atom_links_xhtml_and_stable_id(self):
        xml = """<feed xmlns="http://www.w3.org/2005/Atom" xml:base="/articles/">
            <title>News</title><entry xml:base="daily/">
              <id>urn:example:1</id><title>Release</title>
              <published>invalid</published><updated>2024-02-01T08:30:00+08:00</updated>
              <link rel="self" href="ignore"/><link rel="alternate" href="release"/>
              <content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">
                <style>hidden</style><p>One</p><p>Two</p></div></content>
            </entry></feed>"""
        item, = parse(xml)["items"]
        self.assertEqual(item["url"], "https://feeds.example.org/articles/daily/release")
        self.assertEqual(item["detail"], "One Two")
        self.assertEqual(item["time"], "2024-02-01T00:30:00+00:00")
        self.assertTrue(item["id"])
        self.assertEqual(item["id"], parse(xml.replace("release", "changed"))["items"][0]["id"])

    def test_deduplicate_then_limit_newest(self):
        entries = "".join(f"""<item><title>{i}</title><guid>{i}</guid><link>/{i}</link>
            <pubDate>2024-02-01T00:00:{i:02d}Z</pubDate></item>""" for i in range(40))
        entries += """<item><title>A</title><link>/39</link><pubDate>2024-02-01T00:00:40Z</pubDate></item>
            <item><title>B</title><guid>38</guid><link>/alt</link>
            <pubDate>2024-02-01T00:00:41Z</pubDate></item>"""
        items = parse(f"<rss><channel>{entries}</channel></rss>")["items"]
        self.assertEqual([i["title"] for i in items], ["B", "A"] + [str(i) for i in range(37, 9, -1)])

    def test_bad_article_links_skipped(self):
        links = ["javascript:alert(1)", "file:///tmp", "https://user@site.org/", "//localhost/a",
                 "//127.0.0.1", "//0x7f000001", "https://[::1]", "https://bad.local/",
                 "https://example.com\\@example.org", "//host.localhost", "/keep"]
        entries = "".join(f"<item><title>A</title><link>{url}</link></item>" for url in links)
        item, = parse(f"<rss><channel>{entries}</channel></rss>")["items"]
        self.assertEqual(item["url"], "https://feeds.example.org/keep")

    def test_invalid_or_hostile_xml(self):
        dtd = '<!DOCTYPE rss [<!ENTITY x "text">]><rss><channel><title>&x;</title></channel></rss>'
        for body in (dtd.encode(), dtd.encode("utf-16"), b"<html/>", b"<rss/>", b"<rss>",
                     b"<rss>" * 42 + b"</rss>" * 42, b" " * (rss._MAX_BYTES + 1)):
            with self.assertRaises((ValueError, ET.ParseError)):
                rss._parse(body, URL)


class FeedNetwork(unittest.TestCase):
    @patch("socket.getaddrinfo")
    def test_invalid_feeds_rejected_before_dns(self, resolve):
        for url in ("http://example.org", "https://localhost", "https://127.1/",
                    "https://example.org:8443", "https://user:pass@example.org",
                    "https://example.org/path\r\n", "file:///etc", "ftp://example.org"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                rss.fetch_feed(url)
        resolve.assert_not_called()

    @patch("socket.socket")
    @patch("socket.getaddrinfo")
    def test_mixed_public_and_nonpublic_answers_fail_closed(self, resolve, sock):
        for ip in ("10.1.1.1", "127.0.0.1", "169.254.169.254", "198.18.0.1", "224.1.1.1",
                   "::1", "fc00::1", "fe80::1", "::ffff:127.0.0.1", "64:ff9b::a00:1"):
            resolve.return_value = [answer("1.1.1.1"), answer(ip)]
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                rss.fetch_feed(URL)
        sock.assert_not_called()

    @patch("socket.getaddrinfo", return_value=[answer("198.18.0.2")])
    def test_synthetic_dns_only_for_exact_presets(self, resolve):
        url = next(iter(rss.PRESETS))
        with patch.object(rss, "_download", return_value=b"<rss><channel/></rss>") as download:
            rss.fetch_feed(url)
            self.assertTrue(download.call_args.args[1])
        with self.assertRaises(ValueError):
            rss.fetch_feed(url + "?other")

    @patch("ssl.SSLContext.wrap_socket", autospec=True)
    @patch("socket.socket")
    @patch("socket.getaddrinfo")
    def test_pinned_address_and_tls_hostname(self, resolve, sock, wrap):
        resolve.side_effect = [[answer("1.1.1.1")], [answer("127.0.0.1")]]
        tls = wrap.return_value.__enter__.return_value
        tls.makefile.return_value = io.BytesIO(b"HTTP/1.1 200 OK\r\n\r\n<rss><channel/></rss>")
        self.assertEqual(rss.fetch_feed(URL)["items"], [])
        resolve.assert_called_once()
        sock.return_value.__enter__.return_value.connect.assert_called_once_with(("1.1.1.1", 443))
        context = wrap.call_args.args[0]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(wrap.call_args.kwargs["server_hostname"], "feeds.example.org")
        request = tls.sendall.call_args.args[0]
        self.assertIn(b"GET /news/feed?lang=en HTTP/1.1", request)
        self.assertIn(b"Host: feeds.example.org\r\n", request)

    @patch("ssl.SSLContext.wrap_socket", side_effect=ssl.SSLCertVerificationError())
    @patch("socket.socket")
    @patch("socket.getaddrinfo", return_value=[answer("1.1.1.1"), answer("8.8.8.8")])
    def test_bad_certificate_aborts_request(self, resolve, sock, wrap):
        with self.assertRaises(ssl.SSLCertVerificationError):
            rss.fetch_feed(URL)
        sock.assert_called_once()
        wrap.assert_called_once()

    def test_http_errors_redirects_size_and_compression(self):
        response = MagicMock(status=200, length=None)
        response.getheader.return_value = "identity"
        response.read.return_value = b"x" * (rss._MAX_BYTES + 1)
        with self.assertRaises(ValueError):
            rss._read(response)
        response.read.assert_called_once_with(rss._MAX_BYTES + 1)
        for status, encoding, length in ((301, "identity", 0), (403, "identity", 0),
                                         (200, "gzip", 0), (200, "identity", rss._MAX_BYTES + 1)):
            response.status, response.getheader.return_value, response.length = status, encoding, length
            with self.assertRaises(ValueError):
                rss._read(response)
        self.assertEqual(response.read.call_count, 1)

    def test_deadline_and_raw_read_budget(self):
        fake = MagicMock(spec=rss._FeedSocket, deadline=0, budget=5)
        with self.assertRaises(TimeoutError):
            rss._FeedSocket.recv_into(fake, bytearray(10))
        fake.deadline = float("inf")
        with patch("ssl.SSLSocket.recv_into", return_value=10):
            with self.assertRaises(ValueError):
                rss._FeedSocket.recv_into(fake, bytearray(10))


if __name__ == "__main__":
    unittest.main()
