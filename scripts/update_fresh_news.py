#!/usr/bin/env python3
"""Build a daily, no-API news edition from Google News RSS search feeds."""
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from concurrent.futures import ThreadPoolExecutor, as_completed

CATEGORIES = [
    ("business", "Business", "business India economy companies markets"),
    ("tech", "Technology", "technology AI startups gadgets India"),
    ("global", "Global", "world news geopolitics international"),
    ("sports", "Sports", "sports cricket football India"),
    ("entertainment", "Entertainment", "entertainment films streaming celebrities India"),
]
HEADERS = {"User-Agent": "THE5IVE-NewsBot/1.0 (RSS reader; public GitHub Actions)"}

def clean(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", unescape(value)).strip()

def safe_image_url(value):
    value = unescape((value or "").strip())
    if value.startswith("//"):
        value = "https:" + value
    if not value.startswith(("https://", "http://")):
        return ""
    if any(token in value.lower() for token in ("favicon", "sprite", "tracking", "pixel.gif")):
        return ""
    return value

def image_from_description(description):
    # Google News RSS descriptions sometimes include a publisher thumbnail.
    match = re.search(r"<img[^>]+src=[\"']([^\"']+)[\"']", description or "", re.I)
    return safe_image_url(match.group(1)) if match else ""

def fetch_feed(query):
    params = urllib.parse.urlencode({
        "q": query + " when:2d",
        "hl": "en-IN", "gl": "IN", "ceid": "IN:en"
    })
    url = "https://news.google.com/rss/search?" + params
    req = urllib.request.Request(url, headers=HEADERS)
    data = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=25) as response:
                data = response.read()
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))
    root = ET.fromstring(data)
    entries = []
    for item in root.findall("./channel/item"):
        title = clean(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        raw_desc = item.findtext("description") or ""
        desc = clean(raw_desc)
        image = image_from_description(raw_desc)
        for media_tag in ("{http://search.yahoo.com/mrss/}content", "{http://search.yahoo.com/mrss/}thumbnail"):
            media = item.find(media_tag)
            if not image and media is not None:
                image = safe_image_url(media.attrib.get("url", ""))
        source = clean(item.findtext("source")) or "Google News"
        pub = item.findtext("pubDate") or ""
        try:
            published = parsedate_to_datetime(pub).astimezone(timezone.utc)
        except Exception:
            published = datetime.now(timezone.utc)
        if not title or not link or not link.startswith("http"):
            continue
        # Strip source suffix Google News commonly appends to titles.
        entries.append({
            "title": title,
            "url": link,
            "summary": desc[:420] if desc else "Open the source for the full report.",
            "image": image,
            "source": source,
            "published": published.isoformat(),
            "_dt": published,
        })
    return entries


# ---------------------------------------------------------------------------
# Story images: (1) a relevant real photo from Wikimedia Commons when a clearly
# matching one exists, otherwise (2) a story-specific illustration drawn from the
# story's own topic. Every story gets its own file: news-images/<category>-<n>.<ext>
# ---------------------------------------------------------------------------
STOP = set("""a an the and or of in on at to for from with by as is are was were be been it its this that these those
after before over under into about amid says say said new news live today top latest first how why what who when will
could would may might not no yes more most less than up down out off per vs via also back one two three four five among
india indian's indias""".split())

# regex -> (icon, label, commons search hint). Checked in order; first match wins.
TOPICS = [  # first match wins; patterns are wrapped in \b...\b when matched
    (r"encrypt\w*|cyber\w*|hack\w*|security|breach|privacy|password", "lock", "SECURITY", "padlock cybersecurity"),
    (r"hiring|workforce|jobs?|layoffs?|employees?|talent|workplace", "people", "WORK & PEOPLE", "office workers"),
    (r"startups?|funding|round|raises|raised|venture|vcs?|series [a-d]|valuation|unicorn", "rocket", "STARTUPS", "startup office team"),
    (r"marine|naval|navy|war|missiles?|military|army|ceasefire|conflict|shipping|vessels?", "ship", "WAR & SECURITY", "naval ship sea"),
    (r"openai|anthropic|chatgpt|ai|artificial intelligence|llm|chips?|semiconductors?|nvidia", "chip", "AI & CHIPS", "computer chip circuit board"),
    (r"iphones?|android|smartphones?|samsung|apple|gadgets?|laptops?|app|software", "phone", "GADGETS", "smartphone"),
    (r"gold|silver|bullion", "gold", "GOLD", "gold bars bullion"),
    (r"sensex|nifty|stocks?|share price|shares|market|trading|ipo|closing bell|equity|equities", "stocks", "MARKETS", "stock exchange trading floor"),
    (r"rupee|forex|dollar|currency|usd", "coin", "CURRENCY", "Indian rupee banknotes"),
    (r"brent|crude|oil|opec|petrol|diesel|fuel", "oil", "OIL & ENERGY", "oil barrels refinery"),
    (r"rbi|banks?|gdp|inflation|interest rates?|repo|fii|capital|loans?|economy|fiscal|budget|taxes|tax", "bank", "ECONOMY", "Reserve Bank of India building"),
    (r"visits?|summit|talks|treaty|ties|bilateral|diplomat\w*|rapprochement|trade deal", "handshake", "DIPLOMACY", "diplomatic meeting handshake"),
    (r"coalition|elections?|senate|parliament|votes?|polls?|democrats?|republicans?|party|minister|congress|knesset", "dome", "POLITICS", "parliament building"),
    (r"teaching|schools?|universit\w+|education|language|students?|exams?", "book", "EDUCATION", "open book classroom"),
    (r"climate|floods?|storms?|earthquakes?|weather|cyclones?|heatwave", "cloud", "CLIMATE", "storm clouds weather"),
    (r"space|isro|nasa|satellites?|moon|mars", "satellite", "SPACE", "satellite space"),
    (r"cricket|wickets?|bcci|ipl|batting|bowler|t20|test|odi|kohli|gill|gambhir|umpires?|pbks|ashwin|bumrah|rohit", "cricket", "CRICKET", "cricket match stadium"),
    (r"football|soccer|fifa|isl|ifl|i-league|premier league|clubs?|sc|fc|goals?|striker", "football", "FOOTBALL", "football match stadium"),
    (r"tennis|wimbledon|atp|wta|grand slam", "tennis", "TENNIS", "tennis court"),
    (r"formula 1|formula one|f1|grand prix|racing|motogp", "race", "MOTORSPORT", "racing car circuit"),
    (r"basketball|nba|wnba", "basket", "BASKETBALL", "basketball court"),
    (r"olympics?|medals?|trophy|cup|final|champions?|tournament|league", "trophy", "SPORT", "trophy cup"),
    (r"breakup|break-up|dating|romance|relationship|girlfriend|boyfriend|married|marry|divorce|love|koffee with karan", "heart", "RELATIONSHIPS", "red heart"),
    (r"box office|collection|clash|opening day|ticket\w*", "ticket", "BOX OFFICE", "cinema tickets"),
    (r"filmmaker|director|retrospective|restorations?|festival|cannes|iffi|cinematograph\w*", "camera", "CINEMA", "film camera cinema"),
    (r"ott|streaming|web series|web show|series|netflix|prime video|hotstar|jiocinema|zee5|sonyliv", "tv", "STREAMING", "television streaming"),
    (r"interview|podcast|talk show|chat show|press meet", "mic", "INTERVIEW", "microphone studio"),
    (r"films?|movies?|trailer|bollywood|cinema|release", "clap", "FILM & TV", "cinema film projector"),
    (r"songs?|albums?|music|concerts?|singer|band|tour", "music", "MUSIC", "concert stage lights"),
    (r"actor|actress|star|celebrity|wedding|awards?", "star", "CELEBRITY", "red carpet film premiere"),
]
FALLBACK_ICON = {"business": "stocks", "tech": "chip", "global": "globe", "sports": "trophy", "entertainment": "clap"}
FALLBACK_LABEL = {"business": "BUSINESS", "tech": "TECHNOLOGY", "global": "WORLD", "sports": "SPORTS", "entertainment": "ENTERTAINMENT"}


def classify(title, category):
    low = " " + (title or "").lower() + " "
    for pattern, icon, label, hint in TOPICS:
        if re.search(r"(?<![a-z0-9])(?:" + pattern + r")(?![a-z0-9])", low):
            return icon, label, hint
    return FALLBACK_ICON.get(category, "globe"), FALLBACK_LABEL.get(category, "NEWS"), ""


def keywords(title):
    """Proper nouns and distinctive words from a headline (source suffix removed)."""
    title = re.sub(r"\s[-|–—]\s[^-|–—]+$", "", title or "")
    words = re.findall(r"[A-Za-z][A-Za-z'’]+", title)
    names = []
    for i, w in enumerate(words):
        w = re.sub(r"['’]s?$", "", w)
        if i == 0 or not w[0].isupper() or w.lower() in STOP or len(w) < 3:
            continue  # first word is capitalised only because it starts the headline
        names.append(w)
    return names


def commons_queries(title, hint):
    names = keywords(title)
    queries = []
    if len(names) >= 2:
        queries.append(" ".join(names[:3]))
    if names and hint:
        queries.append(names[0] + " " + hint.split()[0])
    if hint:
        queries.append(hint)
    return [q for q in dict.fromkeys(queries) if q]


def commons_images(search_term, limit=8):
    """Reusable photo candidates from Wikimedia Commons for one search."""
    params = urllib.parse.urlencode({
        "action": "query", "generator": "search", "gsrsearch": search_term + " filetype:bitmap",
        "gsrnamespace": 6, "gsrlimit": limit, "prop": "imageinfo",
        "iiprop": "url|size|extmetadata", "iiurlwidth": 900, "format": "json"
    })
    req = urllib.request.Request("https://commons.wikimedia.org/w/api.php?" + params,
        headers={"User-Agent": "THE5IVE-NewsBot/1.0 (daily news site; image attribution included)"})
    with urllib.request.urlopen(req, timeout=15) as response:
        payload = json.loads(response.read().decode("utf-8"))
    pages = (payload.get("query") or {}).get("pages") or {}
    results = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
        info_list = page.get("imageinfo") or []
        if not info_list:
            continue
        info = info_list[0]
        meta = info.get("extmetadata") or {}
        def mv(key):
            return clean((meta.get(key) or {}).get("value", ""))
        licence = mv("LicenseShortName")
        # Only freely reusable licences; skip logos, maps, diagrams and tiny images.
        if not re.match(r"(CC|Public domain|PD)", licence, re.I):
            continue
        url = info.get("thumburl") or info.get("url") or ""
        title = clean(page.get("title", "").replace("File:", ""))
        if not url or re.search(r"logo|map|flag|diagram|icon|screenshot|\.svg|\.pdf|\.tif", (title + url).lower()):
            continue
        w, h = info.get("width") or 0, info.get("height") or 0
        if w < 500 or h < 350 or h > w * 1.8 or w > h * 3:
            continue  # too small or too extreme in shape to crop well
        results.append({"url": url, "page": info.get("descriptionurl") or "", "title": title,
                        "credit": mv("Artist") or mv("Credit") or "Wikimedia Commons contributor",
                        "license": licence})
    return results


def relevant(candidate_title, query):
    """The photo's own title must share a distinctive word with what we searched."""
    words = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", query) if w.lower() not in STOP}
    return any(w in candidate_title.lower() for w in words)


def download_commons_image(story, category, index, used_urls, hint):
    for query in commons_queries(story.get("title", ""), hint):
        try:
            results = commons_images(query)
            print(f"[photo] {category}-{index + 1} query={query!r}: {len(results)} candidates")
        except Exception as exc:
            print("Photo lookup skipped for", category, index + 1, ":", str(exc)[:120])
            continue
        for result in results:
            if result["url"] in used_urls or not relevant(result["title"], query):
                continue
            try:
                req = urllib.request.Request(result["url"], headers={"User-Agent": HEADERS["User-Agent"]})
                with urllib.request.urlopen(req, timeout=20) as response:
                    data = response.read(2_500_000)
                    ctype = response.headers.get("Content-Type", "")
                if not ctype.startswith("image/") or len(data) < 5000:
                    continue
                os.makedirs("news-images", exist_ok=True)
                path = f"news-images/{category}-{index + 1}.jpg"
                with open(path, "wb") as out:
                    out.write(data)
                story.update({"image": path, "image_credit": result["credit"] + " / Wikimedia Commons",
                              "image_license": result["license"], "image_source": result["page"],
                              "image_alt": result["title"] or story.get("title", "News image")})
                used_urls.add(result["url"])
                print(f"[photo] {category}-{index + 1} USING {result['title']!r}")
                time.sleep(0.5)  # be polite to Commons
                return True
            except Exception as exc:
                print("Candidate skipped for", category, index + 1, ":", str(exc)[:120])
    return False


def _icon(name, a, g, bg, s):
    """Draw one topic icon on a 360x202 canvas. a=accent, g=glow, bg=dark, s=story seed."""
    j = s % 40  # small per-story variation
    P = {
    "stocks": f'<path d="M40 150 L95 112 L140 128 L200 70 L250 88 L318 38" fill="none" stroke="{g}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>'
              + "".join(f'<rect x="{60+i*42}" y="{150-(24+(s*(i+3))%60)}" width="20" height="{24+(s*(i+3))%60}" rx="3" fill="{a}" opacity=".85"/>' for i in range(6)),
    "coin": f'<circle cx="150" cy="96" r="58" fill="{g}"/><circle cx="150" cy="96" r="47" fill="none" stroke="{bg}" stroke-width="4"/><text x="150" y="119" text-anchor="middle" font-family="Georgia,serif" font-size="66" font-weight="700" fill="{bg}">&#8377;</text><circle cx="238" cy="118" r="34" fill="{a}" opacity=".9"/><text x="238" y="130" text-anchor="middle" font-family="Georgia,serif" font-size="36" font-weight="700" fill="{bg}">$</text>',
    "oil": f'<rect x="100" y="48" width="80" height="102" rx="12" fill="{a}"/><path d="M100 76 H180 M100 122 H180" stroke="{bg}" stroke-width="5"/><path d="M215 150 Q215 108 240 96 Q265 108 265 150 Z" fill="{g}"/><path d="M240 96 Q252 78 240 60 Q228 78 240 96Z" fill="{g}" opacity=".7"/>',
    "gold": f'<path d="M78 152 L100 110 H196 L218 152Z" fill="#f0b429"/><path d="M78 152 L218 152 L214 160 H82Z" fill="#b8860b"/><path d="M148 110 L168 72 H246 L266 110Z" fill="#ffd45e"/><path d="M148 110 H266 L262 118 H152Z" fill="#c9971c"/><path d="M112 126 H176" stroke="#fff3c4" stroke-width="4" stroke-linecap="round" opacity=".7"/><circle cx="276" cy="52" r="9" fill="#ffd45e" opacity=".7"/>',
    "bank": f'<path d="M80 74 L180 36 L280 74Z" fill="{g}"/>' + "".join(f'<rect x="{98+i*44}" y="82" width="22" height="58" fill="{a}"/>' for i in range(4)) + f'<rect x="76" y="144" width="208" height="12" rx="3" fill="{g}"/>',
    "rocket": f'<path d="M180 30 Q214 66 206 118 H154 Q146 66 180 30Z" fill="{g}"/><circle cx="180" cy="76" r="14" fill="{bg}" stroke="{a}" stroke-width="4"/><path d="M154 100 L128 134 L156 124Z M206 100 L232 134 L204 124Z" fill="{a}"/><path d="M168 122 Q180 160 192 122Z" fill="#ff9d3d"/>',
    "lock": f'<path d="M142 84 V68 a38 38 0 0 1 76 0 V84" fill="none" stroke="{g}" stroke-width="12"/><rect x="118" y="82" width="124" height="82" rx="14" fill="{a}"/><circle cx="180" cy="116" r="11" fill="{bg}"/><rect x="175" y="120" width="10" height="26" rx="4" fill="{bg}"/>',
    "chip": f'<rect x="120" y="50" width="120" height="100" rx="12" fill="{a}" opacity=".95"/><rect x="142" y="70" width="76" height="60" rx="6" fill="{bg}"/>' + "".join(f'<path d="M{132+i*24} 50 v-16 M{132+i*24} 150 v16" stroke="{g}" stroke-width="5" stroke-linecap="round"/>' for i in range(4)) + f'<path d="M180 80 l6 14 14 6 -14 6 -6 14 -6 -14 -14 -6 14 -6z" fill="{g}"/>',
    "phone": f'<rect x="128" y="30" width="86" height="148" rx="16" fill="{a}"/><rect x="136" y="44" width="70" height="116" rx="6" fill="{bg}"/><circle cx="171" cy="170" r="4" fill="{g}"/><path d="M148 80 h46 M148 100 h30 M148 120 h40" stroke="{g}" stroke-width="5" stroke-linecap="round"/>',
    "people": "".join(f'<circle cx="{x}" cy="{y-30}" r="{r}" fill="{c}"/><path d="M{x-r-10} {y+34} Q{x} {y-10} {x+r+10} {y+34}Z" fill="{c}"/>' for x, y, r, c in [(110, 112, 20, a), (180, 100, 26, g), (250, 112, 20, a)]),
    "dome": f'<path d="M100 104 a80 62 0 0 1 160 0Z" fill="{g}"/><rect x="176" y="26" width="8" height="18" fill="{g}"/><rect x="86" y="104" width="188" height="10" fill="{a}"/>' + "".join(f'<rect x="{102+i*34}" y="116" width="16" height="40" fill="{a}"/>' for i in range(5)) + f'<rect x="76" y="156" width="208" height="10" rx="3" fill="{g}"/>',
    "handshake": f'<path d="M110 160 V40" stroke="{g}" stroke-width="6" stroke-linecap="round"/><path d="M110 44 H190 L176 66 L190 88 H110Z" fill="{a}"/><path d="M250 160 V40" stroke="{g}" stroke-width="6" stroke-linecap="round"/><path d="M250 44 H170 L184 66 L170 88 H250Z" fill="{g}" opacity=".9"/><path d="M130 130 H230 M214 118 L230 130 L214 142 M146 118 L130 130 L146 142" stroke="{g}" stroke-width="6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
    "ship": f'<path d="M60 112 H300 L268 156 H92Z" fill="{a}"/><rect x="130" y="76" width="100" height="36" fill="{g}"/><rect x="164" y="48" width="32" height="28" fill="{g}" opacity=".85"/><path d="M0 168 q30 -14 60 0 t60 0 t60 0 t60 0 t60 0 t60 0" stroke="{g}" stroke-width="5" fill="none" opacity=".6"/>',
    "book": f'<path d="M180 54 Q130 36 76 50 V150 Q130 138 180 156Z" fill="{a}"/><path d="M180 54 Q230 36 284 50 V150 Q230 138 180 156Z" fill="{g}"/><path d="M96 78 Q130 70 164 80 M96 100 Q130 92 164 102 M196 80 Q230 70 264 78" stroke="{bg}" stroke-width="4" fill="none" opacity=".6"/>',
    "cloud": f'<path d="M98 112 a34 34 0 0 1 14 -62 a46 46 0 0 1 88 -6 a36 36 0 0 1 28 68Z" fill="{a}"/><path d="M130 124 l-14 30 M170 124 l-14 30 M210 124 l-14 30" stroke="{g}" stroke-width="6" stroke-linecap="round"/><path d="M236 40 l-18 36 h16 l-12 34 32 -44 h-18z" fill="{g}"/>',
    "satellite": f'<rect x="146" y="76" width="68" height="50" rx="8" fill="{a}" transform="rotate(-28 180 101)"/><rect x="62" y="70" width="64" height="28" fill="{g}" transform="rotate(-28 94 84)"/><rect x="236" y="106" width="64" height="28" fill="{g}" transform="rotate(-28 268 120)"/><circle cx="300" cy="40" r="22" fill="{g}" opacity=".7"/><circle cx="60" cy="150" r="3" fill="#fff"/><circle cx="110" cy="36" r="2" fill="#fff"/>',
    "cricket": f'<path d="M{70+j} 160 L{150+j} 44" stroke="{g}" stroke-width="24" stroke-linecap="round"/><path d="M{70+j} 160 L{150+j} 44" stroke="{bg}" stroke-width="4" opacity=".35"/><circle cx="238" cy="86" r="24" fill="#d63a3a"/><path d="M222 70 Q236 86 222 102 M254 70 Q240 86 254 102" stroke="#fff" stroke-width="3" fill="none"/><path d="M284 160 v-52 m14 52 v-52 m14 52 v-52" stroke="{g}" stroke-width="7" stroke-linecap="round"/>',
    "football": f'<circle cx="180" cy="98" r="62" fill="#f7f4ed"/><path d="M180 66 l26 19 -10 31 h-32 l-10 -31z" fill="{bg}"/><path d="M180 36 v30 M206 85 l32 -10 M196 116 l20 28 M164 116 l-20 28 M154 85 l-32 -10" stroke="{bg}" stroke-width="4" fill="none"/>',
    "tennis": f'<ellipse cx="148" cy="84" rx="38" ry="52" transform="rotate(-28 148 84)" fill="none" stroke="{g}" stroke-width="9"/><path d="M126 60 l44 48 M146 44 l30 40 M118 80 l30 38" stroke="{g}" stroke-width="2" opacity=".7"/><path d="M174 134 L214 176" stroke="{g}" stroke-width="12" stroke-linecap="round"/><circle cx="256" cy="66" r="20" fill="#d9ef63"/>',
    "race": f'<path d="M30 160 Q110 100 190 140 T340 70" fill="none" stroke="{g}" stroke-width="10" opacity=".35"/><path d="M74 128 L112 90 H214 L258 126 L292 134 V152 H66Z" fill="{a}"/><circle cx="116" cy="152" r="19" fill="#12161c" stroke="{g}" stroke-width="5"/><circle cx="246" cy="152" r="19" fill="#12161c" stroke="{g}" stroke-width="5"/><path d="M132 100 h50 v22 h-62z" fill="{bg}" opacity=".7"/>',
    "basket": f'<circle cx="180" cy="102" r="52" fill="#e98538"/><path d="M128 102 H232 M180 50 Q148 102 180 154 M180 50 Q212 102 180 154" stroke="#5e3319" stroke-width="4" fill="none"/><path d="M258 40 h50 v8 h-50z" fill="{g}"/><path d="M262 48 l8 28 h30 l8 -28" fill="none" stroke="{g}" stroke-width="3"/>',
    "trophy": f'<path d="M132 44 H228 V92 a48 48 0 0 1 -96 0Z" fill="{g}"/><path d="M132 56 H104 q0 44 34 50 M228 56 H256 q0 44 -34 50" fill="none" stroke="{g}" stroke-width="8"/><rect x="170" y="130" width="20" height="24" fill="{g}"/><rect x="140" y="154" width="80" height="14" rx="4" fill="{a}"/><path d="M180 62 l6 14 15 2 -11 10 3 15 -13 -8 -13 8 3 -15 -11 -10 15 -2z" fill="{bg}" opacity=".5"/>',
    "clap": f'<rect x="96" y="82" width="168" height="84" rx="8" fill="{a}"/><path d="M96 82 L116 40 L274 62 L264 82Z" fill="{g}"/>' + "".join(f'<path d="M{118+i*40} 44 l-14 36" stroke="{bg}" stroke-width="9"/>' for i in range(4)) + f'<path d="M156 104 L156 148 L196 126Z" fill="{g}"/>',
    "music": f'<path d="M150 150 V56 L238 36 V130" fill="none" stroke="{g}" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/><ellipse cx="132" cy="152" rx="24" ry="18" fill="{a}"/><ellipse cx="220" cy="132" rx="24" ry="18" fill="{a}"/>',
    "star": f'<path d="M180 28 l20 46 50 5 -38 33 12 49 -44 -26 -44 26 12 -49 -38 -33 50 -5z" fill="{g}"/><path d="M92 40 l5 11 12 2 -9 8 3 12 -11 -6 -11 6 3 -12 -9 -8 12 -2z" fill="{a}"/><path d="M276 120 l5 11 12 2 -9 8 3 12 -11 -6 -11 6 3 -12 -9 -8 12 -2z" fill="{a}"/>',
    "heart": f'<path d="M180 150 C90 92 112 40 150 50 C166 54 176 66 180 76 C184 66 194 54 210 50 C248 40 270 92 180 150Z" fill="{g}"/><path d="M176 62 L186 96 L170 110 L184 136" stroke="{bg}" stroke-width="5" fill="none" stroke-linecap="round" stroke-linejoin="round"/>',
    "ticket": f'<path d="M80 62 H280 V86 a14 14 0 0 0 0 28 V138 H80 V114 a14 14 0 0 0 0 -28Z" fill="{a}"/><path d="M226 62 V138" stroke="{bg}" stroke-width="4" stroke-dasharray="7 6"/><path d="M130 100 l8 -16 8 16 -17 -10 18 0z" fill="{g}"/><path d="M110 118 h90 M110 100 h50" stroke="{g}" stroke-width="5" stroke-linecap="round" opacity=".8"/>',
    "camera": f'<rect x="92" y="70" width="136" height="80" rx="12" fill="{a}"/><circle cx="130" cy="52" r="24" fill="{g}"/><circle cx="196" cy="52" r="24" fill="{g}" opacity=".85"/><path d="M228 98 L282 72 V148 L228 122Z" fill="{g}"/><circle cx="160" cy="110" r="22" fill="{bg}" stroke="{g}" stroke-width="5"/>',
    "tv": f'<rect x="80" y="44" width="200" height="124" rx="14" fill="{a}"/><rect x="92" y="56" width="176" height="94" rx="6" fill="{bg}"/><path d="M162 80 V128 L206 104Z" fill="{g}"/><path d="M140 168 L128 182 M220 168 L232 182" stroke="{g}" stroke-width="6" stroke-linecap="round"/>',
    "mic": f'<rect x="156" y="30" width="48" height="84" rx="24" fill="{g}"/><path d="M130 100 a50 50 0 0 0 100 0 M180 150 V176 M150 176 H210" stroke="{a}" stroke-width="9" fill="none" stroke-linecap="round"/><path d="M164 52 h32 M164 68 h32 M164 84 h32" stroke="{bg}" stroke-width="4" opacity=".5"/>',
    "globe": f'<circle cx="180" cy="98" r="66" fill="{a}" opacity=".3" stroke="{g}" stroke-width="5"/><ellipse cx="180" cy="98" rx="30" ry="66" fill="none" stroke="{g}" stroke-width="4"/><path d="M114 98 H246 M126 66 Q180 86 234 66 M126 130 Q180 110 234 130" fill="none" stroke="{g}" stroke-width="4"/>',
    }
    return P.get(name, P["globe"])


def illustration_svg(story, category, index):
    """A story-specific illustration: icon chosen from the headline's topic, recoloured per story."""
    title = story.get("title", "Latest news")
    icon, label, _ = classify(title, category)
    base = {
        "business": (210, 70), "tech": (225, 65), "global": (255, 60), "sports": (22, 75), "entertainment": (320, 65),
    }
    hue, sat = base.get(category, (200, 60))
    seed = sum(ord(c) for c in title) + index * 37
    hue = (hue + (seed % 5) * 9 - 18) % 360
    bg, a, g = f"hsl({hue} {sat}% 14%)", f"hsl({hue} {sat}% 48%)", f"hsl({(hue + 40) % 360} 85% 72%)"
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    short = re.sub(r"\s[-|–—]\s[^-|–—]+$", "", title).strip()
    words, lines, cur = short.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > 52 and cur:
            lines.append(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
    lines.append(cur)
    if len(lines) > 2:
        lines = [lines[0], lines[1].rstrip(" ,.;:") + "…"]
    line1, line2 = lines[0], (lines[1] if len(lines) > 1 else "")
    dots = "".join(f'<circle cx="{(seed*(k+3)*7)%340+10}" cy="{(seed*(k+5)*11)%130+8}" r="{1+(k%3)}" fill="#fff" opacity=".35"/>' for k in range(9))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="506" viewBox="0 0 360 202" role="img" aria-label="{esc(label)}: {esc(line1)}">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop stop-color="{bg}"/><stop offset="1" stop-color="hsl({hue} {sat}% 26%)"/></linearGradient><radialGradient id="r"><stop stop-color="{g}" stop-opacity=".4"/><stop offset="1" stop-color="{bg}" stop-opacity="0"/></radialGradient></defs>
<rect width="360" height="202" fill="url(#g)"/><circle cx="{150 + seed % 60}" cy="92" r="110" fill="url(#r)"/>{dots}
<g transform="translate(36 10) scale(.8)">{_icon(icon, a, g, bg, seed)}</g>
</svg>'''


def add_story_illustrations(categories):
    """Every story gets a topic-specific illustration; it is used when no relevant photo was found."""
    os.makedirs("news-images", exist_ok=True)
    for category in categories:
        key = category.get("id", "global")
        for index, story in enumerate(category.get("stories") or []):
            filename = f"news-images/{key}-{index+1}.svg"
            with open(filename, "w", encoding="utf-8") as image_file:
                image_file.write(illustration_svg(story, key, index))
            story["fallback_image"] = filename
            if not story.get("image"):
                story["image"] = filename
                story["image_alt"] = "Illustration for: " + story.get("title", "news story")
                story["image_credit"] = "THE 5IVE original illustration"
            else:
                story["image_alt"] = story.get("image_alt") or story.get("title", "News image")


def main():
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=48)
    edition = {
        "generated_at": now.isoformat(),
        "generated_label": now.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%d %b %Y, %I:%M %p IST"),
        "mode": "RSS headlines — no AI-generated summaries",
        "categories": []
    }
    seen = set()
    for key, label, query in CATEGORIES:
        try:
            items = fetch_feed(query)
            items = [x for x in items if x["_dt"] >= cutoff]
            items.sort(key=lambda x: x["_dt"], reverse=True)
            selected = []
            for item in items:
                norm = re.sub(r"[^a-z0-9]", "", item["title"].lower())
                if norm in seen:
                    continue
                seen.add(norm)
                item.pop("_dt", None)
                selected.append(item)
                if len(selected) >= 5:
                    break
            edition["categories"].append({"id": key, "label": label, "stories": selected})
        except Exception as exc:
            print(f"Feed failed for {label}: {exc}")
            edition["categories"].append({"id": key, "label": label, "stories": [], "error": "Feed temporarily unavailable"})
    # One image per story: a relevant free-licence photo if Commons has a clear match,
    # otherwise a story-specific illustration. Never one image shared across stories.
    for old in os.listdir("news-images") if os.path.isdir("news-images") else []:
        if re.match(r"(business|tech|global|sports|entertainment)-(\d+|editorial)\.(jpg|svg)$", old):
            os.remove(os.path.join("news-images", old))
    used_images = set()
    for category in edition["categories"]:
        key = category.get("id", "global")
        for index, story in enumerate(category.get("stories") or []):
            story["image"] = ""
            _, _, hint = classify(story.get("title", ""), key)
            download_commons_image(story, key, index, used_images, hint)

    add_story_illustrations(edition["categories"])

    with open("fresh-news.json", "w", encoding="utf-8") as f:
        json.dump(edition, f, ensure_ascii=False, indent=2)
        f.write("\n")
    total = sum(len(c["stories"]) for c in edition["categories"])
    print(f"Wrote fresh-news.json with {total} RSS stories across {len(CATEGORIES)} categories.")
    if total == 0:
        raise SystemExit("No fresh stories retrieved; refusing to publish an empty edition.")

if __name__ == "__main__":
    main()
