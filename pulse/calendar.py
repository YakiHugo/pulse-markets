"""美国官方财经日历。日期和时间均按发布方所在地（美东）表示。"""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from html import unescape
from http.client import HTTPException
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


_EASTERN = ZoneInfo("America/New_York")
_URLS = {
    "cpi": "https://www.bls.gov/schedule/news_release/cpi.htm",
    "nfp": "https://www.bls.gov/schedule/news_release/empsit.htm",
    "fomc": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
}
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

# 2026-12-30 核对上述两张 BLS 发布表。统计月、CPI 发布日、就业报告发布日。
# 两表均为美东 08:30，时区说明见 https://www.bls.gov/schedule/2027/01_sched.htm
_BLS_SNAPSHOT = (
    ("2026-12", "2027-01-13", "2027-01-08"),
    ("2027-01", "2027-02-11", "2027-02-05"),
    ("2027-02", "2027-03-10", "2027-03-05"),
    ("2027-03", "2027-04-13", "2027-04-02"),
    ("2027-04", "2027-05-12", "2027-05-07"),
    ("2027-05", "2027-06-10", "2027-06-04"),
    ("2027-06", "2027-07-14", "2027-07-02"),
    ("2027-07", "2027-08-11", "2027-08-06"),
    ("2027-08", "2027-09-14", "2027-09-03"),
    ("2027-09", "2027-10-14", "2027-10-08"),
    ("2027-10", "2027-11-10", "2027-11-05"),
    ("2027-11", "2027-12-10", "2027-12-03"),
)
# 修订日程及 10 月例外 https://www.federalreserve.gov/newsevents/pressreleases/monetary20261112a.htm
# 例会第二天 14:00 ET https://www.federalreserve.gov/newsevents/pressreleases/monetary20250905a.htm
_FOMC_SNAPSHOT = (
    "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09",
    "2027-07-28", "2027-09-15", "2027-10-27", "2027-11-17",
)


def _event(key: str, day: date, clock: time | None, title: str, category: str,
           detail: str, period: str = "") -> dict:
    return {
        "id": f"{key}-{period or day}",
        "title": title,
        "category": category,
        "source": "美联储" if key == "fomc" else "美国劳工统计局",
        "url": _URLS[key],
        "time": datetime.combine(day, clock, _EASTERN).isoformat() if clock else None,
        "date": day.isoformat(),
        "detail": detail,
    }


def _release(key: str, period: str, day: date, clock: time | None) -> dict:
    title, category = ("美国 CPI", "通胀") if key == "cpi" else ("美国非农就业报告", "就业")
    return _event(key, day, clock, title, category, f"统计月份 {period}", period)


def _meeting(day: date, strategy: bool = False) -> dict:
    if strategy or day.isoformat() == "2027-10-27":
        return _event("fomc", day, None, "美联储 FOMC 策略会议", "利率",
                      "会议最后一天，讨论货币政策策略，不发布利率决议。")
    if day.isoformat() in _FOMC_SNAPSHOT:
        return _event("fomc", day, time(14), "美联储 FOMC 利率决议", "利率",
                      "按例会第二天美东 14:00 发布政策声明的安排，日程可能调整。")
    # 新会议沿用官网的日期精度，未核实时不推断决议时间。
    return _event("fomc", day, None, "美联储 FOMC 会议", "利率", "会议最后一天，日程可能调整。")


def _text(fragment: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", "", fragment)).split())


def _bls(key: str, page: str):
    table = re.search(r"""<table\b[^>]*class=["']release-list["'][^>]*>(.*?)</table>""",
                      page, re.I | re.S)
    if not table:
        return
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table[1], re.I | re.S):
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.I | re.S)
        if len(cells) != 3:
            continue
        reference, release, stamp = map(_text, cells)
        try:
            ref_month, ref_year = reference.split()
            month, day, year = release.replace(",", "").split()
            period = date(int(ref_year), _MONTHS.index(ref_month[:3]) + 1, 1)
            when = date(int(year), _MONTHS.index(month[:3]) + 1, int(day))
            clock = None
            if stamp not in ("", "TBD"):
                match = re.fullmatch(r"(0?[1-9]|1[0-2]):(\d\d) (AM|PM)", stamp)
                if not match:
                    continue
                hour = int(match[1]) % 12 + (12 if match[3] == "PM" else 0)
                clock = time(hour, int(match[2]))
        except ValueError:
            continue
        yield _release(key, period.isoformat()[:7], when, clock)


def _fomc(page: str):
    sections = re.split(r"\b(\d{4})\s+FOMC Meetings\b", page)
    for year, section in zip(sections[1::2], sections[2::2]):
        rows = re.split(r"<div\b[^>]*\bfomc-meeting__month\b[^>]*>", section)
        for row in rows[1:]:
            months = _text(row.partition("</div>")[0]).split("/")
            dates = re.search(r"<div\b[^>]*\bfomc-meeting__date\b[^>]*>(.*?)</div>", row, re.S)
            if not dates:
                continue
            days = re.fullmatch(r"(\d{1,2})\s*[-–]\s*(\d{1,2})\s*\*?", _text(dates[1]))
            if not days:
                continue
            try:
                start = date(int(year), _MONTHS.index(months[0][:3]) + 1, int(days[1]))
                end = date(int(year), _MONTHS.index(months[-1][:3]) + 1, int(days[2]))
            except ValueError:
                continue
            if end - start == timedelta(days=1):
                yield _meeting(end, "Monetary Policy Strategy Meeting" in row)


def _snapshot(key: str):
    if key == "fomc":
        for day in _FOMC_SNAPSHOT:
            yield _meeting(date.fromisoformat(day))
    else:
        for period, cpi, nfp in _BLS_SNAPSHOT:
            day = date.fromisoformat(cpi if key == "cpi" else nfp)
            yield _release(key, period, day, time(8, 30))


def _fetch(key: str, today: str) -> list[dict]:
    request = Request(_URLS[key], headers={"User-Agent": "PulseMarkets/1.0 (public economic calendar)"})
    try:
        with urlopen(request, timeout=8) as response:
            page = response.read(1_000_000).decode("utf-8")
        rows = _fomc(page) if key == "fomc" else _bls(key, page)
        events = [row for row in rows if row["date"] >= today]
        if events:
            return events
    except (OSError, HTTPException, ValueError):
        pass
    events = [row for row in _snapshot(key) if row["date"] >= today]
    for row in events:
        row["detail"] = "【备用】未能在线更新，采用 2026-12-30 核实的官方日程。 " + row["detail"]
    return events


def fetch_events() -> list[dict]:
    """返回从美东今日起的官方日程。各项目独立更新，备用过期后不外推。"""
    today = datetime.now(_EASTERN).date().isoformat()
    with ThreadPoolExecutor(max_workers=3) as pool:
        groups = pool.map(lambda key: _fetch(key, today), _URLS)
        events = {row["id"]: row for group in groups for row in group}
    return sorted(events.values(), key=lambda e: (e["date"], e["time"] or "", e["id"]))
