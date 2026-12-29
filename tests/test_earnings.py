"""Nasdaq 公开财报日期的离线测试。"""

import json
import unittest
from datetime import datetime
from io import BytesIO
from unittest.mock import patch

from pulse import earnings


def announcement(symbol="AAPL", day="Feb 4, 2027", report=""):
    return {
        "status": {"rCode": 200},
        "data": {
            "announcement": f"Earnings announcement* for {symbol}: {day}",
            "reportText": report,
        },
    }


class EarningsTest(unittest.TestCase):
    def setUp(self):
        self.urlopen = self.enterContext(patch.object(earnings, "urlopen"))
        clock = self.enterContext(patch.object(earnings, "datetime", wraps=datetime))
        # UTC 已到 1 月 28 日，美东仍为 1 月 27 日。
        now = datetime.fromisoformat("2027-01-28T02:00:00+00:00")
        clock.now.side_effect = now.astimezone

    def fetch(self, body, symbol="AAPL"):
        self.urlopen.return_value = BytesIO(json.dumps(body).encode())
        return earnings.fetch_earnings(symbol)

    def test_estimated_event_and_public_link(self):
        event = self.fetch(announcement(), " aapl ")
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.nasdaq.com/api/analyst/AAPL/earnings-date")
        self.assertEqual(event["id"], "earnings-AAPL-2027-02-04")
        self.assertEqual(event["symbol"], "AAPL")
        self.assertEqual(event["date"], "2027-02-04")
        self.assertIsNone(event["time"])
        self.assertIn("预计", event["title"])
        self.assertIn("时间待定", event["detail"])
        self.assertEqual(event["category"], "财报")
        self.assertEqual(event["source"], "Nasdaq")
        self.assertEqual(event["url"], "https://www.nasdaq.com/market-activity/stocks/aapl/earnings")

    def test_eastern_today_and_imprecise_windows(self):
        for text, label in [("before market open", "盘前"), ("after market close", "盘后")]:
            row = announcement("MSFT", "Jan 27, 2027", f"Report earnings on 01/27/2027 {text}.")
            event = self.fetch(row, "MSFT")
            self.assertEqual(event["date"], "2027-01-27")
            self.assertIn(label, event["detail"])
            self.assertIsNone(event["time"])
        self.assertIsNone(self.fetch(announcement(day="Jan 26, 2027")))

    def test_uncovered_symbols_or_no_upcoming_date(self):
        self.assertIsNone(earnings.fetch_earnings("00700.HK"))
        self.urlopen.assert_not_called()
        status = {"rCode": 400, "bCodeMessage": [{"code": 1001, "errorMessage": "Symbol not exists."}]}
        self.assertIsNone(self.fetch({"status": status, "data": None}, "SPY"))
        self.assertIsNone(self.fetch({"status": {"rCode": 200}, "data": None}))
        self.assertIsNone(self.fetch({"status": {"rCode": 200}, "data": {"announcement": None}}))
        self.assertIsNone(self.fetch(announcement("BRK/B", ""), "BRK.B"))

    def test_failures_propagate(self):
        for row in (
            {"status": {"rCode": 503}, "data": None},
            announcement("MSFT"),
            announcement(day="Feb 30, 2027"),
            announcement(report="x" * 65536),
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.fetch(row)
        self.urlopen.return_value = BytesIO(b"not json")
        with self.assertRaises(ValueError):
            earnings.fetch_earnings("AAPL")
        self.urlopen.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            earnings.fetch_earnings("AAPL")

    def test_invalid_ticker_not_sent(self):
        with self.assertRaises(ValueError):
            earnings.fetch_earnings("AAPL/../../")
        self.urlopen.assert_not_called()
