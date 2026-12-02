#!/usr/bin/env python3
"""Pick today's hot topic from approved outlets' RSS feeds and keep the last 3 days in hot-topics.json.

A topic is 'hot' when the same distinctive keyword appears in headlines from several different
outlets. No AI writing: the card lists the real headlines with links. Days marked "pinned": true
(hand-checked entries) are never overwritten.
"""
import json, re, urllib.request, xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timezone, timedelta

APPROVED = [  # (outlet, rss url) - failures are skipped
    ("The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss"),
    ("The Indian Express", "https://indianexpress.com/section/india/feed/"),
    ("NDTV", "https://feeds.feedburner.com/ndtvnews-top-stories"),
    ("Hindustan Times", "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml"),
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeeds/-2128936835.cms"),
    ("ThePrint", "https://theprint.in/feed/"),
    ("BBC News", "http://feeds.bbci.co.uk/news/world/rss.xml"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
]
STOP = set("""this that with from after before over under into about amid says said will would could have has had been were was
are for and the not but more most than also what when where which while their there these those they them your you our
india indian news live today latest update updates video photos watch report reports reported new big top first one two
three four five minister government state states year years day days week time people man woman says""".split())
IST = timezone(timedelta(hours=5, minutes=30))
OUT = "hot-topics.json"

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 THE5IVE-hot-topic/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return ET.fromstring(r.read())

def words(title):
    return {w for w in re.findall(r"[a-z]{4,}", title.lower()) if w not in STOP}

def main():
    now = datetime.now(IST)
    today = now.strftime("%Y-%m-%d")
    try:
        data = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        data = {"days": []}
    days = {d["date"]: d for d in data.get("days", [])}
    if days.get(today, {}).get("pinned"):
        print("Today's entry is pinned; leaving it as is.")
    else:
        items = []
        for outlet, url in APPROVED:
            try:
                for it in fetch(url).findall("./channel/item")[:25]:
                    t = re.sub(r"\s+", " ", (it.findtext("title") or "")).strip()
                    link = (it.findtext("link") or "").strip()
                    if t and link.startswith("http"):
                        items.append((outlet, t, link))
            except Exception as exc:
                print("Feed skipped:", outlet, str(exc)[:80])
        by_word = defaultdict(set)
        for outlet, t, _ in items:
            for w in words(t):
                by_word[w].add(outlet)
        ranked = sorted(by_word.items(), key=lambda kv: (-len(kv[1]), -len(kv[0])))
        if ranked and len(ranked[0][1]) >= 3:
            key = ranked[0][0]
            cluster, seen = [], set()
            for outlet, t, link in items:
                if key in words(t) and outlet not in seen:
                    seen.add(outlet); cluster.append((outlet, t, link))
            main_title = max(cluster, key=lambda c: len(c[1]))[1]
            days[today] = {
                "date": today, "pinned": False, "auto": True, "tag": key.upper(), "status": "TOP STORY",
                "headline": main_title,
                "summary": f"The most widely covered story today, reported by {len(cluster)} of our approved outlets. Headlines below link to each report.",
                "points": [f"{o}: {t}" for o, t, _ in cluster[:6]],
                "sources": [{"n": o, "u": u} for o, _, u in cluster[:6]],
            }
            print("Hot topic:", key, "-", len(cluster), "outlets")
        else:
            print("No clear shared topic found; keeping earlier entries.")
    keep = sorted(days.values(), key=lambda d: d["date"], reverse=True)[:3]
    data.update({"updated": now.strftime("%d %b %Y, %I:%M %p IST"), "days": keep})
    json.dump(data, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    open(OUT, "a").write("\n")

if __name__ == "__main__":
    main()
