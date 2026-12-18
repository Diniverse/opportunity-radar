"""Support Role Radar: a free daily crawler for school-support, SEND/SEMH,
mentoring, youth and student jobs around Hull and Yorkshire.

Sources (no keys needed):
  - Teaching Vacancies (GOV.UK open data API, every state school in England)
  - DWP Find a Job (GOV.UK job board; agencies, councils, charities, colleges)
Optional sources (only used when the key is set as a GitHub Actions secret):
  - Adzuna  (ADZUNA_APP_ID, ADZUNA_APP_KEY; free developer key) - covers
    Indeed-style listings from supply agencies such as Teaching Personnel,
    Tradewind and Academics
  - Reed    (REED_API_KEY; free developer key)

Writes support/data/jobs.json and support/data/meta.json. Standard library
only, so it runs free on GitHub Actions.

Run from the repo root:  python3 support/scripts/crawl_jobs.py
Debug one source:        python3 support/scripts/crawl_jobs.py --only tv --debug
"""
import base64, datetime, hashlib, html, json, os, re, sys, time, urllib.parse, urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "jobs.json"
META = DATA / "meta.json"
ARGS = sys.argv[1:]
DEBUG = "--debug" in ARGS
ONLY = ARGS[ARGS.index("--only") + 1] if "--only" in ARGS else None
TODAY = datetime.date.today()
UNSEEN_DAYS = 21          # drop a job not seen in any source for this long (when it has no closing date)
UA = "Mozilla/5.0 (compatible; SupportRoleRadar/1.0; +https://diniverse.github.io/opportunity-radar/support/)"


def log(*a):
    print(*a, flush=True)


def fetch(url, headers=None, tries=2):
    h = {"User-Agent": UA, "Accept": "*/*"}
    h.update(headers or {})
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            if i == tries - 1:
                raise
            log(f"  retry {url[:90]} ({e})")
            time.sleep(4)


def clean(s):
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>|</p>|</li>", " . ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"(\s*\.\s*){2,}", ". ", s)
    return re.sub(r"\s+", " ", s).strip(" .")


# ---------------------------------------------------------------- matching

# Role families, matched against the title first, then the description.
ROLES = [
    ("SEND & SEMH", r"\b(send|sen|semh|special (educational )?needs|special school|autism|autistic|\basc\b|\basd\b|alternative provision|pupil referral|\bpru\b|inclusion|nurture|resource base|1:1|one[- ]to[- ]one)\b"),
    ("Cover supervisor", r"\bcover (supervisor|assistant|support)\b"),
    ("Teaching assistant", r"\b(teach(ing|er)s? assistants?|\bta\b|hlta|higher level teaching|learning support|classroom (assistant|support)|support assistant|education support|\blsa\b|teaching and learning assistant|learning assistant|early years (practitioner|assistant)|nursery assistant)\b"),
    ("Exams & invigilation", r"\b(invigilat\w*|exams? (assistant|officer|support)|access arrangements|scribe|reader)\b"),
    ("Mentoring & pastoral", r"\b(mentor|pastoral|behaviour|wellbeing|student support|pupil support|attendance|safeguarding officer|family support|keyworker|key worker)\b"),
    ("Youth & community", r"\b(youth (worker|support|work|club|leader)|community (arts|engagement|worker|development)|activity (leader|instructor|coordinator)|play ?worker|holiday club|after[- ]school club|breakfast club|residential (child|support worker)|children'?s (home|support worker)|young people)\b"),
    ("Tutoring", r"\b(tutor|tuition|intervention (lead|assistant|tutor)|catch[- ]up)\b"),
    ("Arts & media in education", r"\b(creative media|media technician|digital media|drama|arts? (facilitator|tutor|instructor|technician|workshop)|music (tutor|leader|assistant)|photography|film|workshop facilitator|creative practitioner|art technician)\b"),
    ("University & student roles", r"\b(student ambassador|unitemps|student (content|digital|engagement|caller)|outreach|widening participation|open day|campus|graduate intern|student intern)\b"),
]
ROLE_WEIGHT = {"SEND & SEMH": 4, "Cover supervisor": 4, "Teaching assistant": 4, "Exams & invigilation": 3,
               "Mentoring & pastoral": 3, "Youth & community": 3, "Arts & media in education": 3,
               "University & student roles": 3, "Tutoring": 2}

# Never relevant: qualified-teacher, senior or unrelated jobs.
EXCLUDE_TITLE = re.compile(
    r"\b(head ?teacher|headteacher|deputy head|assistant head|principal|vice principal|head of|director|manager|"
    r"lead (teacher|practitioner)|teacher of|class teacher|qualified teacher|\bteachers?\b(?! ?assistants?)|lecturer|sendco|senco|"
    r"nurse|nursing|clinical|doctor|gp\b|physio|occupational therapist|psychologist|social worker|"
    r"cleaner|cook|chef|caretaker|site (staff|supervisor)|kitchen|catering|midday|lunchtime supervisor|driver|"
    r"finance|accountant|payroll|hr (officer|advisor|assistant)|receptionist|administrator|admin|it technician|network|"
    r"engineer|developer|electrician|plumber|warehouse|sales|telesales|recruitment consultant|resourcer|"
    r"care assistant|care worker|carer|domiciliary|healthcare assistant|support worker(?!.*(child|young|school|education|youth|sen|semh|autis)))\b",
    re.I)
# Teaching Vacancies categories worth keeping (others are teachers, leaders, admin, catering, site).
TV_CATEGORIES = {"teaching_assistant", "higher_level_teaching_assistant", "education_support", "sendco_support",
                 "other_support", "pastoral_health_and_welfare", "other_teaching_support", "learning_support",
                 "cover_supervisor", "support_staff"}

AREAS = [
    ("Hull & East Riding", r"\b(hull|hu\d{1,2}|kingston upon hull|east riding|east yorkshire|beverley|cottingham|hessle|anlaby|willerby|"
                           r"bridlington|driffield|goole|withernsea|hornsea|pocklington|howden|brough|hedon|market weighton|"
                           r"yo1[56]|yo25|yo4[23])\b"),
    ("Across the Humber", r"\b(scunthorpe|grimsby|cleethorpes|immingham|barton[- ]upon[- ]humber|brigg|north lincolnshire|"
                          r"north east lincolnshire|dn(1[5-9]|20|3[1-9]|40))\b"),
    ("York & North Yorkshire", r"\b(york|yo\d{1,2}|scarborough|whitby|filey|malton|selby|harrogate|hg\d|ripon|knaresborough|"
                               r"northallerton|thirsk|skipton|richmond|north yorkshire|tadcaster)\b"),
    ("Leeds", r"\b(leeds|ls\d{1,2})\b"),
    ("West Yorkshire", r"\b(bradford|bd\d{1,2}|huddersfield|hd\d|halifax|hx\d|wakefield|wf\d{1,2}|dewsbury|"
                       r"batley|keighley|pontefract|castleford|morley|pudsey|west yorkshire|calderdale|kirklees)\b"),
    ("South Yorkshire", r"\b(sheffield|s\d{1,2}|rotherham|barnsley|doncaster|dn([1-9]|1[0-4])|south yorkshire|mexborough|wath)\b"),
]
AREA_WEIGHT = {"Hull & East Riding": 4, "Leeds": 4, "Across the Humber": 2, "York & North Yorkshire": 2,
               "West Yorkshire": 1, "South Yorkshire": 1}

# Places easy to reach without a car: city buses, or a direct train of under about 40 minutes.
REACH = {
    "Hull": r"\b(hull|kingston[- ]upon[- ]hull|hu([1-9]|10|13|16|17)|cottingham|hessle|anlaby|willerby|beverley|brough|"
            r"gilberdyke|howden|goole|selby|driffield|bridlington)\b",
    "Leeds": r"\b(leeds|ls([1-9]|1[0-9]|2[0678])|horsforth|pudsey|morley|garforth|bradford|shipley|bingley|keighley|wakefield|"
             r"dewsbury|batley|huddersfield|halifax|castleford|pontefract|harrogate|york)\b",
}
PART = re.compile(r"\b(part[- ]time|casual|term[- ]time|zero[- ]hours?|ad[- ]hoc|as and when|bank (staff|worker)|relief|"
                  r"flexible hours|sessional|hourly paid|weekends?|evenings?|saturday|holiday (club|scheme)|"
                  r"supply|day[- ]to[- ]day|temporary)\b", re.I)
HOURS = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*(?:-|to|–)?\s*(\d{1,2}(?:\.\d+)?)?\s*(?:hours|hrs)\s*(?:per|a|each|/)?\s*(?:week|wk|pw)", re.I)
FULL = re.compile(r"\b(full[- ]time|37 hours|36 hours|35 hours|32\.5 hours|permanent full)\b", re.I)
DRIVING = re.compile(r"\b(full (uk )?driving licen[cs]e|own (car|transport|vehicle)|access to a (car|vehicle)|business insurance)\b", re.I)
NO_VISA = re.compile(r"\b(unable to (offer|provide) (visa )?sponsor|cannot sponsor|no (visa )?sponsorship|must have (the )?(existing )?right to work)\b", re.I)
EXP_LEVEL3 = re.compile(r"\blevel 3\b.*\b(qualif|childcare|early years|teaching assistant)|\bnvq ?3\b", re.I)


def first_match(rules, text):
    for name, rx in rules:
        if re.search(rx, text, re.I):
            return name
    return None


def classify(job):
    """Fill role, area, hours and flags; return None to drop the job."""
    title, desc = job["title"], job.get("desc", "")
    loc = " ".join([job.get("location", ""), job.get("postcode", "")])
    if EXCLUDE_TITLE.search(title):
        return None
    role = first_match(ROLES, title) or first_match(ROLES, desc[:1500])
    if not role:
        return None
    area = first_match(AREAS, loc) or first_match(AREAS, title + " " + desc[:400])
    if not area:
        return None
    blob = f"{title} {job.get('hours', '')} {desc}"
    hrs = None
    m = HOURS.search(blob)
    if m:
        try:
            hrs = float(m.group(2) or m.group(1))
        except ValueError:
            hrs = None
    if hrs is not None and hrs <= 20:
        hours = "Up to 20 hrs"
    elif (hrs is not None and hrs >= 30) or FULL.search(blob) and not PART.search(job.get("hours", "") + " " + title):
        hours = "Full-time"
    elif PART.search(blob):
        hours = "Part-time / flexible"
    else:
        hours = "Hours: check"
    flags = []
    if DRIVING.search(blob):
        flags.append("Driving licence or car")
    if NO_VISA.search(blob):
        flags.append("Says 'existing right to work'")
    if EXP_LEVEL3.search(blob):
        flags.append("Level 3 qualification asked")
    if re.search(r"\b(supply|agency)\b", blob, re.I) or re.search(r"recruit|personnel|staffing|tradewind|academics|teachingpersonnel|prospero|randstad|vision for education|reeson|engage|hays|aspire|aquinas|qualiteach|tes\b", job.get("org", ""), re.I):
        flags.append("Agency")
    reach = [k for k, rx in REACH.items() if re.search(rx, loc + " " + title, re.I)]
    job.update(role=role, area=area, hours=hours, flags=flags, reach=reach)
    days_old = 0
    try:
        days_old = (TODAY - datetime.date.fromisoformat(job.get("posted") or TODAY.isoformat())).days
    except ValueError:
        pass
    job["score"] = (ROLE_WEIGHT.get(role, 1) + AREA_WEIGHT.get(area, 0)
                    + {"Up to 20 hrs": 3, "Part-time / flexible": 2, "Hours: check": 1, "Full-time": 0}[hours]
                    + (2 if reach else 0) - (3 if "Driving licence or car" in flags else 0) + (1 if days_old <= 3 else 0))
    return job


PAY = re.compile(r"£\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:-|–|to)\s?£?\s?\d[\d,]*(?:\.\d+)?)?(?:\s?(?:per hour|an hour|ph\b|per annum|pa\b|p\.a\.|fte|actual|pro rata|per day|a day))?", re.I)


def make(source, url, title, org, location="", postcode="", pay="", hours="", posted="", deadline="", desc=""):
    if not pay:
        m = PAY.search(clean(desc))
        pay = m.group(0) if m else ""
    return {
        "id": "j-" + hashlib.sha1(url.split("?")[0].encode()).hexdigest()[:12],
        "title": clean(title)[:160], "org": clean(org)[:120], "location": clean(location)[:120],
        "postcode": (postcode or "").upper().strip(), "pay": clean(pay)[:80], "hours": clean(hours)[:80],
        "posted": posted, "deadline": deadline, "url": url, "source": source, "desc": clean(desc)[:3000],
    }


# ---------------------------------------------------------------- Teaching Vacancies

def teaching_vacancies():
    out, seen_cats, last_sig = [], {}, None
    url, page = "https://teaching-vacancies.service.gov.uk/api/v1/jobs.json", 1
    while url and page <= 150:
        try:
            data = json.loads(fetch(url, {"Accept": "application/json"}))
        except Exception as e:
            log(f"  Teaching Vacancies page {page} failed: {e}")
            break
        items = data.get("data") or []
        if DEBUG and page == 1:
            log("  TV top-level keys:", list(data.keys()), "links:", data.get("links"), "meta:", data.get("meta"))
        if not items:
            break
        sig = (items[0].get("url"), items[-1].get("url"))
        if sig == last_sig:
            log("  Teaching Vacancies: page parameter ignored, stopping")
            break
        last_sig = sig
        for it in items:
            cat = it.get("occupationalCategory") or ""
            seen_cats[cat] = seen_cats.get(cat, 0) + 1
            addr = ((it.get("jobLocation") or {}).get("address") or {}) if isinstance(it.get("jobLocation"), dict) else {}
            if isinstance(it.get("jobLocation"), list) and it["jobLocation"]:
                addr = (it["jobLocation"][0] or {}).get("address") or {}
            if "yorkshire" not in (addr.get("addressRegion") or "").lower():
                continue
            title = it.get("title") or ""
            if cat not in TV_CATEGORIES and not first_match(ROLES, title):
                continue
            sal = it.get("baseSalary") or {}
            pay = ""
            if isinstance(sal, list):
                sal = sal[0] if sal else {}
            if isinstance(sal, dict):
                v = sal.get("value") or {}
                if isinstance(v, (int, float, str)) and str(v).replace(".", "").isdigit():
                    pay = f"£{float(v):,.0f}"
                if isinstance(v, dict):
                    lo, hi, unit = v.get("minValue"), v.get("maxValue"), (v.get("unitText") or "").lower()
                    if lo or hi:
                        pay = "£" + " – £".join(f"{float(x):,.0f}" for x in (lo, hi) if x) + (f" per {unit}" if unit else "")
            et = it.get("employmentType") or []
            hours = ", ".join(x.replace("_", " ").title() for x in (et if isinstance(et, list) else [et]))
            org = (it.get("hiringOrganization") or {}).get("name") or ""
            out.append(make("Teaching Vacancies", it.get("url") or "", title, org,
                            addr.get("addressLocality") or "", addr.get("postalCode") or "", pay, hours,
                            (it.get("datePosted") or "")[:10], (it.get("validThrough") or "")[:10],
                            it.get("description") or ""))
        links = data.get("links") if isinstance(data.get("links"), dict) else {}
        page += 1
        if links.get("next"):
            url = urllib.parse.urljoin(url, links["next"])
        elif len(items) >= 10:
            url = f"https://teaching-vacancies.service.gov.uk/api/v1/jobs.json?page={page}"
        else:
            url = None
        time.sleep(0.6)
    if DEBUG:
        log("  TV categories seen:", dict(sorted(seen_cats.items(), key=lambda x: -x[1])))
    log(f"  Teaching Vacancies: {len(out)} Yorkshire support roles from {page} pages")
    return out


# ---------------------------------------------------------------- DWP Find a Job

FAJ_TERMS_HULL = ["teaching assistant", "cover supervisor", "learning support", "SEN", "SEMH", "special needs",
                  "invigilator", "learning mentor", "pastoral", "behaviour", "youth worker", "tutor",
                  "activity leader", "student ambassador", "children support worker", "school"]
FAJ_TERMS_WIDE = ["teaching assistant", "cover supervisor", "SEMH", "invigilator", "youth worker"]
FAJ_WIDE_PLACES = ["York", "Leeds", "Sheffield", "Doncaster", "Scunthorpe"]


class FAJParser(HTMLParser):
    """Pulls result blocks out of a Find a Job search page."""

    def __init__(self):
        super().__init__()
        self.jobs, self.cur, self.in_li, self.in_a, self.buf, self.depth = [], None, False, False, "", 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "div" and "search-result" in cls.split():
            self.cur = {"title": "", "url": "", "lis": []}
            self.jobs.append(self.cur)
        if self.cur is None:
            return
        if tag == "a" and "/details/" in (a.get("href") or "") and not self.cur["url"]:
            self.cur["url"] = urllib.parse.urljoin("https://findajob.dwp.gov.uk/", a["href"])
            self.in_a, self.buf = True, ""
        elif tag == "li":
            self.in_li, self.buf = True, ""

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        if tag == "a" and self.in_a:
            self.cur["title"], self.in_a = self.buf.strip(), False
        elif tag == "li" and self.in_li:
            self.cur["lis"].append(re.sub(r"\s+", " ", self.buf).strip())
            self.in_li = False

    def handle_data(self, d):
        if self.in_a or self.in_li:
            self.buf += d


def parse_date_words(s):
    m = re.search(r"(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})", s or "")
    if not m:
        return ""
    try:
        return datetime.datetime.strptime(" ".join(m.groups()), "%d %B %Y").date().isoformat()
    except ValueError:
        return ""


def faj_search(term, where, dist):
    q = urllib.parse.urlencode({"q": term, "w": where, "d": dist, "pp": 50, "sb": "date", "sd": "down"})
    page = fetch("https://findajob.dwp.gov.uk/search?" + q)
    p = FAJParser()
    p.feed(page)
    if DEBUG and not p.jobs:
        log("  FAJ: no search-result blocks; first 1500 chars:\n", page[:1500])
    out = []
    for j in p.jobs:
        if not j["url"]:
            continue
        lis = j["lis"]
        posted = next((parse_date_words(x) for x in lis if parse_date_words(x)), "")
        org, loc = "", ""
        for x in lis:
            if " - " in x and not x.startswith("£"):
                org, loc = x.split(" - ", 1)
                break
        pay = next((x for x in lis if "£" in x), "")
        hours = ", ".join(x for x in lis if re.search(r"(full|part) time|permanent|temporary|contract|apprentice", x, re.I))
        pc = re.search(r"\b([A-Z]{1,2}\d{1,2}[A-Z]?)\b", loc)
        out.append(make("DWP Find a Job", j["url"], j["title"], org, loc, pc.group(1) if pc else "", pay, hours, posted, "", " ".join(lis)))
    return out


def faj_details(job):
    """Fetch closing date and description for one Find a Job listing."""
    try:
        page = fetch(job["url"])
    except Exception as e:
        log(f"  details failed {job['url']}: {e}")
        return
    m = re.search(r"Closing date:?\s*</t[hd]>\s*<td[^>]*>(.*?)</td>", page, re.S | re.I)
    if m:
        job["deadline"] = parse_date_words(clean(m.group(1)))
    m = re.search(r'<div[^>]*itemprop="description"[^>]*>(.*?)</div>', page, re.S | re.I) or \
        re.search(r'<h2[^>]*>\s*Summary\s*</h2>(.*?)(<h2|<footer)', page, re.S | re.I)
    if m:
        job["desc"] = clean(m.group(1))[:3000]
    m = re.search(r"Hours:?\s*</t[hd]>\s*<td[^>]*>(.*?)</td>", page, re.S | re.I)
    if m:
        job["hours"] = (job.get("hours", "") + ", " + clean(m.group(1))).strip(", ")


def find_a_job(known):
    out, seen = [], set()
    searches = [(t, "Hull", 30) for t in FAJ_TERMS_HULL] + [(t, p, 10) for p in FAJ_WIDE_PLACES for t in FAJ_TERMS_WIDE]
    fails = 0
    for term, where, dist in searches:
        if fails >= 3:
            log("  Find a Job: 3 failures in a row, skipping the rest today (it often blocks cloud servers)")
            break
        try:
            got = faj_search(term, where, dist)
            fails = 0
        except Exception as e:
            log(f"  Find a Job '{term}' near {where} failed: {e}")
            fails += 1
            continue
        n = 0
        for j in got:
            if j["id"] not in seen:
                seen.add(j["id"]); out.append(j); n += 1
        if DEBUG:
            log(f"  FAJ '{term}' near {where}: {len(got)} results, {n} new")
        time.sleep(2.5)
    # Fetch details only for new, plausible jobs (polite and quick).
    fetched = 0
    for j in out:
        if j["id"] in known:
            old = known[j["id"]]
            j["deadline"], j["desc"] = old.get("deadline", ""), old.get("desc", j["desc"])
            continue
        if fetched >= 90 or EXCLUDE_TITLE.search(j["title"]) or not (first_match(ROLES, j["title"]) or first_match(ROLES, j["desc"])):
            continue
        faj_details(j); fetched += 1
        time.sleep(1.5)
    log(f"  Find a Job: {len(out)} listings from {len(searches)} searches, {fetched} detail pages read")
    return out


# ---------------------------------------------------------------- optional: Adzuna, Reed

def adzuna():
    aid, key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (aid and key):
        log("  Adzuna: skipped (no ADZUNA_APP_ID / ADZUNA_APP_KEY secret)")
        return []
    out = []
    for term in ["teaching assistant", "cover supervisor", "SEMH", "SEN support", "invigilator", "learning mentor", "youth worker"]:
        for where, km in [("Hull", 40), ("York", 15), ("Leeds", 15), ("Sheffield", 15)]:
            q = urllib.parse.urlencode({"app_id": aid, "app_key": key, "what": term, "where": where, "distance": km,
                                        "results_per_page": 50, "max_days_old": 21, "sort_by": "date",
                                        "content-type": "application/json"})
            try:
                data = json.loads(fetch("https://api.adzuna.com/v1/api/jobs/gb/search/1?" + q))
            except Exception as e:
                log(f"  Adzuna '{term}' {where} failed: {e}")
                continue
            for r in data.get("results", []):
                loc = (r.get("location") or {}).get("display_name", "")
                lo, hi = r.get("salary_min"), r.get("salary_max")
                pay = ("£" + " – £".join(f"{x:,.0f}" for x in (lo, hi) if x)) if (lo or hi) and not r.get("salary_is_predicted") == "1" else ""
                hours = " ".join(x for x in [r.get("contract_time") or "", r.get("contract_type") or ""] if x).replace("_", " ")
                out.append(make("Adzuna", r.get("redirect_url", ""), r.get("title", ""), (r.get("company") or {}).get("display_name", ""),
                                loc, "", pay, hours, (r.get("created") or "")[:10], "", r.get("description", "")))
            time.sleep(1)
    log(f"  Adzuna: {len(out)} listings")
    return out


def reed():
    key = os.environ.get("REED_API_KEY")
    if not key:
        log("  Reed: skipped (no REED_API_KEY secret)")
        return []
    auth = "Basic " + base64.b64encode((key + ":").encode()).decode()
    out = []
    for term in ["teaching assistant", "cover supervisor", "SEMH", "SEN", "invigilator", "learning mentor", "youth worker"]:
        for where, miles in [("Hull", 25), ("York", 10), ("Leeds", 10), ("Sheffield", 10)]:
            q = urllib.parse.urlencode({"keywords": term, "locationName": where, "distanceFromLocation": miles, "resultsToTake": 100})
            try:
                data = json.loads(fetch("https://www.reed.co.uk/api/1.0/search?" + q, {"Authorization": auth}))
            except Exception as e:
                log(f"  Reed '{term}' {where} failed: {e}")
                continue
            for r in data.get("results", []):
                lo, hi = r.get("minimumSalary"), r.get("maximumSalary")
                pay = ("£" + " – £".join(f"{x:,.0f}" for x in (lo, hi) if x)) if (lo or hi) else ""
                exp = r.get("expirationDate") or ""
                dl = ""
                if re.match(r"\d{2}/\d{2}/\d{4}", exp):
                    d, mth, y = exp[:10].split("/"); dl = f"{y}-{mth}-{d}"
                posted = ""
                if re.match(r"\d{2}/\d{2}/\d{4}", r.get("date") or ""):
                    d, mth, y = r["date"][:10].split("/"); posted = f"{y}-{mth}-{d}"
                out.append(make("Reed", r.get("jobUrl", ""), r.get("jobTitle", ""), r.get("employerName", ""),
                                r.get("locationName", ""), "", pay, "", posted, dl, r.get("jobDescription", "")))
            time.sleep(1)
    log(f"  Reed: {len(out)} listings")
    return out


# ---------------------------------------------------------------- main

def norm_key(j):
    return re.sub(r"[^a-z0-9]", "", (j["title"] + j["org"]).lower())[:80]


def main():
    known = {}
    if OUT.exists():
        try:
            known = {j["id"]: j for j in json.loads(OUT.read_text())}
        except Exception:
            known = {}
    sources = {"tv": teaching_vacancies, "faj": lambda: find_a_job(known), "adzuna": adzuna, "reed": reed}
    raw, report = [], {}
    for name, fn in sources.items():
        if ONLY and name != ONLY:
            continue
        log(f"Source: {name}")
        try:
            got = fn()
        except Exception as e:
            log(f"  {name} FAILED: {e}")
            got = []
        report[name] = len(got)
        raw += got

    today = TODAY.isoformat()
    fresh, dupes = {}, set()
    for j in raw:
        if not j["url"] or (j["deadline"] and j["deadline"] < today):
            continue
        j = classify(j)
        if not j:
            continue
        k = norm_key(j)
        if k in dupes and j["id"] not in fresh:
            continue  # same job listed on two boards: keep the first (official boards come first)
        dupes.add(k)
        old = known.get(j["id"], {})
        j["found"] = old.get("found") or today
        j["seen"] = today
        j["note"] = j["desc"][:300] + ("…" if len(j["desc"]) > 300 else "")
        fresh[j["id"]] = j

    added = sum(1 for i in fresh if i not in known)
    # Keep jobs that dropped out of today's results if they are still open.
    cutoff = (TODAY - datetime.timedelta(days=UNSEEN_DAYS)).isoformat()
    for i, j in known.items():
        if i in fresh:
            continue
        if j.get("deadline"):
            if j["deadline"] >= today:
                fresh[i] = j
        elif j.get("seen", "") >= cutoff:
            fresh[i] = j

    jobs = sorted(fresh.values(), key=lambda j: (-j.get("score", 0), j.get("deadline") or "9999", j["title"]))
    for j in jobs:
        j.pop("desc", None)
    OUT.write_text(json.dumps(jobs, ensure_ascii=False, indent=1))
    META.write_text(json.dumps({"lastRun": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                                "added": added, "total": len(jobs), "sources": report}))
    by_role, by_area = {}, {}
    for j in jobs:
        by_role[j["role"]] = by_role.get(j["role"], 0) + 1
        by_area[j["area"]] = by_area.get(j["area"], 0) + 1
    log(f"\nKept {len(jobs)} jobs ({added} new today). Raw per source: {report}")
    log("By role:", by_role)
    log("By area:", by_area)
    for j in jobs[:15]:
        log(f"  [{j['score']}] {j['title']} | {j['org']} | {j['location']} | {j['hours']} | closes {j['deadline'] or '?'} | {j['source']}")


if __name__ == "__main__":
    main()
