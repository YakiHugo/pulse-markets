"""按美股代码查询 Nasdaq 公开的财报日期、预期及历史 EPS。"""

import json
import re
from datetime import datetime
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .market import symbol as normalize_symbol

_EASTERN = ZoneInfo("America/New_York")
_MAX_BYTES = 64 * 1024
_USD = r"(?:\$-?|-\$)[0-9]{1,9}(?:\.[0-9]{1,6})?"
_QUARTERLY = re.compile(
    r"(?:^|\. )according to zacks investment research, "
    r"(?:based on (?P<count>[1-9][0-9]{0,2}|n/a) (?:analysts' forecasts|analyst's forecast), )?"
    rf"the consensus eps forecast for the quarter is (?P<eps>{_USD})(?:\.(?= |$)|$)"
    rf"(?: the reported eps for the same quarter last year was (?P<prior>{_USD})(?:\.(?= |$)|$))?"
)


def _estimate(report: str) -> dict | None:
    """Only attach a named quarterly consensus and its adjacent prior-year comparison."""
    match = _QUARTERLY.search(report)
    if not match or report.count("consensus eps forecast for the quarter") != 1:
        return None
    count, prior = match["count"], match["prior"]
    return {
        "eps": float(match["eps"].replace("$", "")),
        "analysts": int(count) if count and count.isdigit() else None,
        "previous": float(prior.replace("$", "")) if prior else None,
        "provider": "Zacks Investment Research",
    }


def _nasdaq(path: str) -> dict | None:
    request = Request(
        f"https://api.nasdaq.com/api/{path}",
        headers={
            "User-Agent": "Pulse-Markets/1.0",
            "Accept": "application/json",
            "Accept-Language": "en-US",
        },
    )
    with urlopen(request, timeout=8) as response:
        body = response.read(_MAX_BYTES + 1)
    if len(body) > _MAX_BYTES:
        raise ValueError("Nasdaq 财报响应过大")

    result = json.loads(body)
    status = result["status"]
    # ETF 等未收录代码也会返回 HTTP 200，业务状态为 400 / 1001。
    errors = status.get("bCodeMessage") or []
    if status["rCode"] == 400 and any(m["code"] == 1001 for m in errors):
        return None
    if status["rCode"] != 200:
        raise ValueError("Nasdaq 财报查询失败")
    return result["data"]


def _eps(value):
    text = str(value).strip()
    if re.fullmatch(r"-?[0-9]{1,9}(?:\.[0-9]{1,8})?", text):
        return float(text)
    return None


def fetch_surprises(symbol: str) -> dict:
    """Return recent quarterly EPS. Nasdaq reports dates, not publication times."""
    symbol = normalize_symbol(symbol)
    if symbol[0].isdigit():
        raise ValueError("仅支持美股代码")
    rows = []
    data = _nasdaq(f"company/{symbol}/earnings-surprise")
    if data is not None:
        if data["symbol"].upper().replace("/", ".") != symbol:
            raise ValueError("Nasdaq 历史财报代码不符")
        table = data["earningsSurpriseTable"] or {}
        for item in table.get("rows") or []:
            quarter = item.get("fiscalQtrEnd")
            try:
                day = datetime.strptime(item["dateReported"], "%m/%d/%Y").date()
                datetime.strptime(quarter, "%b %Y")
            except (KeyError, TypeError, ValueError):
                continue
            rows.append({"quarter": quarter, "date": day.isoformat(),
                         "actual": _eps(item.get("eps")), "consensus": _eps(item.get("consensusForecast"))})
    rows.sort(key=lambda row: row["date"], reverse=True)
    return {"symbol": symbol, "rows": rows[:4],
            "url": f"https://www.nasdaq.com/market-activity/stocks/{symbol.lower()}/earnings"}


def fetch_earnings(symbol: str) -> dict | None:
    """返回美东今日及以后的单次财报事件。无覆盖返回 None，请求和解析错误向上传递。"""
    symbol = normalize_symbol(symbol)
    if symbol[0].isdigit():
        return None
    data = _nasdaq(f"analyst/{symbol}/earnings-date")
    if data is None or data["announcement"] in (None, ""):
        return None

    # 例如 Earnings announcement* for AAPL: Feb 4, 2027。未给日期时冒号后为空。
    match = re.fullmatch(r"Earnings announcement\*? for ([^:]+):\s*(.*)", data["announcement"].strip())
    if not match or match[1].replace("/", ".") != symbol:
        raise ValueError(f"Nasdaq 财报公告格式或代码不符 {symbol}")
    if not match[2]:
        return None
    day = datetime.strptime(match[2], "%b %d, %Y").date()
    if day < datetime.now(_EASTERN).date():
        return None

    text = data.get("reportText")
    report = " ".join(text.lower().split()).replace("’", "'") if isinstance(text, str) else ""
    window = "预计日期按美东时间显示，具体时间待定"
    if "before market open" in report:
        window = "预计在美东盘前公布"
    elif "after market close" in report:
        window = "预计在美东盘后公布"
    event = {
        "id": f"earnings-{symbol}-{day}",
        "title": f"{symbol} 预计公布财报",
        "date": day.isoformat(),
        "time": None,
        "category": "财报",
        "symbol": symbol,
        "source": "Nasdaq",
        "url": f"https://www.nasdaq.com/market-activity/stocks/{symbol.lower()}/earnings",
        "detail": f"{window}，以公司公告为准。",
    }
    if estimate := _estimate(report):
        event["estimate"] = estimate
    return event
