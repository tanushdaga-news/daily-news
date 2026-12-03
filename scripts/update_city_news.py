#!/usr/bin/env python3
"""Daily local news for each supported city -> city-news.json (5 stories per city).

The site can't run a server, so this workflow pre-fetches local headlines (Google News RSS, same free
source as the other categories) for every city in cities.json. The app shows the reader's own city.
No AI writing: titles/summaries are the publishers' own RSS text, with links back to the originals.
"""
import json, os, re, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import update_fresh_news as u   # reuse the RSS fetcher + illustration generator (same folder)

def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")

def one_city(city):
    name, state = city["n"], city["s"]
    names = [name.lower()] + [a.lower() for a in city.get("a", [])]
    cutoff = datetime.now(timezone.utc) - timedelta(hours=72)
    items = []
    for q in (f'"{name}" local news', f'"{name}" {state}'):
        try:
            items += [x for x in u.fetch_feed(q) if x["_dt"] >= cutoff]
        except Exception as exc:
            print("City feed failed:", name, str(exc)[:80])
        time.sleep(0.4)
    items.sort(key=lambda x: x["_dt"], reverse=True)
    seen, local, other = set(), [], []
    for it in items:
        norm = re.sub(r"[^a-z0-9]", "", it["title"].lower())
        if norm in seen:
            continue
        seen.add(norm)
        (local if any(n in it["title"].lower() for n in names) else other).append(it)
    picked = (local + other)[:5]          # stories that name the city come first
    for it in picked:
        it.pop("_dt", None)
        it["image"] = ""
    return slug(name), {"name": name, "state": state, "stories": picked}

def main():
    cities = json.load(open("cities.json", encoding="utf-8"))
    now = datetime.now(timezone.utc)
    out = {"generated_at": now.isoformat(),
           "generated_label": now.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%d %b %Y, %I:%M %p IST"),
           "cities": {}}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for key, entry in pool.map(one_city, cities):
            out["cities"][key] = entry
    os.makedirs("news-images", exist_ok=True)
    for old in os.listdir("news-images"):
        if old.startswith("city-") and old != "city-local.svg":
            os.remove(os.path.join("news-images", old))
    for key, entry in out["cities"].items():       # one illustration per story: city-<slug>-<n>.svg
        u.add_story_illustrations([{"id": "city-" + key, "stories": entry["stories"]}])
    total = sum(len(e["stories"]) for e in out["cities"].values())
    if total == 0:
        raise SystemExit("No city stories retrieved; keeping the previous city-news.json.")
    json.dump(out, open("city-news.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"Wrote city-news.json: {total} stories across {len(out['cities'])} cities.")

if __name__ == "__main__":
    main()
