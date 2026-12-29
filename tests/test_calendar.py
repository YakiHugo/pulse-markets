"""官方日历的离线测试。固定时钟，所有网页均由内存中的测试数据提供。"""

import unittest
from datetime import datetime
from io import BytesIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from pulse import calendar


def fetch(pages=None, now="2026-12-30T12:00:00+08:00"):
    def response(request, timeout):
        page = (pages or {}).get(request.full_url.rsplit("/", 1)[-1])
        if page is None:
            raise TimeoutError
        return BytesIO(page.encode())

    with patch.object(calendar, "urlopen", side_effect=response), \
            patch.object(calendar, "datetime", wraps=datetime) as clock:
        clock.now.side_effect = lambda tz: datetime.fromisoformat(now).astimezone(tz)
        return calendar.fetch_events()


class CalendarTest(unittest.TestCase):
    def test_official_snapshot_contract(self):
        rows = fetch()
        self.assertEqual([(e["date"], e["category"]) for e in rows[:5]], [
            ("2027-01-08", "就业"), ("2027-01-13", "通胀"), ("2027-01-27", "利率"),
            ("2027-02-05", "就业"), ("2027-02-11", "通胀"),
        ])
        self.assertEqual(len(rows), 32)
        self.assertEqual(len({e["id"] for e in rows}), len(rows))
        self.assertEqual([e["date"] for e in rows], sorted(e["date"] for e in rows))
        for row in rows:
            self.assertEqual(set(row), {"id", "title", "category", "source", "url",
                                        "time", "date", "detail"})
            self.assertIn("备用", row["detail"])
            self.assertIn("2026-12-30", row["detail"])
            self.assertRegex(row["url"], r"^https://www\.(bls|federalreserve)\.gov/")
            if row["time"] is not None:
                stamp = datetime.fromisoformat(row["time"])
                self.assertIsNotNone(stamp.utcoffset())
                self.assertEqual(stamp.date().isoformat(), row["date"])
        strategy = next(row for row in rows if row["date"] == "2027-10-27")
        self.assertIn("策略", strategy["title"])
        self.assertIsNone(strategy["time"])

    def test_bls_live_reschedule_and_independent_fallback(self):
        # 模拟改期、重复行、无效日期、仅日期及夏令时，不依赖本机语言设置。
        rows = fetch({
            "cpi.htm": """
                <table class="release-list">
                  <tr><td>December 2026</td><td>Jan. 14, 2027</td><td>08:30 AM</td></tr>
                  <tr><td>December 2026</td><td>Jan. 14, 2027</td><td>08:30 AM</td></tr>
                  <tr><td>January 2027</td><td>Feb. 31, 2027</td><td>08:30 AM</td></tr>
                  <tr><td>February 2027</td><td>Mar. 10, 2027</td><td>TBD</td></tr>
                  <tr><td>March 2027</td><td>Apr. 13, 2027</td><td>12:30&nbsp;PM</td></tr>
                </table>""",
            "empsit.htm": "<html>Access Denied</html>",
        })
        cpi = [e for e in rows if e["category"] == "通胀"]
        self.assertEqual([e["time"] for e in cpi], [
            "2027-01-14T08:30:00-05:00", None, "2027-04-13T12:30:00-04:00",
        ])
        self.assertEqual(cpi[0]["id"], "cpi-2026-12")
        self.assertEqual(cpi[1]["date"], "2027-03-10")
        self.assertEqual(rows[0]["date"], "2027-01-08")
        for e in rows:
            self.assertEqual("备用" in e["detail"], e["category"] != "通胀")

    def test_fed_second_day_dst_and_shanghai_rollover(self):
        rows = fetch({"fomccalendars.htm": """
            <h4><a>2026 FOMC Meetings</a></h4>
            <div class="fomc-meeting__month">December</div>
            <div class="fomc-meeting__date">8-9*</div>
            <h4><a>2027 FOMC Meetings</a></h4>
            <div class="fomc-meeting__month col"><strong>January</strong></div>
            <div class="fomc-meeting__date col">26-27</div>
            <div class="shaded fomc-meeting__month">March</div>
            <div class="fomc-meeting__date">16-17*</div>
            <div class="fomc-meeting__month">August</div>
            <div class="fomc-meeting__date">22 (notation vote)</div>
            <h4>2028 FOMC Meetings</h4>
            <div class="fomc-meeting__month">Apr/May</div>
            <div class="fomc-meeting__date">30-1</div>"""})
        meetings = [e for e in rows if e["category"] == "利率"]
        self.assertTrue(all("备用" not in e["detail"] for e in meetings))
        self.assertEqual([e["date"] for e in meetings], ["2027-01-27", "2027-03-17", "2028-05-01"])
        self.assertIsNone(meetings[-1]["time"])
        times = [datetime.fromisoformat(e["time"]) for e in meetings[:2]]
        shanghai = ZoneInfo("Asia/Shanghai")
        self.assertEqual([t.astimezone(shanghai).isoformat() for t in times], [
            "2027-01-28T03:00:00+08:00", "2027-03-18T02:00:00+08:00",
        ])

    def test_source_today_stale_page_and_snapshot_expiry(self):
        rows = fetch({"empsit.htm": """
            <table class="release-list">
              <tr><td>November 2026</td><td>Dec. 04, 2026</td><td>08:30 AM</td></tr>
            </table>"""}, now="2027-01-09T01:00:00+08:00")
        self.assertEqual(rows[0]["date"], "2027-01-08")
        self.assertIn("备用", rows[0]["detail"])
        self.assertEqual(fetch(now="2028-01-01T00:00:00-05:00"), [])
