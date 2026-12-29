"""一次性读取方程式新闻与华尔街见闻的公开快讯。缓存及总超时由看板负责。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from html import unescape
from http.client import HTTPException, HTTPSConnection
import json
import re
import unicodedata


_CST = timezone(timedelta(hours=8))
_EQN = "方程式新闻"
_WSCN = "华尔街见闻"
_FEEDS = {
    # https://eqn.news/api-docs.md：最多 50 条，自动轮询不超过每秒一次。
    _EQN: ("api.eqn.news", "/public/v1/news?limit=50"),
    _WSCN: ("api-one-wscn.awtmt.com", "/apiv1/content/lives?channel=global-channel&limit=50"),
}
_STORY = {
    _EQN: re.compile(r"https://eqn\.news/(?:main|tradfi|monitor)/[1-9][0-9]{0,15}"),
    _WSCN: re.compile(r"https://wallstreetcn\.com/livenews/[1-9][0-9]{0,15}"),
}
_MAX_BYTES = 1_000_000


def _read(source: str) -> dict:
    host, path = _FEEDS[source]
    # 固定 HTTPS 目的地，不跟随跳转，不访问新闻中提及的任何链接。
    with closing(HTTPSConnection(host, timeout=4)) as connection:
        connection.request("GET", path, headers={"Accept": "application/json", "User-Agent": "PulseMarkets/1.0"})
        with connection.getresponse() as response:
            if response.status != 200:
                raise OSError(f"HTTP {response.status}")
            data = response.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError("快讯响应过大")
    return json.loads(data.decode("utf-8"))


def _text(value) -> str:
    if not isinstance(value, str):
        return ""
    text = unescape(value[:1024])
    if re.search(r"<[a-zA-Z/!?]", text):
        return ""
    text = text.replace("<", "＜").replace(">", "＞")
    text = "".join(c for c in text if c.isspace() or unicodedata.category(c)[0] != "C")
    return "\n".join(" ".join(line.split()).lstrip("* ") for line in text.splitlines() if line.strip())


def _summary(headline, body) -> tuple[str, str]:
    title, detail = " ".join(_text(headline).split()), _text(body)
    if not title:
        # 方程式首行通常就是标题，见闻的短讯常仅有正文。
        title, _, detail = detail.replace("。", "。\n", 1).partition("\n")
    if len(title) > 64:
        detail = title[63:] + " " + detail
        title = title[:63] + "…"
    detail = " ".join(detail.split())
    if detail == title:
        detail = ""
    return title, detail if len(detail) <= 110 else detail[:109] + "…"


def _category(title: str) -> str:
    if re.search(r"比特币|以太坊|加密货币|稳定币|币安|区块链|数字资产|代币|BTC|ETH(?![a-z])", title, re.I):
        return "加密"
    if re.search(r"央行|美联储|降息|加息|通胀|就业|非农|关税|财政|政府|总理|总统|首相|白宫|特朗普|"
                 r"国务院|外交部|安理会|联合国|GDP|CPI|PMI", title):
        return "宏观"
    if re.search(r"公司|集团|股份|营收|财报|净利|业绩|收购|回购|股东|分红|IPO|CEO|董事|上市|"
                 r"员工|专利|裁员|融资|研发|新产品|控股|并购", title, re.I):
        return "公司"
    return "市场"


def _item(source: str, row: dict):
    url = row.get("url" if source == _EQN else "uri")
    if not isinstance(url, str) or not _STORY[source].fullmatch(url):
        return
    if source == _EQN:
        stamp = row.get("time")
        if not isinstance(stamp, str) or len(stamp) > 40:
            return
        published = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        channels = row.get("channels")
        if not isinstance(channels, list) or not channels or not isinstance(channels[0], str):
            return
        channel = channels[0]
        # 排除社交转发、高频币价和持仓量监测，保留上市公告及大幅异动。
        crypto = ("binance", "korea", "major", "tier2", "tier3", "alpha", "earn", "hl")
        if channel not in ("main", "tradfi", "tfmoves", *crypto):
            return
        title, detail = _summary("", row.get("zh"))
        category = "加密" if any(c in crypto for c in channels) else _category(title)
        important = channel in ("main", "tradfi")
    else:
        stamp = row.get("display_time")
        if type(stamp) is not int or stamp <= 0:
            return
        published = datetime.fromtimestamp(stamp, _CST)
        title, detail = _summary(row.get("title"), row.get("content_text"))
        category = _category(title)
        score = row.get("score")
        important = type(score) is int and score >= 2

    if not published.tzinfo or published > datetime.now(_CST) + timedelta(minutes=5):
        return
    if not re.search(r"[\u3400-\u9fff]", title):
        return
    return {
        "time": published.astimezone(_CST).isoformat(timespec="milliseconds"),
        "title": title, "detail": detail, "source": source, "url": url,
        "category": category, "important": important,
    }


def _fetch(source: str) -> list[dict]:
    response = _read(source)
    if not isinstance(response, dict):
        return []
    if source == _WSCN:
        if response.get("code") != 20000 or not isinstance(response.get("data"), dict):
            return []
        response = response["data"]
    rows = response.get("items")
    if not isinstance(rows, list):
        return []
    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            item = _item(source, row)
        except (ValueError, OSError, OverflowError):
            continue  # 一条坏时间戳不影响其余快讯。
        if item:
            items.append(item)
    return items


def fetch_news() -> list[dict]:
    """并发各取一页，按发布时间倒排。单源失效保留另一源，两源都无有效内容时抛错。"""
    items = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_fetch, source) for source in _FEEDS]
        for future in futures:
            try:
                items.extend(future.result())
            except (OSError, HTTPException, ValueError, RecursionError):
                continue
    if not items:
        raise RuntimeError("方程式新闻、华尔街见闻均不可用或无有效快讯")

    seen, result = set(), []
    for item in sorted(items, key=lambda it: it["time"], reverse=True):
        # 同一币种连续异动仅展示最新一条。
        symbol = re.match(r"[🔴🟢] \[([A-Z0-9]+USDT)\]", item["title"])
        key = symbol[1] if symbol else item["title"]
        if item["url"] not in seen and key not in seen:
            result.append(item)
            seen.update((item["url"], key))
    return result[:60]
