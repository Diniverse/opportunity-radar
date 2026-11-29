"""Daily, Claude-free updater for Opportunity Radar.

Reads data/feeds.json (RSS/Atom feeds), keeps items that look like
opportunities, drops anything that mentions a fee, and writes
data/auto.json. The page shows these as "Auto-found" leads to check.
Uses only the Python standard library, so it runs free on GitHub Actions.
"""
import json, re, hashlib, datetime, urllib.request, xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
FEEDS = json.loads((DATA / "feeds.json").read_text())
OUT = DATA / "auto.json"
KEEP_DAYS = 45

WANT = re.compile(r"\b(open call|call for|call-out|callout|residenc|commission|grant|bursar|fellowship|award|prize|studentship|phd|doctoral|scholarship|funding|competition|opportunit|apply|applications? (are )?open|submissions?|vacanc|graduate|internship|trainee|festival|hackathon|challenge|accelerator|sponsor)", re.I)
FEE = re.compile(r"(entry fee|application fee|submission fee|fee to (enter|apply)|£\s?\d+ (to )?enter|\$\s?\d+ (to )?enter|€\s?\d+ (to )?enter|per entry|participation fee|residency fee|pay to exhibit|hanging fee)", re.I)
NOISE = re.compile(r"\b(review|obituary|dies|died|interview|speech|statistic|minister|announces winners?|shortlist(ed)? for|in pictures)\b", re.I)
TOPIC = [
    ("Creative tech & XR", r"\b(xr|vr|virtual reality|immersive|creative technolog|digital art|new media|unity|ai\b|artificial intelligence|game|interactive|projection|spatial)"),
    ("PhDs & research", r"\b(phd|doctoral|studentship|research|fellowship|scholarship)"),
    ("Graduate schemes & jobs", r"\b(job|vacanc|graduate scheme|internship|trainee|hiring|recruit)"),
    ("Calls for papers & festivals", r"\b(call for papers|abstracts?|symposium|conference|festival|screening)"),
    ("Studio & startup support", r"\b(accelerator|incubator|start-?up|sme|business|innovation funding|r&d)"),
    ("Funding & grants", r"\b(grant|bursar|fund(ing)?|award)"),
]

def text(el, *names):
    for n in names:
        for child in el.iter():
            if child.tag.split('}')[-1] == n and (child.text or child.attrib.get("href")):
                return (child.text or child.attrib.get("href") or "").strip()
    return ""

def strip_html(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()

def parse_date(s):
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.datetime.strptime(s.strip(), fmt).date().isoformat()
        except Exception:
            pass
    m = re.search(r"\d{4}-\d{2}-\d{2}", s or "")
    return m.group(0) if m else datetime.date.today().isoformat()

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "OpportunityRadar/1.0 (+github pages)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()

def items_from(feed):
    root = ET.fromstring(fetch(feed["url"]))
    nodes = [e for e in root.iter() if e.tag.split('}')[-1] in ("item", "entry")]
    for n in nodes:
        title = strip_html(text(n, "title"))
        link = text(n, "link")
        if not link:
            for c in n:
                if c.tag.split('}')[-1] == "link" and c.attrib.get("href"):
                    link = c.attrib["href"]; break
        desc = strip_html(text(n, "description", "summary", "content"))[:600]
        date = parse_date(text(n, "pubDate", "published", "updated", "date"))
        yield title, link, desc, date

def label_for(blob, hint):
    for label, rx in TOPIC:
        if re.search(rx, blob, re.I):
            return label
    return hint

def main():
    old = {}
    if OUT.exists():
        for o in json.loads(OUT.read_text()):
            old[o["id"]] = o
    today = datetime.date.today()
    found = 0
    for feed in FEEDS:
        try:
            for title, link, desc, date in items_from(feed):
                blob = f"{title} {desc}"
                if not link or not WANT.search(blob) or NOISE.search(title) or FEE.search(blob):
                    continue
                oid = "auto-" + hashlib.sha1(link.encode()).hexdigest()[:12]
                if oid in old:
                    continue
                old[oid] = {
                    "id": oid, "title": title, "org": feed["name"], "location": "See listing",
                    "region": "International" if "Australia" in feed["name"] else "UK-wide",
                    "type": "Residency / open call", "label": label_for(blob, feed.get("category_hint", "Art & open calls")),
                    "focus": [], "url": link, "source": feed["name"] + " (auto)",
                    "note": (desc[:280] + "…") if len(desc) > 280 else desc,
                    "deadline": "", "deadlineNote": "Auto-found: open the listing to check the deadline, eligibility and that it's free",
                    "fields": ["auto-found"], "found": date, "entryLevel": True, "auto": True,
                }
                found += 1
        except Exception as e:
            print(f"! {feed['name']}: {e}")
    cutoff = (today - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    keep = sorted((o for o in old.values() if o.get("found", "") >= cutoff), key=lambda o: o["found"], reverse=True)
    OUT.write_text(json.dumps(keep, ensure_ascii=False, indent=1))
    meta_p = DATA / "meta.json"
    meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    meta["autoRun"] = datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    meta["autoAdded"] = found
    meta_p.write_text(json.dumps(meta))
    print(f"Added {found} auto-found leads; {len(keep)} kept.")

if __name__ == "__main__":
    main()
