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
PER_SOURCE = 3         # at most this many stories per publisher in one category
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
# Google's Technology feed also carries sport, medical papers and puzzles: drop them.
JUNK_SRC = {"cricinfo", "espncricinfo", "plos", "urotoday", "news-medical", "medical xpress",
            "cricbuzz", "sportstar", "crictracker", "youtube", "nature", "mdpi",
            "springer", "sciencedirect", "frontiers", "wiley", "biorxiv", "medrxiv"}
JUNK = re.compile(r"\bwordle\b|\bconnections hints?\b|\bstrands hints?\b|\bcrossword\b|\bhoroscope\b"
                  r"|\bt20i?\b|\bodi\b|\bwickets?\b|\bmatch squads?\b|\bipl\b|\bpatients\b|\bclinical\b"
                  r"|\bcasino\b|\bbetting\b|\bgambling\b|\blottery\b|\bexpression of concern\b", re.I)

HOWTO = [
    ("How-to", "how to iPhone OR Android OR Windows OR Mac OR WhatsApp OR Gmail OR ChatGPT", 7, "how to"),
]


def feed_url(cat, q, days=2):
    params = urllib.parse.urlencode({"hl": HL, "gl": GL, "ceid": CEID})
    if q.startswith("http"):
        return f"{q}?{params}"
    query = urllib.parse.quote_plus(f"({q}) when:{days}d")
    return f"https://news.google.com/rss/search?q={query}&{params}"


def get(url, tries=3):
    """Fetch a feed. Google News sometimes answers 503/429 to GitHub's servers
    for a minute or two, so wait and try again before giving up."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Byteside news bot)"})
    for n in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read()
        except Exception as e:
            code = getattr(e, "code", None)
            if n == tries - 1 or (code is not None and code not in (429, 500, 502, 503, 504)):
                raise
            wait = 20 * (n + 1)
            print(f"  retry in {wait}s ({e})", file=sys.stderr)
            time.sleep(wait)


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", re.sub(r"^www\.", "", s.strip().lower()))


def strip_source(title, src):
    """Remove trailing " - Publisher" tags, including doubled ones such as
    "... - GSMArena.com news - GSMArena.com"."""
    n = norm(src)
    while n:
        m = re.search(r"\s+[-|–]\s+([^-|–]{2,60})$", title)
        if not m:
            break
        tail = norm(m.group(1))
        if not tail or not (tail.startswith(n) or n.startswith(tail)):
            break
        title = title[: m.start()].strip()
    return title


def is_junk(x):
    return norm(x["src"]) in {norm(j) for j in JUNK_SRC} or bool(JUNK.search(x["t"]))


def parse(xml_bytes, cat):
    root = ET.fromstring(xml_bytes)
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        src_el = it.find("source")
        src = (src_el.text or "").strip() if src_el is not None else ""
        src = re.sub(r"\s*[-|–]\s*$", "", src)
        title = strip_source(title, src)
        src = re.sub(r"^www\.", "", src, flags=re.I)
        try:
            ts = int(parsedate_to_datetime(it.findtext("pubDate")).timestamp())
        except Exception:
            ts = int(time.time())
        if title and link.startswith("https://"):
            out.append({"t": title, "src": src, "url": link, "ts": ts, "cat": cat})
    return out


def key(title):
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()[:80]


def give_up(path, max_hours, msg):
    """Google News being briefly unavailable is not worth a failed run (and an
    email): keep the last file and warn. Fail only if the file is getting stale."""
    age = None
    try:
        age = (time.time() - datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["updated"]).timestamp()) / 3600
    except Exception:
        pass
    if age is not None and age < max_hours:
        print(f"::warning::{msg} (Google News unavailable; last update {age:.1f} h ago)")
        return
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def main():
    now = time.time()
    seen, items, failed = set(), [], []
    for cat, q in FEEDS.items():
        try:
            got = parse(get(feed_url(cat, q)), cat)
        except Exception as e:  # one bad feed should not sink the rest
            failed.append(cat)
            print(f"warn: {cat} feed failed: {e}", file=sys.stderr)
            if len(failed) >= 2 and not items:
                print("warn: Google News looks unavailable; stopping early", file=sys.stderr)
                break
            continue
        got = [x for x in got if now - x["ts"] < MAX_AGE_HOURS * 3600 and not is_junk(x)]
        got.sort(key=lambda x: -x["ts"])
        kept, per_src = 0, {}
        for x in got:
            k = key(x["t"])
            if k in seen or per_src.get(x["src"], 0) >= PER_SOURCE:
                continue
            seen.add(k)
            per_src[x["src"]] = per_src.get(x["src"], 0) + 1
            items.append(x)
            kept += 1
            if kept >= PER_FEED:
                break
        time.sleep(1)

    if not items:
        # keep the last good file instead of publishing an empty page
        give_up(OUT, 12, "no stories fetched; news.json left unchanged")
        return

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
    out, fails = [], 0
    for cat, q, days, must in specs:
        if fails >= 2 and not out:
            break  # Google News looks unavailable: don't spend minutes retrying every feed
        try:
            got = parse(get(feed_url(cat, q, days)), cat)
        except Exception as e:
            fails += 1
            print(f"warn: {cat} ({q}) failed: {e}", file=sys.stderr)
            continue
        got = [x for x in got if must in x["t"].lower() and not is_junk(x)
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
        give_up(PAGES_OUT, 72, "nothing fetched; pages.json left unchanged")
        return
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
