"""Daily price and volume metrics derived from the dashboard's existing bars."""

from datetime import datetime, time, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo

SECTORS = {
    "XLB": "材料", "XLC": "通信服务", "XLE": "能源", "XLF": "金融",
    "XLI": "工业", "XLK": "信息技术", "XLP": "必需消费", "XLRE": "房地产",
    "XLU": "公用事业", "XLV": "医疗保健", "XLY": "可选消费",
}
WINDOWS = (1, 5, 20)
_EAST = timezone(timedelta(hours=8))


def _metrics(bars):
    """Input may include explicit gaps on the benchmark calendar."""
    last = bars[-1] if bars else None
    result = {
        "date": last[0] if last else None, "close": last[1] if last else None,
        "volume": last[5] if last else None, "ma50": None, "rvol20": None,
    }
    for n in WINDOWS:
        prior = bars[-n - 1] if len(bars) > n else None
        pct = (last[1] / prior[1] - 1) * 100 if last and prior and prior[1] > 0 else None
        result[f"ret{n}"] = round(pct, 6) if pct is not None and isfinite(pct) else None

    if len(bars) >= 50 and all(bars[-50:]):
        avg = sum(bar[1] for bar in bars[-50:]) / 50
        if isfinite(avg):
            result["ma50"] = round(avg, 6)
    if len(bars) >= 21 and all(bar and bar[5] is not None for bar in bars[-21:]):
        avg = sum(bar[5] for bar in bars[-21:-1]) / 20
        if avg > 0 and isfinite(avg) and isfinite(last[5] / avg):
            result["rvol20"] = round(last[5] / avg, 6)
    return result


def stock_metrics(bars, fetched_at, market):
    if not bars:
        return None
    # A cached intraday bar remains partial even after the closing bell.
    intraday = None
    try:
        zone = ZoneInfo("America/New_York") if market == "US" else _EAST
        local = datetime.fromisoformat(fetched_at).astimezone(zone)
        close = time(15 if market == "CN" else 16)
        intraday = (bars[-1][0], close) > (local.date().isoformat(), local.time())
    except (ValueError, TypeError):
        pass
    return {
        **_metrics(bars), "intraday": intraday,
        "note": "日线可能含盘中值。RVOL20 为当日累计量除以前 20 日均量，未按时段折算。",
    }


def sector_table(stocks):
    """Rank sector ETF returns minus SPY returns over identical sessions."""
    quotes = {stock["symbol"]: stock for stock in stocks}

    def completed(symbol):
        quote = quotes.get(symbol, {})
        bars = quote.get("bars", [])
        if (quote.get("metrics") or {}).get("intraday"):
            bars = bars[:-1]
        return bars

    histories = {symbol: completed(symbol) for symbol in ("SPY", *SECTORS)}
    sessions = []
    if histories["SPY"]:
        # A session present on a sector ETF can expose a gap in SPY itself.
        end = histories["SPY"][-1][0]
        sessions = sorted({bar[0] for bars in histories.values() for bar in bars if bar[0] <= end})[-50:]

    def row(symbol, name):
        quote = quotes.get(symbol, {})
        bars = histories[symbol]
        if sessions:
            # Never shift a window to a nearby session to fill a missing close.
            by_date = {bar[0]: bar for bar in bars}
            bars = [by_date.get(day) for day in sessions]
        stats = _metrics(bars)
        return {
            "symbol": symbol, "name": name, **stats,
            "failed": bool(quote.get("failed") or quote.get("barsFailed") or not stats["date"]),
            "closes": [bar[1] for bar in bars[-20:] if bar] if stats["date"] else [],
        }

    benchmark = row("SPY", "标普 500")
    rows = [row(symbol, name) for symbol, name in SECTORS.items()]
    for n in WINDOWS:
        ret, rel, rank = f"ret{n}", f"rel{n}", f"rank{n}"
        benchmark[rel] = benchmark[rank] = None
        for item in rows:
            item[rel] = item[rank] = None
            if (not benchmark["failed"] and not item["failed"]
                    and item[ret] is not None and benchmark[ret] is not None):
                item[rel] = round(item[ret] - benchmark[ret], 6)
        values = [item[rel] for item in rows if item[rel] is not None]
        for item in rows:
            if item[rel] is not None:
                item[rank] = 1 + sum(value > item[rel] for value in values)
    rows.sort(key=lambda item: item["rank5"] or len(SECTORS) + 1)
    return {
        "asOf": benchmark["date"], "source": "腾讯财经",
        "note": "仅覆盖美国 11 只行业 SPDR ETF，非全市场。美东 16:00 前排除当日数据，按 SPY 收盘日对齐，"
                "相对强弱为同期涨跌幅之差（百分点），RVOL20 对比此前 20 日均量。",
        "benchmark": benchmark, "rows": rows,
    }
