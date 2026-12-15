"""Fetch the latest tech headlines from Google News RSS and save them to news.json.

Runs on a schedule in GitHub Actions (see .github/workflows/news.yml).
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
OUT = Path(__file__).resolve().parent.parent / "news.json"


def feed_url(cat, q):
    params = urllib.parse.urlencode({"hl": HL, "gl": GL, "ceid": CEID})
    if q.startswith("http"):
        return f"{q}?{params}"
    query = urllib.parse.quote_plus(f"({q}) when:2d")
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


if __name__ == "__main__":
    main()
