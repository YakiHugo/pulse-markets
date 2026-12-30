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
        self.assertNotIn("estimate", event)

    def test_current_quarter_consensus_and_prior_year(self):
        report = (
            "Report after market close. According to Zacks Investment Research, based on  10 "
            "analysts' forecasts, the consensus EPS forecast for the quarter is $2.94. "
            " The reported EPS for the same quarter last year was $2.84."
        )
        event = self.fetch(announcement(report=report))
        self.urlopen.assert_called_once()
        self.assertIn("盘后", event["detail"])
        self.assertEqual(event["estimate"], {
            "eps": 2.94, "analysts": 10, "previous": 2.84, "provider": "Zacks Investment Research",
        })

    def test_negative_zero_and_missing_comparisons(self):
        for clause, forecast, prior, expected in (
            ("based on 6 analysts' forecasts, ", "$-0.7", "$-0.66", (-0.7, 6, -0.66)),
            ("based on 1 analyst’s forecast, ", "-$0.08", "$0", (-0.08, 1, 0)),
            ("based on N/A analysts' forecasts, ", "$0", "N/A", (0, None, None)),
            ("", "$1.25", None, (1.25, None, None)),
        ):
            report = (f"According to Zacks Investment Research, {clause}"
                      f"the consensus EPS forecast for the quarter is {forecast}.")
            if prior:
                report += f" The reported EPS for the same quarter last year was {prior}."
            with self.subTest(report=report):
                item = self.fetch(announcement(report=report))["estimate"]
                self.assertEqual((item["eps"], item["analysts"], item["previous"]), expected)

    def test_ambiguous_estimates_do_not_suppress_event(self):
        report = "According to Zacks Investment Research, the consensus EPS forecast for the quarter is $2."
        for text in (
            None, {}, "The reported EPS for the same quarter last year was $2.84.",
            report.replace("Zacks Investment Research", "another source"),
            report.replace("quarter", "year"), report.replace("EPS", "revenue"),
            report.replace("$2", "N/A"), report.replace("$2", "$2.5%"),
            report.replace("$2", "$2.5.3"), report + " " + report,
        ):
            with self.subTest(text=text):
                self.assertNotIn("estimate", self.fetch(announcement(report=text)))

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

    def test_reported_eps_and_same_quarter_forecast(self):
        rows = [
            dict(fiscalQtrEnd="Mar 2026", dateReported="4/30/2026", eps=-0.12, consensusForecast="-0.15"),
            dict(fiscalQtrEnd="Jun 2026", dateReported="7/30/2026", eps=0, consensusForecast="N/A"),
            dict(fiscalQtrEnd="Sep 2026", dateReported="invalid", eps=99, consensusForecast="0"),
        ]
        body = {"status": {"rCode": 200}, "data": {
            "symbol": "aapl", "earningsSurpriseTable": {"rows": rows},
        }}
        self.urlopen.return_value = BytesIO(json.dumps(body).encode())
        data = earnings.fetch_surprises("aapl")
        self.assertEqual(self.urlopen.call_args.args[0].full_url,
                         "https://api.nasdaq.com/api/company/AAPL/earnings-surprise")
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 8)
        self.assertEqual(data["rows"], [
            {"quarter": "Jun 2026", "date": "2026-07-30", "actual": 0, "consensus": None},
            {"quarter": "Mar 2026", "date": "2026-04-30", "actual": -0.12, "consensus": -0.15},
        ])
        self.urlopen.return_value = BytesIO(json.dumps(body).encode())
        with self.assertRaises(ValueError):
            earnings.fetch_surprises("MSFT")

    def test_surprises_skip_non_us_and_reject_oversized_response(self):
        with self.assertRaises(ValueError):
            earnings.fetch_surprises("00700.HK")
        self.urlopen.assert_not_called()
        self.urlopen.return_value = BytesIO(b"x" * 65537)
        with self.assertRaises(ValueError):
            earnings.fetch_surprises("AAPL")
