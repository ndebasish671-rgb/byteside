"""Fetch tech headlines from Google News RSS for the Byteside site.

  python scripts/fetch_news.py          -> news.json (every 30 min, .github/workflows/news.yml)
  python scripts/fetch_news.py --pages  -> pages.json: reviews, best picks and how-to guides
                                           (daily, .github/workflows/pages.yml)
Uses only the Python standard library, so nothing needs installing.
Only headlines, source names, times and links are saved: every story links
out to the publisher's own page.
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

# Edition: India English. For the US use HL="en-US", GL="US", CEID="US:en".
HL, GL, CEID = "en-IN", "IN", "IN:en"

FEEDS = {
    "Top": "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY",
    "AI": "artificial intelligence OR ChatGPT OR Gemini OR Claude AI",
    "Laptops": "laptop OR MacBook OR Windows PC",
    "Phones": "smartphone OR iPhone OR Android phone",
    "Gaming": "video games OR PlayStation OR Xbox OR Nintendo OR Steam OR graphics card -casino -betting -gambling -lottery -commission",
    "Security": "cybersecurity OR data breach OR malware OR hackers",
    "Audio": "earbuds OR headphones OR speakers",
}
PER_FEED = 15          # stories kept per category
MAX_AGE_HOURS = 72     # drop anything older than this
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "news.json"
PAGES_OUT = ROOT / "pages.json"

# Daily sections: (category, search words, days to look back, word the title must contain)
REVIEWS = [
    ("Laptops", "laptop review", 10, "review"),
    ("Phones", "smartphone review OR phone review", 10, "review"),
    ("Audio", "earbuds review OR headphones review OR speaker review", 14, "review"),
    ("Gaming", "monitor review OR graphics card review OR gaming review", 10, "review"),
    ("Wearables", "smartwatch review OR fitness tracker review", 14, "review"),
    ("Tablets", "tablet review OR iPad review", 14, "review"),
]
BEST = [
    ("Laptops", "best laptops", 30, "best"),
    ("Phones", "best phones OR best smartphones", 30, "best"),
    ("Audio", "best earbuds OR best headphones", 30, "best"),
    ("Gaming", "best gaming monitors OR best graphics cards OR best games", 30, "best"),
]
HOWTO = [
    ("How-to", "how to iPhone OR Android OR Windows OR Mac OR WhatsApp OR Gmail OR ChatGPT", 7, "how to"),
]


def feed_url(cat, q, days=2):
    params = urllib.parse.urlencode({"hl": HL, "gl": GL, "ceid": CEID})
    if q.startswith("http"):
        return f"{q}?{params}"
    query = urllib.parse.quote_plus(f"({q}) when:{days}d")
    return f"https://news.google.com/rss/search?q={query}&{params}"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Byteside news bot)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def parse(xml_bytes, cat):
    root = ET.fromstring(xml_bytes)
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        src_el = it.find("source")
        src = (src_el.text or "").strip() if src_el is not None else ""
        src = re.sub(r"\s*[-|–]\s*$", "", src)
        src = re.sub(r"^www\.", "", src, flags=re.I)
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3].strip()
        try:
            ts = int(parsedate_to_datetime(it.findtext("pubDate")).timestamp())
        except Exception:
            ts = int(time.time())
        if title and link.startswith("https://"):
            out.append({"t": title, "src": src, "url": link, "ts": ts, "cat": cat})
    return out


def key(title):
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()[:80]


def main():
    now = time.time()
    seen, items, failed = set(), [], []
    for cat, q in FEEDS.items():
        try:
            got = parse(get(feed_url(cat, q)), cat)
        except Exception as e:  # one bad feed should not sink the rest
            failed.append(cat)
            print(f"warn: {cat} feed failed: {e}", file=sys.stderr)
            continue
        got = [x for x in got if now - x["ts"] < MAX_AGE_HOURS * 3600]
        got.sort(key=lambda x: -x["ts"])
        kept = 0
        for x in got:
            k = key(x["t"])
            if k in seen:
                continue
            seen.add(k)
            items.append(x)
            kept += 1
            if kept >= PER_FEED:
                break
        time.sleep(1)

    if not items:
        # keep the last good file instead of publishing an empty page
        print("error: no stories fetched; news.json left unchanged", file=sys.stderr)
        sys.exit(1)

    items.sort(key=lambda x: -x["ts"])
    data = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Google News",
        "failed": failed,
        "items": items,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"saved {len(items)} stories to {OUT.name}")


def section(specs, per_cat, seen):
    out = []
    for cat, q, days, must in specs:
        try:
            got = parse(get(feed_url(cat, q, days)), cat)
        except Exception as e:
            print(f"warn: {cat} ({q}) failed: {e}", file=sys.stderr)
            continue
        got = [x for x in got if must in x["t"].lower()
               and not (must == "best" and re.search(r"\bdeals?\b|% off|\$\d+ off|price drop", x["t"].lower()))]
        got.sort(key=lambda x: -x["ts"])
        kept = 0
        for x in got:
            k = key(x["t"])
            if k in seen:
                continue
            seen.add(k)
            out.append(x)
            kept += 1
            if kept >= per_cat:
                break
        time.sleep(1)
    return out


def pages():
    seen = set()
    data = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Google News",
        "reviews": section(REVIEWS, 3, seen),
        "best": section(BEST, 4, seen),
        "howto": section(HOWTO, 8, seen),
    }
    counts = {k: len(data[k]) for k in ("reviews", "best", "howto")}
    if not any(counts.values()):
        print("error: nothing fetched; pages.json left unchanged", file=sys.stderr)
        sys.exit(1)
    if PAGES_OUT.exists():  # a section that came back empty keeps yesterday's stories
        try:
            old = json.loads(PAGES_OUT.read_text(encoding="utf-8"))
            for k, n in counts.items():
                if not n and old.get(k):
                    data[k] = old[k]
        except Exception:
            pass
    PAGES_OUT.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"saved pages.json: {counts}")


if __name__ == "__main__":
    pages() if "--pages" in sys.argv else main()
