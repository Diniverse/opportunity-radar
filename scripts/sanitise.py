"""Strip personal details from data/opps.json before it is public.

The private database keeps notes written for one person. The public site only
needs the listing facts, so this keeps an allowlist of fields, drops the
personal "note" entirely, and drops any remaining sentence or tag written to
or about a reader (pronouns, study or visa status).

Run from the repo root:  python3 scripts/sanitise.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "opps.json"

KEEP = [
    "id", "title", "org", "location", "region", "type", "label", "focus", "intlFees",
    "url", "source", "deadline", "deadlineNote", "fields", "found", "pay",
    "entryLevel", "sector", "sponsorship", "visaRoute", "cost", "auto",
    "paid", "fee", "feeGBP", "feeWaiver", "whyPay",
]

PERSONAL = re.compile(
    r"\b(he|him|his|she|her|you|your|yours|yourself|mres|msc|bsc|degree|"
    r"student visa|graduate visa|supervisors?|own department|noah|okwudini|xo dini|"
    r"atum ridm|ala praxis|nigerian passport|international advice team)\b",
    re.I,
)
PERSONAL_TAGS = re.compile(r"student visa|after mres|mres|xo dini", re.I)
# A bracketed aside written to or about the reader, e.g. "(tip from ... via LinkedIn)".
PERSONAL_ASIDE = re.compile(
    r"\s*\([^()]*\b(noah|okwudini|you|your|you've|yours)\b[^()]*\)", re.I
)


def clean_text(text):
    if not text:
        return text
    sentences = re.split(r"(?<=[.!?])\s+", str(text).strip())
    kept = [s for s in sentences if s and not PERSONAL.search(s)]
    return " ".join(kept)


def clean(o):
    out = {k: o[k] for k in KEEP if k in o}
    for k in ("title", "org", "location", "source"):
        if isinstance(out.get(k), str):
            out[k] = PERSONAL_ASIDE.sub("", out[k]).strip()
    for k in ("deadlineNote", "pay", "cost", "feeWaiver", "whyPay"):
        if k in out:
            out[k] = clean_text(out[k])
    if isinstance(out.get("fields"), list):
        out["fields"] = [f for f in out["fields"] if not PERSONAL_TAGS.search(str(f))]
    return out


def main():
    data = json.loads(PATH.read_text(encoding="utf-8"))
    cleaned = [clean(o) for o in data]
    PATH.write_text(json.dumps(cleaned, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"sanitised {len(cleaned)} opportunities")


if __name__ == "__main__":
    main()
