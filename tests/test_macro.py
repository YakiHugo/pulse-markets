"""宏观公开数据适配器的离线测试。"""

import json
import unittest
from datetime import datetime
from io import BytesIO
from unittest.mock import patch

from pulse import macro


def fetch(key, response):
    with patch.object(macro, "urlopen", return_value=BytesIO(json.dumps(response).encode())):
        return macro.fetch_macro(key)


def bls(rows):
    data = [{"year": year, "period": period, "value": value} for year, period, value in rows]
    return {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"data": data}]}}


class MacroTest(unittest.TestCase):
    def test_spread_is_in_basis_points_and_skips_holidays(self):
        body = (b"observation_date,T10Y2Y\n2024-07-05,0.34\n2024-07-04,\n"
                b"2024-07-03,.\n2024-07-02,-0.25\n2024-07-01,0.00\n")
        with patch.object(macro, "urlopen", return_value=BytesIO(body)) as request:
            data = macro.fetch_macro("t10y2y")
        self.assertIn("fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y&cosd=",
                      request.call_args.args[0].full_url)
        self.assertEqual(macro.MACRO["t10y2y"]["unit"], "bp")
        self.assertEqual(data["url"], "https://fred.stlouisfed.org/series/T10Y2Y")
        self.assertEqual(data["points"], [["2024-07-01", 0], ["2024-07-02", -25], ["2024-07-05", 34]])

    def test_wrong_or_empty_spread_rejected(self):
        for body in (b"observation_date,DGS10\n2024-07-01,4.35\n",
                     b"observation_date,T10Y2Y\n2024-07-01,NaN\n", b"x" * 65537):
            with patch.object(macro, "urlopen", return_value=BytesIO(body)), self.assertRaises(ValueError):
                macro.fetch_macro("t10y2y")

    def test_exchange_dates_and_missing_quotes(self):
        # 伦敦夏令时午夜对应 UTC 前一天 23 时。
        start = datetime.fromisoformat("2026-06-01T23:00:00+00:00").timestamp()
        result = {
            "meta": {"exchangeTimezoneName": "Europe/London"},
            "timestamp": [start, start + 86400, start + 172800, start + 180000],
            "indicators": {"quote": [{"close": [6.7, None, 6.71, 6.72]}]},
        }
        data = fetch("usdcny", {"chart": {"result": [result]}})
        self.assertEqual(data["points"], [["2026-06-02", 6.7], ["2026-06-04", 6.72]])
        self.assertTrue(data["url"].startswith("https://finance.yahoo.com/"))

    def test_cpi_requires_same_month_last_year(self):
        response = bls([
            ("2026", "M11", "336.040"), ("2026", "M10", "335.200"),
            ("2025", "M13", "320.000"), ("2025", "M11", "324.122"),
            ("2025", "M10", "-"), ("2025", "M09", "324.800"),
        ])
        self.assertEqual(fetch("cpi", response)["points"], [["2026-11-01", 3.7]])

    def test_unemployment_latest_60_months(self):
        response = bls([(str(2025 - i // 12), f"M{12 - i % 12:02}", "4") for i in range(61)])
        points = fetch("unrate", response)["points"]
        self.assertEqual(len(points), 60)
        self.assertEqual(points[0], ["2021-01-01", 4.0])
        self.assertEqual(points[-1], ["2025-12-01", 4.0])
        self.assertIsInstance(points[-1][1], float)

    def test_failed_or_empty_response_raises(self):
        with self.assertRaises(ValueError):
            fetch("us10y", {"chart": {"result": None}})
        with self.assertRaises(ValueError):
            fetch("unrate", {"status": "REQUEST_FAILED"})
        with self.assertRaises(ValueError):
            fetch("cpi", bls([("2026", "M01", "300")]))
