"""按美股代码查询 Nasdaq 公开的下一次预计财报日期。"""

import json
import re
from datetime import datetime
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .market import symbol as normalize_symbol

_EASTERN = ZoneInfo("America/New_York")
_MAX_BYTES = 64 * 1024


def fetch_earnings(symbol: str) -> dict | None:
    """返回美东今日及以后的单次财报事件。无覆盖返回 None，请求和解析错误向上传递。"""
    symbol = normalize_symbol(symbol)
    if symbol[0].isdigit():
        return None

    request = Request(
        f"https://api.nasdaq.com/api/analyst/{symbol}/earnings-date",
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
        raise ValueError(f"Nasdaq 财报查询失败 {symbol}")
    data = result["data"]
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

    report = (data.get("reportText") or "").lower()
    window = "预计日期按美东时间显示，具体时间待定"
    if "before market open" in report:
        window = "预计在美东盘前公布"
    elif "after market close" in report:
        window = "预计在美东盘后公布"
    return {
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
