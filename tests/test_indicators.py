"""Synthetic daily series, including incomplete sessions and gaps."""

from datetime import date, timedelta
import unittest

from pulse import indicators


def series(symbol, last=100):
    bars = []
    day = date(2024, 7, 1)
    while len(bars) < 50:
        if day.weekday() < 5:
            bars.append([day.isoformat(), 100, 100, 100, 100, 10])
        day += timedelta(days=1)
    bars[-1][1] = last
    bars[-1][5] = 25
    return {"symbol": symbol, "bars": bars}


class MetricsTest(unittest.TestCase):
    def test_windows_include_latest_close_but_exclude_latest_volume_from_baseline(self):
        bars = series("AAPL", 110)["bars"]
        bars[-6][1] = 125
        bars[-21][1] = 88
        bars[-22][5] = 500
        data = indicators.stock_metrics(bars, "2024-09-20T18:00:00-04:00", "US")
        self.assertEqual((data["ret1"], data["ret5"], data["ret20"]), (10, -12, 25))
        self.assertEqual(data["ma50"], 100.46)
        self.assertEqual(data["rvol20"], 2.5)
        self.assertEqual(data["volume"], 25)
        self.assertFalse(data["intraday"])

    def test_short_history_and_zero_volume(self):
        bars = series("AAPL")["bars"][-21:]
        for bar in bars[:-1]:
            bar[5] = 0
        self.assertIsNone(indicators.stock_metrics([], None, "US"))
        self.assertIsNone(indicators.stock_metrics(bars, None, "US")["rvol20"])
        data = indicators.stock_metrics(bars[-20:], None, "US")
        self.assertEqual(data["ret5"], 0)
        for field in ("ret20", "ma50", "rvol20"):
            self.assertIsNone(data[field])

    def test_volume_gap_only_affects_volume_ratio(self):
        bars = series("AAPL", 110)["bars"]
        bars[-6][5] = None
        data = indicators.stock_metrics(bars, None, "US")
        self.assertEqual(data["ret5"], 10)
        self.assertEqual(data["ma50"], 100.2)
        self.assertIsNone(data["rvol20"])

    def test_intraday_flag_uses_local_time_of_bar_fetch(self):
        bars = [["2024-07-01", 100, 100, 100, 100, 10]]
        for market, fetched, partial in (
            ("US", "2024-07-02T03:59:00+08:00", True),
            ("US", "2024-07-02T04:00:00+08:00", False),
            ("HK", "2024-07-01T15:15:00+08:00", True),
            ("CN", "2024-07-01T15:15:00+08:00", False),
            ("US", None, None),
        ):
            with self.subTest(market=market, fetched=fetched):
                self.assertIs(indicators.stock_metrics(bars, fetched, market)["intraday"], partial)


class SectorsTest(unittest.TestCase):
    def test_relative_percentage_points_and_ties(self):
        stocks = [series("SPY", 102), series("XLK", 98), series("XLB", 105), series("XLV", 105)]
        data = indicators.sector_table(stocks)
        self.assertEqual(len(data["rows"]), 11)
        first, second, third, *rest = data["rows"]
        self.assertEqual(first["closes"], [100] * 19 + [105])
        for n in (1, 5, 20):
            self.assertEqual(first[f"rel{n}"], 3)
            self.assertEqual(third[f"rel{n}"], -4)
            self.assertEqual([item[f"rank{n}"] for item in (first, second, third)], [1, 1, 3])
            self.assertTrue(all(item[f"rank{n}"] is None and item["failed"] for item in rest))

    def test_missing_one_base_date_does_not_shift_other_windows(self):
        sector = series("XLF", 101)
        del sector["bars"][-6]
        table = indicators.sector_table([series("SPY", 102), sector])
        row = next(row for row in table["rows"] if row["symbol"] == "XLF")
        self.assertEqual((row["rel1"], row["rel20"]), (-1, -1))
        for field in ("ret5", "rel5", "rank5", "ma50", "rvol20"):
            self.assertIsNone(row[field])

    def test_stale_or_absent_benchmark_does_not_generate_ranks(self):
        sector = series("XLE", 108)
        for stocks in ([sector], [dict(series("SPY"), barsFailed=True), sector]):
            table = indicators.sector_table(stocks)
            self.assertTrue(table["benchmark"]["failed"])
            self.assertTrue(all(row["rank20"] is None for row in table["rows"]))
            self.assertEqual(next(row for row in table["rows"] if row["symbol"] == "XLE")["close"], 108)

    def test_benchmark_gap_does_not_lengthen_five_day_window(self):
        spy = series("SPY")
        del spy["bars"][-6]
        table = indicators.sector_table([spy, series("XLE", 105)])
        row = next(row for row in table["rows"] if row["symbol"] == "XLE")
        self.assertIsNone(table["benchmark"]["ret5"])
        self.assertIsNone(row["rank5"])
        self.assertEqual(row["rel20"], 5)

    def test_excludes_in_progress_day_and_requires_same_end_date(self):
        spy = dict(series("SPY", 110), metrics={"intraday": True})
        missing = series("XLF")
        del missing["bars"][-2]
        data = indicators.sector_table([spy, series("XLI", 120), missing])
        rows = {row["symbol"]: row for row in data["rows"]}
        self.assertEqual(data["asOf"], spy["bars"][-2][0])
        self.assertEqual(rows["XLI"]["close"], 100)
        self.assertEqual(rows["XLI"]["rel1"], 0)
        self.assertIsNone(rows["XLF"]["rank1"])
        self.assertTrue(rows["XLF"]["failed"])
