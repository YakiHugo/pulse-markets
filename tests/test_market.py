"""Offline checks using synthetic Tencent responses."""

import json
import unittest
from io import BytesIO
from unittest.mock import Mock, patch

from pulse import market


def quote(key="usAAPL", code="AAPL.OQ", price="12"):
    fields = [""] * 76
    fields[0], fields[30] = {
        "us": ("200", "2024-07-01 12:34:56"),
        "hk": ("100", "2024/07/01 12:34:56"),
        "sh": ("1", "20240701123456"),
    }[key[:2]]
    fields[1:6] = ["示例", code, price, "10", "11"]
    fields[32:35] = ["20", "13", "9"]
    fields[37] = "2.5"
    return f'v_{key}="{"~".join(fields)}";\n'.encode("gbk")


def history(key, series="qfqday"):
    data = [["2024-07-01", "11", "12", "13", "9", "123", "extra"]]
    return json.dumps({"data": {key: {series: data}}}).encode()


def direct(key, seconds, load):
    try:
        return {"data": load(), "failed": False, "at": "sample"}
    except (OSError, ValueError):
        return {"failed": True}


class SymbolsTest(unittest.TestCase):
    def test_aliases_and_order(self):
        self.assertEqual(
            market.symbols("700, usAAPL,HK00700,700.hk,US-AAPL,msft.oq,600519,sh600519"),
            ["00700.HK", "AAPL", "MSFT", "600519.SH"],
        )
        for raw, expected in [
            ("USAB", "USAB"), ("usab", "USAB"), ("usUSAB", "USAB"),
            ("ABC.D", "ABC.D"), ("abc.n", "ABC"), ("abc.us", "ABC"),
            ("501234", "501234.SH"), ("301234", "301234.SZ"),
            ("001234", "001234.SZ"), ("sz001234", "001234.SZ"),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(market.symbol(raw), expected)
                self.assertEqual(market.symbol(expected), expected)

    def test_bounds_before_deduplication(self):
        self.assertEqual(market.LIMIT, 24)
        self.assertEqual(market.symbols(",".join(["AAPL"] * 24)), ["AAPL"])
        for raw in ["AAPL," * 24 + "AAPL", " " * 500 + "A", "AAPL,", " ", "A&B",
                    "AAPL?x", "123456", "1234567", "ABCDEFGHI", "ABC.N.US"]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                market.symbols(raw)

    def test_quote_timezone(self):
        for timestamp, market_id, expected in [
            ("2024-01-10 10:05:00", "US", "2024-01-10T10:05:00-05:00"),
            ("2024-07-10 10:05:00", "US", "2024-07-10T10:05:00-04:00"),
            ("2024/01/10 10:05:00", "HK", "2024-01-10T10:05:00+08:00"),
            ("20240110100500", "CN", "2024-01-10T10:05:00+08:00"),
            ("20241310100500", "CN", None), (None, "US", None), ("", "other", None),
        ]:
            self.assertEqual(market.quote_time(timestamp, market_id), expected)


class MarketTest(unittest.TestCase):
    def setUp(self):
        self.cache = Mock()
        self.cache.get.side_effect = direct
        self.request = self.enterContext(patch.object(market, "urlopen"))

    def test_no_requests_for_empty_or_invalid_input(self):
        self.assertEqual(market.stock_data([], self.cache), [])
        for names in [["AAPL&foo"], ["MSFT"] * 25]:
            with self.assertRaises(ValueError):
                market.stock_data(names, self.cache)
        self.cache.get.assert_not_called()

    def test_mixed_batch_and_frontend_contract(self):
        def respond(url, timeout):
            self.assertGreater(timeout, 0)
            if url == "https://qt.gtimg.cn/q=usAAPL,hk00700,sh600519":
                return BytesIO(quote("sh600519", "600519") + quote() + quote("hk00700", "00700"))
            key = url.split("param=")[1].split(",")[0]
            self.assertIn(key, {"usAAPL.OQ", "hk00700", "sh600519"})
            return BytesIO(history(key))

        self.request.side_effect = respond
        names = ["AAPL", "00700.HK", "600519.SH"]
        rows = market.stock_data(names, self.cache)
        self.assertEqual([row["symbol"] for row in rows], names)
        self.assertEqual(rows[0], {
            "symbol": "AAPL", "name": "示例", "market": "US", "currency": "USD",
            "price": 12, "prev_close": 10, "open": 11, "high": 13, "low": 9,
            "turnover": 2.5, "change_pct": 20, "time": "2024-07-01T12:34:56-04:00",
            "at": "sample", "failed": False, "barsFailed": False,
            "bars": [["2024-07-01", 12, 11, 13, 9, 123]],
            "metrics": {
                "date": "2024-07-01", "close": 12, "volume": 123, "intraday": None,
                "ma50": None, "rvol20": None, "ret1": None, "ret5": None, "ret20": None,
                "note": "日线可能含盘中值。RVOL20 为当日累计量除以前 20 日均量，未按时段折算。",
            },
        })
        self.assertEqual([r["currency"] for r in rows], ["USD", "HKD", "CNY"])
        self.assertEqual([r["turnover"] for r in rows], [2.5, 2.5, 25000])
        self.assertCountEqual([call.args[:2] for call in self.cache.get.call_args_list], [
            (("quotes", tuple(names)), 10), (("bars", "usAAPL"), 900),
            (("bars", "hk00700"), 900), (("bars", "sh600519"), 900),
        ])

    def test_missing_or_bad_price_skips_history(self):
        for price in ["", "0", "-3", "NaN", "Infinity"]:
            self.request.return_value = BytesIO(quote(price=price) + b'v_usMSFT="short";')
            self.assertEqual(market.stock_data(["AAPL", "MSFT"], self.cache), [
                {"symbol": "AAPL", "failed": True, "metrics": None},
                {"symbol": "MSFT", "failed": True, "metrics": None},
            ])
        self.assertEqual(self.request.call_count, 5)

    def test_history_failure_keeps_quote_and_other_symbols(self):
        def respond(url, timeout):
            if "qt.gtimg.cn" in url:
                return BytesIO(quote() + quote("usMSFT", "MSFT.OQ"))
            if "usAAPL.OQ" in url:
                raise TimeoutError
            return BytesIO(history("usMSFT.OQ", "day"))

        self.request.side_effect = respond
        first, second = market.stock_data(["AAPL", "MSFT"], self.cache)
        self.assertEqual((first["failed"], first["barsFailed"], first["bars"]), (False, True, []))
        self.assertIsNone(first["metrics"])
        self.assertFalse(second["barsFailed"])
        self.assertEqual(len(second["bars"]), 1)
        self.assertEqual(second["metrics"]["close"], 12)

    def test_failed_refresh_preserves_snapshot(self):
        self.request.return_value = BytesIO(quote())
        self.cache.get.side_effect = [
            {"data": market._quotes(["usAAPL"]), "failed": True, "at": "previous"},
            {"data": [["2024-06-28", 10, 11, 12, 9, 4]], "failed": True},
        ]
        row, = market.stock_data(["AAPL"], self.cache)
        self.assertTrue(row["failed"] and row["barsFailed"])
        self.assertEqual(row["at"], "previous")
        self.assertEqual(row["bars"][0][0], "2024-06-28")

    def test_invalid_listing_cannot_change_url(self):
        for code in ("AAPL.OQ&param=bad", "MSFT.OQ"):
            self.request.return_value = BytesIO(quote(code=code))
            row, = market.stock_data(["AAPL"], self.cache)
            self.assertTrue(row["barsFailed"])
        self.assertEqual(self.request.call_count, 2)

    def test_hk_fallback_ignores_unrelated_series(self):
        self.request.side_effect = [
            BytesIO(quote("hk00700", "00700")),
            BytesIO(history("usAAPL.OQ")),
            BytesIO(history("hk00700", "day")),
        ]
        row, = market.stock_data(["00700.HK"], self.cache)
        self.assertFalse(row["barsFailed"])
        self.assertIn("/hkfqkline/", self.request.call_args_list[1].args[0])
        self.assertIn("/fqkline/", self.request.call_args_list[2].args[0])

    def test_bad_bars_and_discontinuous_history(self):
        good = ["2024-07-01", 11, 12, 13, 9, 123]
        broken = [None, [], ["bad", 1, 1, 1, 1, 1], good[:2] + [0, 2, 1, 2]]
        self.assertEqual(market._daily(broken + [good]), [["2024-07-01", 12, 11, 13, 9, 123]])
        self.assertEqual(market._daily([good, good]), [])
        self.assertEqual(market._daily([["2020-01-01", *good[1:]], good]), [])

    def test_missing_volume_preserves_close(self):
        for extra in ([], [None], ["NaN"], [-1]):
            row = ["2024-07-01", 11, 12, 13, 9, *extra]
            self.assertEqual(market._daily([row]), [["2024-07-01", 12, 11, 13, 9, None]])
