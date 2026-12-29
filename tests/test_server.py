"""Run against loopback with upstream services mocked."""

from http.client import HTTPConnection
import json
from threading import Thread
import unittest
from unittest.mock import patch

from pulse import server


class CacheTests(unittest.TestCase):
    def test_outage_preserves_sample_time(self):
        cache = server.Cache()
        with patch.object(server.time, "monotonic", return_value=0) as clock:
            original = cache.get(("news",), 10, lambda: ["item"])
            self.assertIs(cache.get(("news",), 10, lambda: None), original)
            clock.return_value = 11
            with patch("builtins.print"):
                result = cache.get(("news",), 10, lambda: [])
            self.assertEqual(result, dict(original, failed=True))
            clock.return_value = 22
            self.assertFalse(cache.get(("news",), 10, lambda: ["new"])["failed"])

    def test_snapshot_escaping(self):
        payload = {"title": "</script><script>untrusted</script>"}
        script = server.bootstrap(payload)
        self.assertNotIn("<", script)
        self.assertEqual(json.loads(script.split("=", 1)[1].strip()[:-1]), payload)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        httpd = self.enterContext(server.local_server(0))
        thread = Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(httpd.shutdown)
        self.port = httpd.server_port
        self.headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        self.enterContext(patch.object(server, "FEEDS", server.Cache()))

    def request(self, path, body=None, headers=None):
        client = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            client.request("GET" if body is None else "POST", path, body, headers or {})
            with client.getresponse() as response:
                return response.status, response.read()
        finally:
            client.close()

    def test_assets_and_origin(self):
        for path in (*server.ASSETS, "/snapshot.js"):
            self.assertEqual(self.request(path)[0], 200, path)
        for path in ("/.git/config", "/pulse/server.py", "/../", "/api/feed"):
            self.assertEqual(self.request(path)[0], 404, path)
        self.assertEqual(self.request("/", headers={"Host": "example.org"})[0], 403)
        self.assertEqual(self.request("/api/stocks?symbols=!!!")[0], 400)

    @patch.object(server.rss, "fetch_feed")
    def test_feed_requires_same_origin_json(self, fetch):
        for headers, code in [({}, 403), (dict(self.headers, Origin="https://example.org"), 403),
                              ({"Origin": self.headers["Origin"]}, 415)]:
            self.assertEqual(self.request("/api/feed", "{}", headers)[0], code)
        for body in ["[]", "invalid", '{"url":"file:///"}', '{"url":null}', "A" * 4097]:
            self.assertEqual(self.request("/api/feed", body, self.headers)[0], 400)
        fetch.assert_not_called()

    @patch.object(server.rss, "fetch_feed")
    def test_subscription_cache(self, fetch):
        url = "https://example.org/feed.xml"
        fetch.return_value = {"title": "source", "items": []}
        for _ in range(2):
            status, data = self.request("/api/feed", json.dumps({"url": url}), self.headers)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(data)["data"], fetch.return_value)
        fetch.assert_called_once_with(url)
        self.assertNotIn(url.encode(), self.request("/snapshot.js")[1])

    @patch.object(server, "CACHE", server.Cache())
    @patch.object(server, "fetch_events", return_value=[{"title": "CPI"}])
    @patch.object(server, "fetch_earnings", return_value=None)
    def test_calendar_routes(self, earnings, events):
        for _ in range(2):
            calendar = json.loads(self.request("/api/calendar")[1])
            self.assertEqual(calendar["data"], [{"title": "CPI"}])
            rows = json.loads(self.request("/api/earnings?symbols=00700.HK,AAPL,AAPL")[1])
            self.assertEqual(len(rows), 1)
            self.assertIsNone(rows[0]["event"])
            self.assertFalse(rows[0]["failed"])
        self.assertEqual(self.request("/api/earnings?symbols=INVALID!")[0], 400)
        earnings.assert_called_once_with("AAPL")
        events.assert_called_once_with()
