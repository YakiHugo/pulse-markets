"""公开快讯的离线契约测试。"""

import unittest
from unittest.mock import patch

from pulse import news


EQN = {
    "url": "https://eqn.news/main/1", "time": "2024-01-01T00:00:00.123Z",
    "channels": ["main"], "zh": "*比特币\u202e交易量上升\n\n*成交额创月内新高",
    "source_url": "javascript:alert(1)",
}
WSCN = {
    "uri": "https://wallstreetcn.com/livenews/42", "display_time": 1704067200,
    "content_text": "央行公布利率决定。政策利率持平。", "score": 2,
}


def fetch(eqn, wscn):
    feeds = {
        "方程式新闻": {"items": eqn},
        "华尔街见闻": {"code": 20000, "data": {"items": wscn}},
    }
    with patch.object(news, "_read", side_effect=feeds.__getitem__):
        return news.fetch_news()


class MonitorNewsTest(unittest.TestCase):
    def test_merge_and_normalize(self):
        first, second = fetch([EQN, EQN], [WSCN])
        self.assertEqual(first, {
            "time": "2024-01-01T08:00:00.123+08:00", "title": "比特币交易量上升",
            "detail": "成交额创月内新高", "source": "方程式新闻",
            "url": EQN["url"], "category": "加密", "important": True,
        })
        self.assertEqual(second["time"], "2024-01-01T08:00:00.000+08:00")
        self.assertEqual(second["title"], "央行公布利率决定。")
        self.assertEqual(second["detail"], "政策利率持平。")
        self.assertEqual(second["category"], "宏观")
        self.assertIs(second["important"], True)

    def test_invalid_items_and_monitor_noise(self):
        rows = [
            None, {}, dict(EQN, zh=None), dict(EQN, time="2024-01-01T00:00:00"),
            dict(EQN, url="https://eqn.news.evil/main/1"), dict(EQN, channels=["pricechange"]),
            dict(EQN, zh="&lt;script&gt;伪造消息&lt;/script&gt;"),
        ]
        with self.assertRaises(RuntimeError):
            fetch(rows, [dict(WSCN, uri="javascript:alert(1)"), dict(WSCN, display_time=10**30)])
        older = dict(EQN, channels=["major"], zh="🟢 [BTCUSDT] 上涨 4%")
        newer = dict(older, url="https://eqn.news/monitor/2", time="2024-01-01T00:01:00Z",
                     zh="🟢 [BTCUSDT] 上涨 6%")
        self.assertEqual(fetch(rows + [older, newer], []), fetch([newer], []))

    def test_sorted_bounded_output(self):
        rows = [dict(WSCN, title=f"公司业绩公告{i} " + "新" * 120,
                     uri=f"https://wallstreetcn.com/livenews/{i}", display_time=1704067200 + i)
                for i in range(1, 81)]
        items = fetch([], rows)
        self.assertEqual(len(items), 60)
        self.assertTrue(items[0]["url"].endswith("/80"))
        self.assertEqual(items[0]["category"], "公司")
        self.assertLessEqual(len(items[0]["title"]), 64)
        self.assertLessEqual(len(items[0]["detail"]), 110)

    def test_partial_and_total_failure(self):
        def read(source):
            if source == "华尔街见闻":
                raise TimeoutError()
            return {"items": [EQN]}

        with patch.object(news, "_read", side_effect=read):
            self.assertEqual(news.fetch_news()[0]["source"], "方程式新闻")
        with self.assertRaises(RuntimeError):
            fetch([], [])
        with patch.object(news, "_read", side_effect=ValueError()), self.assertRaises(RuntimeError):
            news.fetch_news()

    @patch.object(news, "HTTPSConnection")
    def test_no_redirects_or_unbounded_responses(self, connection):
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status = 302
        with self.assertRaises(OSError):
            news._read("方程式新闻")
        response.read.assert_not_called()
        response.status = 200
        response.read.return_value = b"x" * (news._MAX_BYTES + 1)
        with self.assertRaisesRegex(ValueError, "过大"):
            news._read("方程式新闻")
        response.read.assert_called_once_with(news._MAX_BYTES + 1)
