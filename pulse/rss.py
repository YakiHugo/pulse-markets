"""Read a single RSS 2.0 or Atom feed without cookies, proxies or redirects."""

import hashlib
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import Future
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit


PRESETS = {
    "https://www.federalreserve.gov/feeds/press_all.xml": "美联储",
    "https://www.ecb.europa.eu/rss/press.html": "欧洲央行",
    "https://www.bls.gov/feed/bls_latest.rss": "美国劳工统计局",
}
_OFFICIAL = frozenset(PRESETS)
_FAKE_IP = ipaddress.ip_network("198.18.0.0/15")
_MAX_BYTES = 1 << 20
_TIMEOUT = 10
_ATOM = "{http://www.w3.org/2005/Atom}"
_DC_DATE = "{http://purl.org/dc/elements/1.1/}date"
_ENCODED = "{http://purl.org/rss/1.0/modules/content/}encoded"
_BASE = "{http://www.w3.org/XML/1998/namespace}base"
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")


def _url(value, *, feed=False):
    # Accept DNS names and standard ports only. Reject ambiguous browser URLs
    # (backslashes, control characters, numeric hosts, userinfo) before use.
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,4096}", value) or "\\" in value:
        raise ValueError("Invalid URL")
    parts = urlsplit(value)
    host = parts.hostname or ""
    port = {"https": 443, "http": 80}.get(parts.scheme)
    if (not port or (feed and (port != 443 or "#" in value))
            or len(host) > 253 or not _HOST.fullmatch(host)
            or host.endswith((".localhost", ".local", ".localdomain", ".lan", ".internal", ".arpa"))
            or parts.netloc.lower() not in (host, f"{host}:{port}")):
        raise ValueError("Expected a public HTTPS feed" if feed else "Invalid article URL")
    return parts


def _resolve(host, preset):
    # A socket timeout alone does not cover getaddrinfo. A late DNS result
    # cannot open a connection after the caller has given up.
    result = Future()

    def lookup():
        try:
            result.set_result(socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
        except Exception as exc:
            result.set_exception(exc)

    threading.Thread(target=lookup, daemon=True).start()
    answers = result.result(timeout=4)
    if not answers:
        raise OSError("No DNS answers")
    for *_, address in answers:
        ip = ipaddress.ip_address(address[0])
        # Some system DNS proxies return synthetic IPs. Only the immutable,
        # exact official URLs can use them, still pinned and TLS-verified.
        if preset and ip in _FAKE_IP:
            continue
        if (not ip.is_global or ip.is_multicast or ip.is_reserved
                or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))):
            raise ValueError("Feed DNS returned a non-public address")
    return answers


def _remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("Feed timed out")
    return min(4, seconds)


class _FeedSocket(ssl.SSLSocket):
    # Bound every read performed by HTTPResponse, including slow headers,
    # chunk framing and trailers, in addition to the decoded body limit.
    budget = _MAX_BYTES + 65536

    def recv_into(self, buffer, nbytes=None, flags=0):
        self.settimeout(_remaining(self.deadline))
        size = super().recv_into(buffer, nbytes, flags)
        self.budget -= size
        if self.budget < 0:
            raise ValueError("Feed response too large")
        return size


def _read(response):
    if response.status != 200:
        raise ValueError(f"Feed HTTP {response.status}")
    if response.getheader("Content-Encoding", "identity").lower() != "identity":
        raise ValueError("Unexpected feed compression")
    if response.length is not None and response.length > _MAX_BYTES:
        raise ValueError("Feed too large")
    body = response.read(_MAX_BYTES + 1)
    if len(body) > _MAX_BYTES or response.length:
        raise ValueError("Oversized or truncated feed")
    return body


def _download(parts, preset):
    deadline = time.monotonic() + _TIMEOUT
    answers = _resolve(parts.hostname, preset)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    context.sslsocket_class = _FeedSocket
    for family, kind, proto, _, address in answers:
        with socket.socket(family, kind, proto) as raw:
            raw.settimeout(_remaining(deadline))
            try:
                raw.connect(address)
            except OSError:
                continue
            # Use the numeric address once, the original name for SNI,
            # certificate verification and Host. Never re-resolve on retry.
            raw.settimeout(_remaining(deadline))
            with context.wrap_socket(raw, server_hostname=parts.hostname) as tls:
                tls.deadline = deadline
                tls.settimeout(_remaining(deadline))
                conn = http.client.HTTPSConnection(parts.hostname, context=context)
                conn.sock = tls
                conn.auto_open = False
                try:
                    target = (parts.path or "/") + ("?" + parts.query if parts.query else "")
                    conn.request("GET", target, headers={
                        "User-Agent": "PulseMarkets/1.0", "Connection": "close",
                    })
                    with conn.getresponse() as response:
                        return _read(response)
                finally:
                    conn.close()
    raise OSError("Could not connect to feed")


class _FeedTree(ET.TreeBuilder):
    depth = count = 0

    def doctype(self, *args):
        raise ValueError("DTD is not permitted")

    def start_ns(self, prefix, uri):
        if len(uri) > 512:
            raise ValueError("XML namespace too long")

    def start(self, tag, attrs):
        self.depth += 1
        self.count += 1
        if self.depth > 40 or self.count > 20000 or len(attrs.get(_BASE, "")) > 4096:
            raise ValueError("Feed XML too complex")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        node = super().end(tag)
        if tag.rsplit("}", 1)[-1].lower() in ("script", "style"):
            node.clear()
        return node


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _text(node, limit=300):
    if node is None:
        return ""
    parser = _PlainText()
    parser.feed(" ".join(node.itertext())[:16384])
    parser.close()
    return " ".join(" ".join(parser.parts).split())[:limit]


def _date(value):
    if not value or len(value) > 128:
        return None
    try:
        try:
            dt = datetime.fromisoformat(value.strip())
        except ValueError:
            dt = parsedate_to_datetime(value.strip())
        return dt.astimezone(UTC).isoformat() if dt.tzinfo else None
    except (ValueError, OverflowError, TypeError):
        return None


def _article(entry, base, ns, atom):
    if atom:
        link = next((node for node in entry.findall(ns + "link")
                     if node.get("rel", "alternate") == "alternate" and node.get("href")), None)
        if link is None:
            return None
        base = urljoin(base, link.get(_BASE, ""))
        href = link.get("href")
        key = entry.findtext(ns + "id")
        date = _date(entry.findtext(ns + "published")) or _date(entry.findtext(ns + "updated"))
        detail = _text(entry.find(ns + "summary"), 600) or _text(entry.find(ns + "content"), 600)
    else:
        href = entry.findtext("link")
        key = entry.findtext("guid")
        if not href and key and key.lower().startswith(("http://", "https://")):
            if entry.find("guid").get("isPermaLink", "true").lower() != "false":
                href = key
        date = _date(entry.findtext("pubDate")) or _date(entry.findtext(_DC_DATE))
        detail = _text(entry.find("description"), 600) or _text(entry.find(_ENCODED), 600)
    title = _text(entry.find(ns + "title")) or detail[:300]
    if not title or not href or not href.strip():
        return None
    url = _url(urljoin(base, href.strip())).geturl()
    return dict(title=title, detail=detail, time=date, url=url, id=(key or "").strip() or url)


def _parse(data, source):
    if len(data) > _MAX_BYTES:
        raise ValueError("Feed too large")
    root = ET.fromstring(data, parser=ET.XMLParser(target=_FeedTree()))
    atom = root.tag in (_ATOM + "feed", "feed")
    ns = _ATOM if root.tag == _ATOM + "feed" else ""
    channel = root if atom else root.find("channel")
    if channel is None or (not atom and root.tag != "rss"):
        raise ValueError("Expected RSS or Atom")
    base = urljoin(source, root.get(_BASE, ""))
    if not atom:
        base = urljoin(base, channel.get(_BASE, ""))
    articles = []
    for entry in channel.findall(ns + "entry" if atom else "item"):
        try:
            item = _article(entry, urljoin(base, entry.get(_BASE, "")), ns, atom)
        except ValueError:
            continue  # A bad article link does not invalidate the entire feed.
        if item:
            item["id"] = hashlib.sha256((source + "\0" + item["id"]).encode()).hexdigest()
            articles.append(item)

    items = []
    ids, urls = set(), set()
    for item in sorted(articles, key=lambda i: i["time"] or "", reverse=True):
        if item["id"] not in ids and item["url"] not in urls:
            ids.add(item["id"])
            urls.add(item["url"])
            items.append(item)
            if len(items) == 30:
                break
    return {"title": _text(channel.find(ns + "title")) or urlsplit(source).hostname, "items": items}


def fetch_feed(url: str) -> dict:
    """Fetch one HTTPS feed. Failures propagate so callers can retain cached data."""
    parts = _url(url, feed=True)
    return _parse(_download(parts, url in _OFFICIAL), url)
