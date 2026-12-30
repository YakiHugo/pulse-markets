"""宏观看板公开数据。日线含盘中值，月度数据以所属月 1 日标记。"""

import csv
import json
import math
from datetime import date, datetime, timedelta
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

MACRO = {
    "us10y": dict(name="美国10年期国债收益率", unit="%", digits=3, frequency="日", symbol="^TNX"),
    "t10y2y": dict(name="美债 10Y−2Y 利差", unit="bp", digits=0, frequency="日", symbol="T10Y2Y"),
    "dxy": dict(name="美元指数", unit="点", digits=3, frequency="日", symbol="DX-Y.NYB"),
    "usdcny": dict(name="美元兑人民币", unit="元", digits=4, frequency="日", symbol="CNY=X"),
    "gold": dict(name="黄金期货", unit="美元/盎司", digits=2, frequency="日", symbol="GC=F"),
    "wti": dict(name="WTI 原油期货", unit="美元/桶", digits=2, frequency="日", symbol="CL=F"),
    "vix": dict(name="VIX 波动率", unit="点", digits=2, frequency="日", symbol="^VIX"),
    "cpi": dict(name="美国 CPI 同比", unit="%", digits=1, frequency="月", symbol="CUUR0000SA0"),
    "unrate": dict(name="美国失业率", unit="%", digits=1, frequency="月", symbol="LNS14000000"),
}


def _json(url: str, payload: dict | None = None) -> dict:
    request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    if payload is not None:
        request.add_header("Content-Type", "application/json")
        request.data = json.dumps(payload).encode()
    with urlopen(request, timeout=8) as response:
        return json.load(response)


def _yahoo(symbol: str) -> dict[date, float]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}?interval=1d&range=6mo"
    chart = _json(url)["chart"]
    if not chart["result"]:
        raise ValueError(f"雅虎财经未返回 {symbol} 行情")
    result = chart["result"][0]
    tz = ZoneInfo(result["meta"]["exchangeTimezoneName"])
    closes = result["indicators"]["quote"][0]["close"]
    return {
        datetime.fromtimestamp(t, tz).date(): float(v)
        for t, v in zip(result["timestamp"], closes, strict=True)
        if t is not None and v is not None and math.isfinite(v)
    }


def _bls(symbol: str) -> dict[date, float]:
    year = date.today().year
    data = _json(
        "https://api.bls.gov/publicAPI/v1/timeseries/data/",
        {"seriesid": [symbol], "startyear": str(year - 7), "endyear": str(year)},
    )
    if data["status"] != "REQUEST_SUCCEEDED":
        raise ValueError(f"美国劳工统计局请求失败 {symbol}")
    values = {}
    for row in data["Results"]["series"][0]["data"]:
        period = row["period"]
        if "M01" <= period <= "M12" and row["value"] != "-":
            month = date(int(row["year"]), int(period[1:]), 1)
            value = float(row["value"])
            if math.isfinite(value):
                values[month] = value
    return values


def _fred_spread() -> dict[date, float]:
    """FRED publishes this matched-date spread in percentage points."""
    start = date.today() - timedelta(days=180)
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y&cosd={start}"
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as response:
        body = response.read(65537)
    if len(body) > 65536:
        raise ValueError("Oversized FRED response")
    rows = csv.reader(body.decode("utf-8-sig").splitlines())
    if next(rows, None) != ["observation_date", "T10Y2Y"]:
        raise ValueError("Unexpected FRED series")
    values = {}
    for row in rows:
        if len(row) != 2 or row[1] in ("", "."):
            continue
        day, bp = date.fromisoformat(row[0]), float(row[1]) * 100
        if math.isfinite(bp):
            values[day] = bp
    return values


def fetch_macro(key: str) -> dict:
    """按日期升序返回最近 60 个有效观测。请求失败或无数据时抛异常。"""
    spec = MACRO[key]
    symbol = spec["symbol"]
    if key == "t10y2y":
        source = "圣路易斯联储 FRED"
        url = "https://fred.stlouisfed.org/series/T10Y2Y"
        values = _fred_spread()
    elif spec["frequency"] == "日":
        source = "雅虎财经"
        url = f"https://finance.yahoo.com/quote/{quote(symbol)}/"
        values = _yahoo(symbol)
    else:
        source = "美国劳工统计局（季调）"
        url = f"https://data.bls.gov/timeseries/{symbol}"
        values = _bls(symbol)
        if key == "cpi":
            source = "美国劳工统计局（未季调 CPI 推算）"
            # 个别月份缺报，只与上年同月相比，不能按列表下标回退 12 行。
            values = {
                month: (v / values[prior] - 1) * 100
                for month, v in values.items()
                if (prior := month.replace(year=month.year - 1)) in values
            }
    if not values:
        raise ValueError(f"{spec['name']}没有有效数据")
    points = [[day.isoformat(), round(values[day], spec["digits"])] for day in sorted(values)[-60:]]
    return {"source": source, "url": url, "points": points}
