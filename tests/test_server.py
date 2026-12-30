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

    @patch.object(server, "CACHE", server.Cache())
    @patch.object(server.market, "stock_data")
    def test_sectors_keep_last_good_table_during_outage(self, fetch):
        fetch.return_value = [
            {"symbol": name, "bars": [["2024-07-01", 100, 100, 100, 100, 5]]}
            for name in ("SPY", "XLK")
        ]
        with patch.object(server.time, "monotonic", return_value=0) as clock:
            first = server.sector_data()
            self.assertFalse(first["failed"])
            for stocks in (fetch.return_value[1:], []):
                clock.return_value += 301
                fetch.return_value = stocks
                with patch("builtins.print"):
                    self.assertEqual(server.sector_data(), dict(first, failed=True))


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

    @patch.object(server, "CACHE", server.Cache())
    @patch.object(server.market, "_history")
    @patch.object(server.market, "_quotes")
    def test_sector_and_watchlist_batch_share_history(self, quotes, history):
        item = dict.fromkeys(server.market._FIELDS)
        item.update(price=110, market="US", quote_time="2024-07-02 16:00:01")
        quotes.side_effect = lambda keys: {key: dict(item, code=key[2:]) for key in keys}
        history.return_value = [["2024-07-01", 100, 100, 100, 100, 5],
                                ["2024-07-02", 110, 110, 110, 110, 7]]
        for _ in range(2):
            status, body = self.request("/api/sectors")
            self.assertEqual(status, 200)
            table = json.loads(body)["data"]
            self.assertEqual(len(table["rows"]), 11)
            self.assertEqual(table["benchmark"]["symbol"], "SPY")
            self.assertEqual(table["asOf"], "2024-07-02")
        quotes.assert_called_once()
        status, body = self.request("/api/stocks?symbols=XLK,SPY,XLK")
        self.assertEqual(status, 200)
        items = json.loads(body)
        self.assertEqual([item["symbol"] for item in items], ["XLK", "SPY"])
        self.assertEqual(items[0]["metrics"]["ret1"], 10)
        self.assertEqual(history.call_count, 12)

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

    @patch.object(server, "CACHE", server.Cache())
    @patch.object(server, "fetch_surprises")
    def test_surprises_only_one_us_ticker_and_cached(self, fetch):
        for query in ("", "symbol=", "symbol=00700.HK", "symbol=AAPL,AAPL", "symbol=../",
                      "symbol=AAPL&symbol=MSFT", "symbol=" + "%20" * 25 + "MSFT"):
            self.assertEqual(self.request("/api/surprises?" + query)[0], 400)
        fetch.assert_not_called()
        fetch.return_value = {"symbol": "AAPL", "rows": [], "url": "https://www.nasdaq.com/"}
        for name in ("aapl", "AAPL"):
            status, body = self.request("/api/surprises?symbol=" + name)
            self.assertEqual(status, 200)
            result = json.loads(body)
            self.assertTrue(result["at"])
            self.assertFalse(result["failed"])
            self.assertEqual(result["data"], fetch.return_value)
        fetch.assert_called_once_with("AAPL")
