"""Collect publication metadata from the frontier registry's first-party RSS feeds."""

import hashlib
import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from xml.etree import ElementTree

from ..frontier_radar import FrontierError, REGISTRY


FEEDS = REGISTRY["feeds"]
_LOCKS = {feed["id"]: threading.Lock() for feed in FEEDS}
_CACHE = {}
_MAX_BYTES = 2 * 1024 * 1024


class _FixedFeedURL(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_feed(url):
    request = urllib.request.Request(url, headers={"User-Agent": "ResearchAgent/1.0 (RSS reader)"})
    with urllib.request.build_opener(_FixedFeedURL).open(request, timeout=8) as response:
        return response.read(_MAX_BYTES + 1)


def _entries(data, feed_url):
    if len(data) > _MAX_BYTES or b"<!ENTITY" in data.upper():
        raise ValueError("unsupported RSS document")
    channel = ElementTree.fromstring(data).find("channel")
    if channel is None:
        raise ValueError("missing RSS channel")
    articles = {}
    for item in channel.findall("item"):
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        parsed = urlsplit(url)
        if not title or parsed.scheme != "https" or parsed.netloc != urlsplit(feed_url).netloc:
            continue
        try:
            date = parsedate_to_datetime(item.findtext("pubDate") or "")
            if date.tzinfo is None:
                continue
            published = date.astimezone(timezone.utc).date().isoformat()
        except (ValueError, TypeError, OverflowError):
            continue
        tags = sorted({node.text.strip() for node in item.findall("category") if node.text and node.text.strip()})
        articles[url] = {"title": title, "url": url, "published": published, "tags": tags}
    if channel.findall("item") and not articles:
        raise ValueError("no readable RSS entries")
    return list(articles.values())


def _snapshot(feed):
    key = feed["id"]
    with _LOCKS[key]:
        previous = _CACHE.get(key)
        if previous and time.monotonic() < previous[0]:
            return previous[1]
        receipt = {"publisher": feed["publisher"], "url": feed["url"],
                   "fetched_at": datetime.now(timezone.utc).isoformat(), "status": "ok"}
        articles = []
        try:
            raw = _read_feed(feed["url"])
            articles = _entries(raw, feed["url"])
            receipt["feed_sha256"] = hashlib.sha256(raw).hexdigest()
        except urllib.error.HTTPError as exc:
            receipt.update(status="error", error="HTTP %d" % exc.code)
        except (OSError, ValueError, http.client.HTTPException, ElementTree.ParseError) as exc:
            receipt.update(status="error", error=type(exc).__name__)
        snapshot = (receipt, articles)
        _CACHE[key] = (time.monotonic() + 60, snapshot)
        return snapshot


def search_frontier_signals(arguments):
    if set(arguments) - {"allow_network", "year", "keywords"}:
        raise FrontierError("仅支持检索已注册的官方订阅源")
    if arguments.get("allow_network") is not True:
        raise FrontierError("检索官方订阅源需要显式设置 allow_network=true")
    year, terms = arguments.get("year"), arguments.get("keywords")
    if type(year) is not int or not 2000 <= year <= 2100:
        raise FrontierError("年份应在 2000–2100 之间")
    if not isinstance(terms, list) or not 1 <= len(terms) <= 8 or not all(
        isinstance(term, str) and 1 <= len(term.strip()) <= 80 for term in terms
    ):
        raise FrontierError("请提供 1–8 个关键词，每个最长 80 字符")
    terms = list(dict.fromkeys(term.strip() for term in terms))
    coverage, signals = [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        snapshots = list(pool.map(_snapshot, FEEDS))
    for feed, (receipt, articles) in zip(FEEDS, snapshots):
        dates = sorted(a["published"] for a in articles)
        matched = 0
        for article in articles:
            if int(article["published"][:4]) != year:
                continue
            searchable = " ".join([article["title"]] + article["tags"]).casefold()
            matches = [term for term in terms if term.casefold() in searchable]
            if not matches:
                continue
            canonical = json.dumps(article, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            signals.append({"id": feed["id"] + "-" + digest[:16], "year": year,
                            "title": article["title"], "source_id": feed["id"], "source_type": "news",
                            "source_sha256": digest, "evidence_ref": article["url"], "keywords": matches,
                            "concepts": article["tags"], "fixture": False, "metadata": article})
            matched += 1
        coverage.append(dict(receipt, entries=len(articles), matched=matched,
                             earliest=dates[0] if dates else None, latest=dates[-1] if dates else None))
    return {"schema": "frontier-signal-search-0.1", "year": year, "keywords": terms, "coverage": coverage,
            "signals": signals, "problems": [], "existing_solutions": [], "technical_combinations": [],
            "saturation_evidence_complete": False}
