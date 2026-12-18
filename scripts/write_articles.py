"""Write Byteside's daily AI articles with Google's free Gemini API.

Runs once a day in GitHub Actions (.github/workflows/articles.yml) and needs
a free Gemini API key saved as the repository secret GEMINI_API_KEY.

It writes two articles from that day's real headlines in news.json:
  1. "Today in tech": a briefing on the day's biggest stories.
  2. "Explained": a plain-English explainer on one idea in the news.

To keep them honest, the model sees only real headlines, may not invent
facts, numbers or quotes, and cites stories by number. Links come from
news.json, never from the model. Articles are saved to articles.json
(the newest 30 are kept) and labelled as AI-written on the site.
Uses only the Python standard library.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEWS = ROOT / "news.json"
OUT = ROOT / "articles.json"
KEEP = 30
IST = timezone(timedelta(hours=5, minutes=30))
API = "https://generativelanguage.googleapis.com/v1beta"
# Tried in order; the first one this key can use is picked. Google renames
# models over time, so any other free "flash" model is the fallback.
# Flash-Lite first: fastest, and the most generous free daily quota.
PREFERRED = ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
             "gemini-flash-latest", "gemini-3.8-flash", "gemini-2.5-flash-lite", "gemini-2.5-flash"]

RULES = """You write for Byteside, a tech news site for everyday readers in India and worldwide.
Rules you must follow:
- Use ONLY what the numbered headlines say, plus widely known background that will not have changed (how a technology works, what a company makes).
- Never invent facts, numbers, prices, dates, quotes, specs or names that are not in the headlines.
- When a headline is a claim, rumour or report, say so ("reportedly", "according to"); do not state it as settled fact.
- Cite the headlines you use by their numbers in "refs" only; never put numbers like [3] in the text.
- Plain, friendly English. Short sentences. No hype, no emojis, no clickbait, no markdown.
- Reply with JSON only, in exactly the shape asked for."""


def log(msg):
    print(msg, file=sys.stderr)


def call(path, key, body=None, timeout=150):
    req = urllib.request.Request(
        f"{API}/{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def pick_models(key):
    try:
        listed = call("models?pageSize=200", key).get("models", [])
    except Exception as e:
        log(f"warn: could not list models ({e}); trying defaults")
        return PREFERRED
    ok = [m["name"].split("/", 1)[1] for m in listed
          if "generateContent" in m.get("supportedGenerationMethods", [])]
    order = [m for m in PREFERRED if m in ok]
    order += [m for m in ok if "flash" in m and m not in order and not re.search(r"tts|image|live|audio|embed|preview|exp", m)]
    return (order or PREFERRED)[:5]


def generate(key, models, prompt):
    base = {
        "systemInstruction": {"parts": [{"text": RULES}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.5,
                             "maxOutputTokens": 4096},
    }
    last = None
    for model in models:
        # ask for little or no "thinking" so the reply comes back fast; some models
        # don't accept the setting, so fall back to sending none
        variants = [{"thinkingLevel": "low"}, {"thinkingBudget": 0}, None]
        busy = 0
        while variants:
            think = variants[0]
            body = json.loads(json.dumps(base))
            if think:
                body["generationConfig"]["thinkingConfig"] = think
            t0 = time.time()
            try:
                res = call(f"models/{model}:generateContent", key, body)
                cand = res["candidates"][0]
                parts = cand.get("content", {}).get("parts", [])
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
                log(f"{model} answered in {time.time() - t0:.0f}s ({cand.get('finishReason')})")
                return as_object(json.loads(text)), model
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:200].replace("\n", " ")
                last = f"{model}: HTTP {e.code} {detail}"
                log(f"warn: {last}")
                if e.code == 400 and think:
                    variants.pop(0)          # setting not supported: try the next one
                    continue
                if e.code in (429, 500, 503) and busy < 2:
                    busy += 1
                    time.sleep(25 * busy)    # busy or over the per-minute limit: wait, retry
                    continue
                break                        # anything else: next model
            except Exception as e:           # timeout or bad JSON: next model, don't wait again
                last = f"{model}: {e} after {time.time() - t0:.0f}s"
                log(f"warn: {last}")
                break
    raise RuntimeError(f"no model could write the article ({last})")


def as_object(data):
    """The model sometimes wraps its answer in a list ([{...}]). Unwrap it so the
    article isn't lost; anything that still isn't an object is a bad reply."""
    while isinstance(data, list) and data:
        data = next((d for d in data if isinstance(d, (dict, list))), None)
    if not isinstance(data, dict):
        raise ValueError("reply was not a JSON object")
    return data


def dicts(v):
    return [x for x in (v if isinstance(v, list) else []) if isinstance(x, dict)]


def clean(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    s = re.sub(r"[*#_`]+", "", s)
    s = re.sub(r"\s*\[\d+(?:\s*[,-]\s*\d+)*\]", "", s)  # citation numbers belong in refs, not the text
    return s[:n]


def refs_to_sources(refs, pool):
    out, seen = [], set()
    for r in (refs if isinstance(refs, list) else [refs] if refs is not None else []):
        try:
            i = int(r) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(pool) and i not in seen:
            seen.add(i)
            x = pool[i]
            out.append({"t": x["t"], "src": x["src"], "url": x["url"]})
    return out


def headline_list(pool):
    return "\n".join(f"[{i + 1}] ({x['cat']}) {x['t']} — {x['src']}" for i, x in enumerate(pool))


def briefing(key, models, pool, day):
    prompt = f"""Today's tech headlines:
{headline_list(pool)}

Write today's "Today in tech" briefing. Pick the 5 or 6 most important, varied stories (skip duplicates, gambling, celebrity gossip).
JSON shape:
{{"title": "Today in tech: <the biggest story in a few words>",
  "dek": "<one sentence on what today's briefing covers>",
  "items": [{{"heading": "<short plain headline>", "text": "<2-3 sentences: what was reported, then why it matters to readers>", "refs": [<headline numbers>]}}]}}"""
    data, model = generate(key, models, prompt)
    items = []
    for it in dicts(data.get("items"))[:7]:
        src = refs_to_sources(it.get("refs"), pool)
        if not src:
            continue  # nothing we can link to: drop it rather than publish unsourced text
        items.append({"h": clean(it.get("heading"), 120), "p": clean(it.get("text"), 700), "sources": src})
    if len(items) < 3:
        raise RuntimeError("briefing had too few sourced items")
    return {
        "id": f"{day}-briefing", "kind": "briefing", "date": day, "model": model,
        "title": clean(data.get("title"), 140) or f"Today in tech, {day}",
        "dek": clean(data.get("dek"), 240),
        "sections": items,
    }


def explainer(key, models, pool, day, recent_titles):
    avoid = "; ".join(recent_titles[:12]) or "none"
    prompt = f"""Today's tech headlines:
{headline_list(pool)}

Pick ONE technology, concept or term from these headlines that everyday readers would like explained
(for example a type of chip, a security threat, an AI feature, a display technology). Avoid topics already explained recently: {avoid}.
Write a 450-650 word explainer. Explain how it works and why it matters using stable background knowledge;
mention today's news only as reported in the headlines, citing them.
JSON shape:
{{"title": "Explained: <topic as a question or plain phrase>",
  "dek": "<one sentence promise of what the reader will understand>",
  "sections": [{{"heading": "<short heading>", "text": "<a paragraph>"}}],
  "refs": [<numbers of the headlines that made this topic newsworthy>]}}
Use 4 to 6 sections."""
    data, model = generate(key, models, prompt)
    secs = [{"h": clean(s.get("heading"), 120), "p": clean(s.get("text"), 1600)}
            for s in dicts(data.get("sections"))[:7] if clean(s.get("text"), 10)]
    sources = refs_to_sources(data.get("refs"), pool)
    if len(secs) < 3 or not sources:
        raise RuntimeError("explainer was incomplete or unsourced")
    return {
        "id": f"{day}-explainer", "kind": "explainer", "date": day, "model": model,
        "title": clean(data.get("title"), 140), "dek": clean(data.get("dek"), 240),
        "sections": secs, "sources": sources,
    }


REEL_RULES = """You write scripts for @deba.venom, an Instagram account posting a daily animated
computer and AI explainer Reel in English for everyday viewers.
Rules you must follow:
- Use ONLY facts in the article you are given. Never add numbers, names, dates or claims it does not contain.
- 45 to 60 seconds spoken: about 120 to 150 words of voiceover in total.
- Open with a hook in the first 2 seconds: a question or surprising angle, not "Hi guys".
- Short spoken sentences, simple words, no jargon without explaining it.
- On-screen text: 2 to 6 words per scene.
- Visual ideas suit simple animation: icons, screens, arrows, diagrams. No real people's faces or logos.
- Do not write the closing line; it is added for you.
- Reply with JSON only, in exactly the shape asked for."""


# Every Reel mentions Byteside: spoken at the end, on screen, and in the caption.
END_SCENE = {"voice": "Want the full story? It's on Byteside, link in bio. Follow for a new explainer every day.",
             "onscreen": "Full story: Byteside · link in bio",
             "visual": "End card: Byteside logo, the site address and an arrow pointing up to the profile link"}
CAPTION_LINE = "📰 Daily tech news on Byteside, link in bio."


def reel(key, models, art):
    text = "\n".join(f"{x['h']}: {x['p']}" for x in art["sections"])
    prompt = f"""Article: {art['title']}
{art['dek']}

{text}

Turn this into a Reel script.
JSON shape:
{{"hook": "<first line spoken, under 12 words>",
  "scenes": [{{"voice": "<what is said>", "onscreen": "<2-6 words>", "visual": "<animation idea>"}}],
  "cta": "<closing line>",
  "caption": "<Instagram caption, 1-3 short sentences, no hashtags>",
  "hashtags": ["<8 to 12 relevant hashtags without the # sign>"]}}
Use 5 to 7 scenes; the hook is spoken in scene 1."""
    global RULES
    saved, RULES = RULES, REEL_RULES
    try:
        data, model = generate(key, models, prompt)
    finally:
        RULES = saved
    scenes = [{"voice": clean(x.get("voice"), 400), "onscreen": clean(x.get("onscreen"), 60), "visual": clean(x.get("visual"), 200)}
              for x in dicts(data.get("scenes"))[:8] if clean(x.get("voice"), 5)]
    tags = []
    for t in (data.get("hashtags") if isinstance(data.get("hashtags"), list) else [])[:14]:
        t = re.sub(r"[^0-9A-Za-z_]", "", str(t))
        if t and t.lower() not in [x.lower() for x in tags]:
            tags.append(t)
    if len(scenes) < 3:
        raise RuntimeError("reel script was incomplete")
    words = sum(len(x["voice"].split()) for x in scenes)
    scenes.append(dict(END_SCENE))  # every Reel ends on the Byteside card
    return {"hook": clean(data.get("hook"), 160), "scenes": scenes, "cta": END_SCENE["voice"],
            "caption": (clean(data.get("caption"), 560).rstrip() + "\n\n" + CAPTION_LINE), "hashtags": tags,
            "seconds": round(words / 2.5), "model": model}


def main():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        print("GEMINI_API_KEY is not set: add it under Settings > Secrets and variables > Actions. Skipping.")
        return
    news = json.loads(NEWS.read_text(encoding="utf-8"))
    day = datetime.now(IST).strftime("%Y-%m-%d")
    old = {"items": []}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:
            pass
    done = {a["id"] for a in old.get("items", [])}
    force = "--force" in sys.argv
    today_ex = next((a for a in old.get("items", []) if a["id"] == f"{day}-explainer"), None)
    if not force and f"{day}-briefing" in done and today_ex and today_ex.get("reel"):
        print(f"Articles and Reel script for {day} already written.")
        return

    # freshest stories, Top first, with a cap per category so one topic doesn't dominate
    items = sorted(news["items"], key=lambda x: (x["cat"] != "Top", -x["ts"]))
    pool, per = [], {}
    for x in items:
        if per.get(x["cat"], 0) < (8 if x["cat"] == "Top" else 4):
            per[x["cat"]] = per.get(x["cat"], 0) + 1
            pool.append(x)
    pool = pool[:30]

    models = pick_models(key)
    log(f"models to try: {models[:4]}")
    new = []
    if force or f"{day}-briefing" not in done:
        try:
            new.append(briefing(key, models, pool, day))
        except Exception as e:
            log(f"warn: briefing failed: {e}")
        time.sleep(15)  # stay well under the free per-minute limit
    if force or f"{day}-explainer" not in done:
        recent = [a["title"] for a in old.get("items", []) if a.get("kind") == "explainer"]
        try:
            new.append(explainer(key, models, pool, day, recent))
        except Exception as e:
            log(f"warn: explainer failed: {e}")

    # Reel script from today's explainer (new or already written earlier today)
    ex = next((a for a in new if a["kind"] == "explainer"), None) or today_ex
    if ex and (force or not ex.get("reel")):
        time.sleep(15)
        try:
            ex["reel"] = reel(key, models, ex)
            if ex not in new:
                new.append(ex)
        except Exception as e:
            log(f"warn: reel script failed: {e}")

    if not new:
        print("error: no articles written today", file=sys.stderr)
        sys.exit(1)
    ids = {a["id"] for a in new}
    keep = new + [a for a in old.get("items", []) if a["id"] not in ids]
    keep.sort(key=lambda a: (a["date"], a["kind"] == "briefing"), reverse=True)
    OUT.write_text(json.dumps({
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "items": keep[:KEEP],
    }, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"wrote {[a['title'] for a in new]}")


if __name__ == "__main__":
    main()
