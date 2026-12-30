"""Local dashboard HTTP endpoints and public demo snapshot."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from urllib.parse import parse_qs, urlsplit

from . import indicators, market, rss
from .calendar import fetch_events
from .earnings import fetch_earnings, fetch_surprises
from .macro import MACRO, fetch_macro
from .news import fetch_news

WEB = Path(__file__).resolve().parent.parent / "web"
EXAMPLES = ["AAPL", "MSFT", "00700.HK", "600519.SH"]
ASSETS = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/monitor.js": ("monitor.js", "text/javascript"),
    "/monitor.css": ("monitor.css", "text/css"),
    "/reader.js": ("reader.js", "text/javascript"),
    "/reader.css": ("reader.css", "text/css"),
    "/matching.js": ("matching.js", "text/javascript"),
    "/alerts.js": ("alerts.js", "text/javascript"),
    "/agenda.js": ("agenda.js", "text/javascript"),
    "/tracking.css": ("tracking.css", "text/css"),
    "/radar.js": ("radar.js", "text/javascript"),
    "/radar.css": ("radar.css", "text/css"),
    "/events.js": ("events.js", "text/javascript"),
}


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Cache:
    """Keep successful payloads and their original timestamps through outages."""

    def __init__(self, limit=256):
        self.data = {}
        self.limit = limit
        self.lock = threading.Lock()
        self.loading = {}

    def get(self, key, seconds, load):
        with self.lock:
            expiry, previous = self.data.get(key, (0, {}))
            if expiry > time.monotonic():
                return previous
            pending = self.loading.get(key)
            if not pending:
                self.loading[key] = threading.Event()
        if pending:
            if not pending.wait(15):
                return {**previous, "failed": True}
            with self.lock:
                return self.data.get(key, (0, {**previous, "failed": True}))[1]
        try:
            value = load()
            if not value:
                raise ValueError("empty result")
            encode(value)
            result = {"at": now(), "data": value, "failed": False}
        except Exception as exc:
            # Do not log URLs, headlines, tickers or exception messages.
            print(f"暂时无法更新 {key[0]} ({type(exc).__name__})", flush=True)
            result = {**previous, "failed": True}
            seconds = min(seconds, 60)
        with self.lock:
            if len(self.data) >= self.limit and key not in self.data:
                self.data.pop(next(iter(self.data)))
            self.data[key] = (time.monotonic() + seconds, result)
            self.loading.pop(key).set()
        return result


CACHE = Cache()
FEEDS = Cache(limit=32)
FEED_SLOTS = threading.BoundedSemaphore(4)
EARNINGS_POOL = ThreadPoolExecutor(max_workers=4)
MACRO_POOL = ThreadPoolExecutor(max_workers=8)


def config():
    return {"defaults": EXAMPLES, "macro": MACRO, "limit": market.LIMIT, "presets": rss.PRESETS}


def bootstrap(payload):
    return "window.marketData=" + encode(payload).replace("<", "\\u003c") + ";\n"


def macro_data():
    def get(key):
        ttl = 21600 if MACRO[key]["frequency"] == "月" else 300
        if key == "t10y2y":
            ttl = 3600
        return CACHE.get(("macro", key), ttl, lambda: fetch_macro(key))

    return dict(zip(MACRO, MACRO_POOL.map(get, MACRO)))


def sector_data():
    def load():
        stocks = market.stock_data(["SPY", *indicators.SECTORS], CACHE)
        table = indicators.sector_table(stocks)
        if table["benchmark"]["failed"] or all(row["failed"] for row in table["rows"]):
            raise ValueError("No comparable sector data")
        return table

    result = CACHE.get(("sectors",), 300, load)
    data = result.get("data") or indicators.sector_table([])
    return {"at": result.get("at"), "failed": result["failed"], "data": data}


def news_data():
    return CACHE.get(("news",), 15, fetch_news)


def calendar_data():
    return CACHE.get(("calendar",), 21600, fetch_events)


def earnings_data(names):
    def get(name):
        # Cache absent estimates too. An unavailable date is not a network error.
        result = CACHE.get(("earnings", name), 21600, lambda: {"event": fetch_earnings(name)})
        return {"symbol": name, "failed": result["failed"], "at": result.get("at"),
                "event": result.get("data", {}).get("event")}
    return list(EARNINGS_POOL.map(get, (name for name in names if name[0].isalpha())))


def feed_data(url):
    def get():
        with FEED_SLOTS:
            return rss.fetch_feed(url)

    return FEEDS.get(("rss", url), 900, get)


def snapshot():
    """Offline export only includes example tickers and built-in providers."""
    payload = config()
    with ThreadPoolExecutor(max_workers=4) as pool:
        stocks = pool.submit(market.stock_data, EXAMPLES, CACHE)
        macro = pool.submit(macro_data)
        news = pool.submit(news_data)
        agenda = pool.submit(calendar_data)
        sectors = pool.submit(sector_data)
    payload.update(stocks=stocks.result(), series=macro.result(), news=news.result(),
                   agenda=agenda.result(), sectors=sectors.result(), at=now())
    if not (any(s.get("price") for s in payload["stocks"]) or payload["news"].get("data")
            or any(item.get("data") for item in payload["series"].values())):
        raise RuntimeError("无可用数据，未更新快照")
    temp = WEB / "snapshot.tmp"
    temp.write_text(bootstrap(payload), encoding="utf-8")
    temp.replace(WEB / "snapshot.js")
    print("已生成快照，打开 web/index.html")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, content_type="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def allowed(self):
        hosts = {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}
        if self.headers.get("Host") not in hosts:
            return False
        return (self.headers.get("Sec-Fetch-Site") != "cross-site"
                or self.headers.get("Sec-Fetch-Mode") == "navigate")

    def do_POST(self):
        # RSS URLs stay in request bodies, never in access logs or history.
        if not self.allowed() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
            return self.send_error(403)
        if self.path != "/api/feed":
            return self.send_error(404)
        if self.headers.get_content_type() != "application/json":
            return self.send_error(415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 4096:
                raise ValueError
            self.connection.settimeout(10)
            url = json.loads(self.rfile.read(length))["url"]
            if not isinstance(url, str) or not 1 <= len(url) <= 2048 or not url.startswith("https://"):
                raise ValueError
        except (KeyError, ValueError, TypeError, RecursionError, TimeoutError):
            return self.reply(b"{}", status=400)
        self.reply(encode(feed_data(url)).encode())

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        url = urlsplit(self.path)
        if url.path in ASSETS:
            file, mime = ASSETS[url.path]
            return self.reply((WEB / file).read_bytes(), mime)
        if url.path == "/snapshot.js":
            return self.reply(bootstrap(config()).encode(), "text/javascript")
        if url.path in ("/api/stocks", "/api/earnings"):
            try:
                names = market.symbols(parse_qs(url.query, max_num_fields=1).get("symbols", [""])[0])
            except ValueError:
                return self.reply(b"{}", status=400)
            result = earnings_data(names) if url.path == "/api/earnings" else market.stock_data(names, CACHE)
        elif url.path == "/api/surprises":
            try:
                if len(url.query) > 64:
                    raise ValueError
                name = market.symbol(parse_qs(url.query, max_num_fields=1)["symbol"][0])
                if name[0].isdigit():
                    raise ValueError
            except (KeyError, ValueError):
                return self.reply(b"{}", status=400)
            result = CACHE.get(("surprises", name), 21600,
                               lambda: EARNINGS_POOL.submit(fetch_surprises, name).result())
        elif url.path == "/api/calendar":
            result = calendar_data()
        elif url.path == "/api/macro":
            result = macro_data()
        elif url.path == "/api/sectors":
            result = sector_data()
        elif url.path == "/api/news":
            result = news_data()
        elif url.path == "/api/health":
            result = {"service": "pulse-markets"}
        else:
            return self.send_error(404)
        self.reply(encode(result).encode())


def local_server(port):
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
