"""Fetch and cache real Indian news across 8 distinct days from 17 publisher RSS feeds."""
from __future__ import annotations

import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from email.utils import parsedate_to_datetime
from pathlib import Path

DEFAULT_TRAIN_DATES = ["2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"]
DEFAULT_FINAL_DATES = ["2026-12-29", "2026-12-30", "2026-12-31"]

# 17 verified live Indian news RSS feeds (cricket/football/sports, Bollywood/films/music/celebs, India politics/business/tech)
INDIA_FEEDS: list[tuple[str, str]] = [
    ("sports", "https://www.thehindu.com/sport/feeder/default.rss"),
    ("sports", "https://indianexpress.com/section/sports/feed/"),
    ("sports", "https://timesofindia.indiatimes.com/rssfeeds/4719148.cms"),
    ("sports", "https://feeds.feedburner.com/ndtvsports-latest"),
    ("sports", "https://www.espncricinfo.com/rss/content/story/feeds/0.xml"),
    ("entertainment", "https://www.thehindu.com/entertainment/feeder/default.rss"),
    ("entertainment", "https://indianexpress.com/section/entertainment/feed/"),
    ("entertainment", "https://timesofindia.indiatimes.com/rssfeeds/1081479906.cms"),
    ("entertainment", "https://feeds.feedburner.com/ndtvmovies-latest"),
    ("current_affairs", "https://www.thehindu.com/news/national/feeder/default.rss"),
    ("current_affairs", "https://www.thehindu.com/business/feeder/default.rss"),
    ("current_affairs", "https://indianexpress.com/section/india/feed/"),
    ("current_affairs", "https://indianexpress.com/section/business/feed/"),
    ("current_affairs", "https://indianexpress.com/section/technology/feed/"),
    ("current_affairs", "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms"),
    ("current_affairs", "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms"),
    ("current_affairs", "https://feeds.feedburner.com/ndtvnews-india-news"),
]

STOPWORDS = {
    "ABOUT", "AFTER", "AGAIN", "AGAINST", "AHEAD", "ALSO", "AMONG", "ANOTHER",
    "AROUND", "BACK", "BEEN", "BEFORE", "BEING", "BETWEEN", "BOTH", "COULD",
    "DAILY", "DAYS", "DOES", "DOWN", "DURING", "EACH", "EARLY", "EVEN", "EVERY",
    "FIRST", "FROM", "FULL", "GOOD", "GREAT", "HAVE", "HERE", "HIGH", "HOME",
    "INDIA", "INDIAN", "INTO", "JUST", "KEEP", "KNOW", "LAST", "LATE", "LATER",
    "LEFT", "LIKE", "LIVE", "LONG", "LOOK", "MADE", "MAKE", "MANY", "MORE",
    "MOST", "MUCH", "MUST", "NAME", "NEAR", "NEED", "NEWS", "NEXT", "NONE",
    "ONLY", "OPEN", "OTHER", "OVER", "PART", "PLAN", "PLAY", "POST", "SAID",
    "SAME", "SAYS", "SEEN", "SHOW", "SIDE", "SOME", "SOON", "STILL", "SUCH",
    "TAKE", "TALK", "TELL", "THAN", "THAT", "THEIR", "THEM", "THEN", "THERE",
    "THESE", "THEY", "THING", "THINK", "THIS", "THOSE", "THREE", "TIME", "TIMES",
    "TODAY", "TOLD", "TURN", "UNDER", "UNTIL", "VERY", "VIEW", "WANT", "WEEK",
    "WEEKS", "WELL", "WERE", "WHAT", "WHEN", "WHERE", "WHICH", "WHILE", "WHOLE",
    "WILL", "WITH", "WITHIN", "WITHOUT", "WORD", "WORK", "WORLD", "WOULD", "YEAR",
    "YEARS", "YOUR", "HTTPS", "HTTP", "WATCH", "VIDEO", "PHOTOS", "REPORT",
    "REVIEW", "UPDATE", "STORY", "NDTV", "MONDAY", "TUESDAY", "WEDNESDAY",
    "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY", "DECEMBER", "JANUARY",
    "FEBRUARY", "MARCH", "APRIL", "JUNE", "JULY", "AUGUST", "SEPTEMBER",
    "OCTOBER", "NOVEMBER", "DOESN", "DIDN", "WASN", "WEREN", "ISN", "AREN",
    "HASN", "HAVEN", "HADN", "WOULDN", "COULDN", "SHOULDN", "ANALYSIS",
    "PAYS", "AGREES", "OWNER", "CALLS", "BEST", "STAR", "STARS", "FOUR",
    "FIVE", "LOOKS", "READY", "READ", "QUIZ", "PODCAST", "CHECK", "REVEALS",
    "SHARES", "OPENS", "BREAKS", "AHEAD", "REACT", "REACTS", "AFFECTS", "EXPLAINS",
}

TAG_RE = re.compile(r"<[^>]+>")
WORD_RE = re.compile(r"\b[A-Za-z]{4,8}\b(?!'(?:t|ve|re|ll|d|m)\b)")
SOURCE_SUFFIX_RE = re.compile(r"\s+[-|]\s+(?:The Hindu|Indian Express|Times of India|NDTV|ESPNcricinfo)[A-Za-z0-9 .&']*$", re.I)
PREFIX_NOISE_RE = re.compile(r"^(?:Analysis|Watch|Video|Live|Opinion|Exclusive|Review|Podcast|Listen|Explained):\s*", re.I)


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(TAG_RE.sub(" ", raw))
    return re.sub(r"\s+", " ", text).strip()


def _clean_headline(raw_title: str) -> str:
    title = _clean_text(raw_title)
    title = PREFIX_NOISE_RE.sub("", title)
    title = SOURCE_SUFFIX_RE.sub("", title)
    return title.strip()


def extract_candidates(headline: str, full_text: str) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for txt in (headline, full_text):
        for m in WORD_RE.findall(txt):
            w = m.upper()
            if w in STOPWORDS or w in seen:
                continue
            if not any(ch in "AEIOUY" for ch in w):
                continue
            seen.add(w)
            out.append(w)
    return out


def _parse_rss(url: str, topic: str, timeout: int = 12) -> list[dict]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        root = ET.fromstring(resp.read())
    parsed = []
    for node in root.findall("./channel/item"):
        link = (node.findtext("link") or "").strip()
        raw_title = node.findtext("title") or ""
        headline = _clean_headline(raw_title)
        full_text = _clean_text(node.findtext("description"))
        pub_raw = (node.findtext("pubDate") or "").strip()
        if not link.startswith("http") or not headline or not pub_raw:
            continue
        try:
            pub_date = parsedate_to_datetime(pub_raw).date().isoformat()
        except Exception:
            continue
        if not full_text or len(full_text) < 20:
            full_text = headline
        cands = extract_candidates(headline, full_text)
        if not cands:
            continue
        parsed.append({
            "topic": topic,
            "title": headline,
            "headline": headline,
            "full_text": full_text[:400],
            "url": link,
            "published_date": pub_date,
            "candidates": cands,
        })
    return parsed


def fetch_and_cache_days(
    target_dates: list[str],
    cache_dir: Path = Path("cache"),
    refresh: bool = False,
) -> dict[str, list[dict]]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, list[dict]] = {}
    missing_dates = []
    for d in target_dates:
        fp = cache_dir / f"india_news_{d}.json"
        if fp.exists() and not refresh:
            data = json.loads(fp.read_text(encoding="utf-8"))
            if data.get("items"):
                result[d] = data["items"]
                continue
        missing_dates.append(d)

    if not missing_dates:
        return result

    buckets: dict[str, list[dict]] = {d: [] for d in missing_dates}
    seen_urls: set[str] = set()
    for topic, url in INDIA_FEEDS:
        try:
            items = _parse_rss(url, topic, timeout=12)
        except Exception as exc:
            print(f"[news] skip {url}: {exc}")
            continue
        for it in items:
            d = it["published_date"]
            if d in buckets and it["url"] not in seen_urls:
                seen_urls.add(it["url"])
                buckets[d].append(it)

    for d in missing_dates:
        if not buckets[d]:
            continue
        fp = cache_dir / f"india_news_{d}.json"
        fp.write_text(
            json.dumps({"news_date": d, "items": buckets[d]}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        result[d] = buckets[d]
    return result


if __name__ == "__main__":
    all_dates = DEFAULT_TRAIN_DATES + DEFAULT_FINAL_DATES
    data = fetch_and_cache_days(all_dates, refresh=True)
    for d in all_dates:
        c = Counter(it["topic"] for it in data.get(d, []))
        print(f"{d}: total={len(data.get(d, [])):3d}  S={c['sports']:3d}  E={c['entertainment']:3d}  CA={c['current_affairs']:3d}")
