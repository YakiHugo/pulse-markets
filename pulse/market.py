"""Tencent stock quotes and daily bars for the dashboard."""

import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from .indicators import stock_metrics

LIMIT = 24
_WORKERS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="daily")
_MAX_BYTES = 256 * 1024
_FORMATS = {"US": "%Y-%m-%d %H:%M:%S", "HK": "%Y/%m/%d %H:%M:%S", "CN": "%Y%m%d%H%M%S"}
_EAST = timezone(timedelta(hours=8))
_US_SUFFIX = re.compile(r"\.(?:US|N|OQ|AM)$")
_EXCHANGE_CODE = re.compile(r"HK[0-9]{5}|S[HZ][0-9]{6}")
_FIELDS = ("name", "market", "currency", "price", "prev_close", "open", "high", "low",
           "change_pct", "turnover")


def symbol(raw: str) -> str:
    """Return a US ticker or a zero-padded code with an exchange suffix."""
    text = raw.strip()
    code = text.upper()
    if match := re.fullmatch(r"([0-9]{1,5})(?:\.HK)?", code):
        return match[1].zfill(5) + ".HK"
    if re.fullmatch(r"[0356][0-9]{5}", code):
        return code + (".SH" if code[0] in "56" else ".SZ")
    if re.fullmatch(r"[0-9]{6}\.S[HZ]", code):
        return code
    if _EXCHANGE_CODE.fullmatch(code):
        return code[2:] + "." + code[:2]

    # A lowercase provider prefix is distinct from a ticker starting with US.
    if re.fullmatch(r"us[A-Z][A-Z0-9.-]*", text):
        code = code[2:]
    elif code.startswith("US-"):
        code = code[3:]
    else:
        code = _US_SUFFIX.sub("", code)
    if (
        not text.isascii()
        or not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,7}", code)
        or _US_SUFFIX.search(code)
        or code.startswith("US-")
        or _EXCHANGE_CODE.fullmatch(code)
        or re.fullmatch(r"BTC(?:-?USD|USDT)?", code)
    ):
        raise ValueError("请填写美股、港股或沪深股票代码")
    return code


def symbols(raw: str) -> list[str]:
    """Validate a comma-separated request, keeping the first occurrence of each code."""
    if len(raw) > 500 or raw.count(",") >= LIMIT:
        raise ValueError(f"最多关注 {LIMIT} 只股票")
    return list(dict.fromkeys(symbol(part) for part in raw.split(",")))


def quote_time(value: str, market: str) -> str | None:
    try:
        local = datetime.strptime(value, _FORMATS[market])
        zone = ZoneInfo("America/New_York") if market == "US" else _EAST
        return local.replace(tzinfo=zone).isoformat()
    except (KeyError, TypeError, ValueError):
        return None


def _key(name: str) -> str:
    if name[0].isdigit():
        number, exchange = name.split(".")
        return exchange.lower() + number
    return "us" + name


def _read(url: str) -> bytes:
    with urlopen(url, timeout=4) as response:
        body = response.read(_MAX_BYTES + 1)
    if len(body) > _MAX_BYTES:
        raise ValueError("Oversized market response")
    return body


def _number(text, scale: int = 1) -> float | None:
    try:
        value = float(text) * scale
    except (ValueError, TypeError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def _quotes(keys: list[str]) -> dict:
    body = _read("https://qt.gtimg.cn/q=" + ",".join(keys)).decode("gbk", "replace")
    results = {}
    for key, payload in re.findall(r'v_([\w.-]+)\s*=\s*"([^"\r\n]*)"', body):
        fields = payload.split("~")
        if key not in keys or len(fields) < 38:
            continue
        price = _number(fields[3])
        if price is None or price <= 0:
            continue
        if fields[0] == "200":
            market, currency = "US", fields[35] or "USD"
        elif fields[0] == "100":
            market = "HK"
            currency = fields[75] if len(fields) > 75 and fields[75] else "HKD"
        else:
            market, currency = "CN", "CNY"
        results[key] = {
            "code": fields[2], "name": fields[1], "market": market, "currency": currency,
            "price": price, "prev_close": _number(fields[4]), "open": _number(fields[5]),
            "quote_time": fields[30], "change_pct": _number(fields[32]),
            "high": _number(fields[33]), "low": _number(fields[34]),
            "turnover": _number(fields[37], 10_000 if market == "CN" else 1),
        }
    if not results:
        raise ValueError("No valid quotes")
    return results


def _daily(rows: list) -> list:
    bars = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 5:
            continue
        try:
            day = date.fromisoformat(row[0])
            opening, close, high, low = map(float, row[1:5])
        except (TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(n) and n > 0 for n in (opening, close, high, low)):
            continue
        # A missing volume must not move a return window to a different date.
        volume = _number(row[5]) if len(row) > 5 else None
        if volume is not None and volume < 0:
            volume = None
        bars.append([day.isoformat(), close, opening, high, low, volume])
    # Obsolete US listings can splice a current quote onto years-old history.
    recent = [date.fromisoformat(bar[0]) for bar in bars[-20:]]
    if recent and (recent != sorted(set(recent)) or (recent[-1] - recent[0]).days > 45):
        return []
    return bars[-125:]


def _history(key: str, code: str) -> list:
    if key.startswith("us"):
        # Only accept an exchange suffix for the requested ticker.
        ticker = key[2:]
        if code and not re.fullmatch(re.escape(ticker) + r"(?:\.[A-Z]{1,5})?", code):
            raise ValueError("Invalid listing code")
        listings = ["us" + code] if code and code != ticker else []
        listings.extend(f"{key}.{suffix}" for suffix in ("OQ", "N", "AM"))
        candidates = [("us", listing) for listing in dict.fromkeys(listings)]
    elif key.startswith("hk"):
        candidates = [("hk", key), ("", key)]
    else:
        candidates = [("", key)]

    for prefix, listing in candidates:
        url = f"https://web.ifzq.gtimg.cn/appstock/app/{prefix}fqkline/get?param={listing},day,,,125,qfq"
        try:
            node = json.loads(_read(url))["data"][listing]
        except (HTTPError, KeyError, TypeError, ValueError):
            continue
        if isinstance(node, dict):
            rows = node.get("qfqday") or node.get("day")
            if isinstance(rows, list) and (bars := _daily(rows)):
                return bars
    raise ValueError("No daily bars")


def stock_data(names: list[str], cache) -> list[dict]:
    """Fetch one quote batch, then resolve daily series in parallel in request order."""
    if not names:
        return []
    if len(names) > LIMIT:
        raise ValueError(f"最多关注 {LIMIT} 只股票")
    names = [symbol(name) for name in names]
    keys = [_key(name) for name in names]
    snapshot = cache.get(("quotes", tuple(names)), 10, lambda: _WORKERS.submit(_quotes, keys).result())

    def assemble(name, key):
        item = snapshot.get("data", {}).get(key) or {}
        price = item.get("price")
        if not isinstance(price, (int, float)) or not 0 < price < math.inf:
            return {"symbol": name, "failed": True, "metrics": None}
        history = cache.get(("bars", key), 900, lambda: _history(key, item["code"]))
        bars = history.get("data", [])
        return {
            **{field: item[field] for field in _FIELDS},
            "symbol": name, "time": quote_time(item["quote_time"], item["market"]),
            "at": snapshot["at"], "failed": snapshot["failed"],
            "bars": bars, "barsFailed": history["failed"],
            "metrics": stock_metrics(bars, history.get("at"), item["market"]),
        }

    return list(_WORKERS.map(assemble, names, keys))
