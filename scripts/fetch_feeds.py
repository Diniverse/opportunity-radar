"""Daily, Claude-free updater for Opportunity Radar.

Reads data/feeds.json (RSS/Atom feeds), keeps items that look like
opportunities in the Radar's fields, drops anything that mentions a fee or a
citizens/residents-only restriction, tries to read a deadline from the text,
and writes data/auto.json. The page shows these as "Auto-found" leads.
Uses only the Python standard library, so it runs free on GitHub Actions.

Feed kinds:
  "opps" - the feed only posts opportunities; an item just needs to be relevant.
  "news" - mixed news; an item must also look like an opportunity.
"""
import json, re, hashlib, datetime, urllib.request, xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
FEEDS = json.loads((DATA / "feeds.json").read_text())
OUT = DATA / "auto.json"
KEEP_DAYS = 45
MAX_PER_FEED = 25

WANT = re.compile(r"(open call|call for|call-out|callout|residenc|commission|grant|bursar|fellowship|prize|studentship|\bphd\b|doctoral|scholarship|funding|competition|applications? (are )?(now )?open|now accepting|submissions? (are )?open|vacanc|internship|trainee|hackathon|accelerator|incubator|deadline)", re.I)

# The Radar's fields: an item must touch at least one.
RELEVANT = re.compile(r"(\bart(s|ist|istic|ists)?\b|creative|\bcultur|photograph|\bfilm|video|moving image|cinema|documentar|media|digital|\bxr\b|\bvr\b|\bar\b|virtual reality|augmented|mixed reality|immersive|spatial|metaverse|3d|game|interactive|\bai\b|artificial intelligence|machine learning|creative tech|new media|coding|computer science|computing|\bhci\b|design|sound|music|audio|podcast|radio|perform|theatre|dance|writ(er|ers|ing)|poet|poetry|fiction|essay|literar|journalis|storytell|curat|museum|gallery|heritage|archive|ocean|coast|marine|climate|ecolog|environment|earth observation|remote sensing|afrofutur|african diaspora|black (artists?|creatives?|writers?)|humanities)", re.I)

FEE = re.compile(r"(entry fee|application fee|submission fee|reading fee|registration fee|fee to (enter|apply)|[£$€]\s?\d+ (to )?(enter|apply)|per entry|participation fee|programme fee|program fee|residency fee|pay to exhibit|hanging fee|self[- ]funded)", re.I)

# Calls limited to citizens or residents of places the Radar doesn't cover.
RESTRICTED = re.compile(r"((open|available) only to|must be|restricted to|limited to|exclusively for)\s+(a\s+)?(u\.?s\.?|united states|american|canadian|australian|new zealand|eu|european union|indian|kenyan|ghanaian|south african|irish|scottish|welsh)\s+(citizens?|nationals?|residents?)|\b(us|u\.s\.) citizens only|residents of (the )?(us|usa|canada|australia|eu|kenya|ghana|india|ireland|scotland|wales|london)\s+only", re.I)

NOISE = re.compile(r"\b(review|obituary|dies|died|interview|speech|statistic|minister|winners? (announced|revealed)|announces winners?|shortlist(ed)?|longlist(ed)?|in pictures|recap|highlights|wins|winners?|to close|rally|guidance:|prize draw)\b", re.I)

TYPES = [
    ("Funded PhD", r"\b(phd|doctoral|studentship)"),
    ("Internship", r"\binternship"),
    ("Graduate scheme", r"graduate (scheme|programme|program)"),
    ("Job", r"\b(job|vacanc|hiring|we are recruiting)"),
    ("Residency / open call", r"(residenc|open call|call for (artists|applications|submissions))"),
    ("Call for papers / festival", r"(call for papers|call for proposals|abstracts?|symposium|conference|festival|screening)"),
    ("Accelerator / support", r"(accelerator|incubator|start-?up)"),
    ("Commission / prize", r"(commission|prize|award|competition|contest)"),
    ("Grant / bursary", r"(grant|bursar|fund(ing)?|fellowship|scholarship)"),
]
LABELS = [
    ("PhDs & research", r"\b(phd|doctoral|studentship|research fellow|postdoc)"),
    ("Creative tech & XR", r"(\bxr\b|\bvr\b|virtual reality|augmented reality|mixed reality|immersive|creative technolog|new media|\bai\b|artificial intelligence|game|interactive|projection|spatial|hackathon)"),
    ("Graduate schemes & jobs", r"\b(job|vacanc|graduate scheme|internship|trainee|hiring)"),
    ("Calls for papers & festivals", r"(call for papers|call for proposals|abstracts?|symposium|conference|festival|screening)"),
    ("Studio & startup support", r"(accelerator|incubator|start-?up|entrepreneur)"),
    ("Funding & grants", r"(grant|bursar|fund(ing)?|fellowship|scholarship)"),
    ("Art & open calls", r"(open call|residenc|commission|prize|award|exhibition|artist|writ|poet|photograph)"),
]
FIELD_TAGS = [
    ("photography", r"photograph"), ("film", r"\bfilm|moving image|documentar"), ("writing", r"writ(er|ing)|poet|fiction|essay|literar"),
    ("XR", r"\bxr\b|\bvr\b|virtual reality|augmented|mixed reality|immersive"), ("AI", r"\bai\b|artificial intelligence|machine learning"),
    ("music", r"music|sound|audio"), ("research", r"\bphd\b|research|doctoral"), ("ocean", r"ocean|coast|marine"),
    ("climate", r"climate|ecolog|environment"), ("Africa", r"africa|nigeria"), ("residency", r"residenc"),
]
FOCUS = [("Photography & visual arts", r"photograph|visual art"), ("Black & Global Majority", r"\bblack\b|african|global majority|diaspora"), ("Mobility", r"travel grant|mobility|residenc")]

MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
DEADLINE = re.compile(
    r"(deadline|closing date|closes|close on|due date|apply by|submit by|apply before|until)\s*(is|:|-|–|on)?\s*"
    r"(?:\w+day,?\s+)?"
    r"(?:(?P<d1>\d{1,2})(?:st|nd|rd|th)?\s+(?P<m1>" + MONTHS + r")\.?,?\s+(?P<y1>\d{4})"
    r"|(?P<m2>" + MONTHS + r")\.?\s+(?P<d2>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y2>\d{4})"
    r"|(?P<y3>\d{4})-(?P<m3>\d{2})-(?P<d3>\d{2}))",
    re.I)


def month_num(m):
    m = m.lower()[:3]
    return ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].index(m) + 1


def find_deadline(blob):
    m = DEADLINE.search(blob)
    if not m:
        return ""
    g = m.groupdict()
    try:
        if g["d1"]:
            d = datetime.date(int(g["y1"]), month_num(g["m1"]), int(g["d1"]))
        elif g["d2"]:
            d = datetime.date(int(g["y2"]), month_num(g["m2"]), int(g["d2"]))
        else:
            d = datetime.date(int(g["y3"]), int(g["m3"]), int(g["d3"]))
        return d.isoformat()
    except Exception:
        return ""


def text(el, *names):
    for n in names:
        for child in el.iter():
            if child.tag.split('}')[-1] == n and (child.text or child.attrib.get("href")):
                return (child.text or child.attrib.get("href") or "").strip()
    return ""


def strip_html(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&#8217;", "'").replace("&#8211;", "–").replace("&#8220;", '"').replace("&#8221;", '"')
    return re.sub(r"\s+", " ", s).strip()


def parse_date(s):
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.datetime.strptime(s.strip(), fmt).date().isoformat()
        except Exception:
            pass
    m = re.search(r"\d{4}-\d{2}-\d{2}", s or "")
    return m.group(0) if m else datetime.date.today().isoformat()


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; OpportunityRadar/2.0; +https://diniverse.github.io/opportunity-radar/)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def items_from(feed):
    root = ET.fromstring(fetch(feed["url"]).lstrip())
    nodes = [e for e in root.iter() if e.tag.split('}')[-1] in ("item", "entry")]
    for n in nodes[:MAX_PER_FEED * 2]:
        title = strip_html(text(n, "title"))
        link = text(n, "link")
        if not link or not link.startswith("http"):
            for c in n:
                if c.tag.split('}')[-1] == "link" and c.attrib.get("href"):
                    link = c.attrib["href"]; break
        desc = strip_html(text(n, "encoded", "content", "description", "summary"))[:4000]
        date = parse_date(text(n, "pubDate", "published", "updated", "date"))
        yield title, link, desc, date


def first(rules, blob, default):
    for name, rx in rules:
        if re.search(rx, blob, re.I):
            return name
    return default


def main():
    old = {}
    if OUT.exists():
        for o in json.loads(OUT.read_text()):
            blob = f"{o.get('title', '')} {o.get('note', '')}"
            # re-check older leads against the current filters
            if NOISE.search(o.get("title", "")) or not RELEVANT.search(blob) or not WANT.search(o.get("title", "")) \
                    or FEE.search(blob) or RESTRICTED.search(blob):
                continue
            old[o["id"]] = o
    known_urls = {o.get("url") for o in old.values()}
    try:
        known_urls |= {o.get("url") for o in json.loads((DATA / "opps.json").read_text())}
    except Exception:
        pass
    today = datetime.date.today()
    found, report = 0, []
    for feed in FEEDS:
        added = 0
        try:
            for title, link, desc, date in items_from(feed):
                if added >= MAX_PER_FEED:
                    break
                blob = f"{title} {desc}"
                if not link or link in known_urls or NOISE.search(title):
                    continue
                if feed.get("kind") == "news" and not WANT.search(title):
                    continue
                if not RELEVANT.search(blob) or FEE.search(blob) or RESTRICTED.search(blob):
                    continue
                deadline = find_deadline(blob)
                if deadline and deadline < today.isoformat():
                    continue
                oid = "auto-" + hashlib.sha1(link.encode()).hexdigest()[:12]
                if oid in old:
                    continue
                short = desc[:320] + ("…" if len(desc) > 320 else "")
                tags = [t for t, rx in FIELD_TAGS if re.search(rx, blob, re.I)][:4] + ["auto-found"]
                old[oid] = {
                    "id": oid, "title": title, "org": feed["name"], "location": "See listing",
                    "region": feed.get("region", "International"),
                    "type": first(TYPES, blob, "Residency / open call"),
                    "label": first(LABELS, title, None) or first(LABELS, blob, feed.get("label", "Art & open calls")),
                    "focus": [f for f, rx in FOCUS if re.search(rx, blob, re.I)],
                    "url": link, "source": feed["name"] + " (auto)", "note": short,
                    "deadline": deadline,
                    "deadlineNote": ("Read from the listing text; double-check it. " if deadline else "") + "Auto-found: open the listing to confirm eligibility and that it's free",
                    "fields": tags, "found": date if date <= today.isoformat() else today.isoformat(),
                    "entryLevel": True, "auto": True,
                }
                known_urls.add(link)
                added += 1
            report.append(f"{feed['name']}: +{added}")
        except Exception as e:
            report.append(f"{feed['name']}: FAILED ({e})")
        found += added
    cutoff = (today - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    keep = [o for o in old.values()
            if o.get("found", "") >= cutoff and not (o.get("deadline") and o["deadline"] < today.isoformat())]
    keep.sort(key=lambda o: o["found"], reverse=True)
    OUT.write_text(json.dumps(keep, ensure_ascii=False, indent=1))
    meta_p = DATA / "meta.json"
    meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    meta["autoRun"] = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    meta["autoAdded"] = found
    meta_p.write_text(json.dumps(meta))
    print("\n".join(report))
    print(f"Added {found} auto-found leads; {len(keep)} kept.")


if __name__ == "__main__":
    main()
