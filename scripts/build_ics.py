"""Build data/deadlines.ics from data/opps.json so people can subscribe to every open deadline.

Run from the repo root:  python3 scripts/build_ics.py
"""
import json
import datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def esc(s):
    s = str(s or "")
    for a, b in (("\\", "\\\\"), (";", "\\;"), (",", "\\,"), ("\n", "\\n")):
        s = s.replace(a, b)
    return s


def fold(line):
    # RFC 5545: lines longer than 75 octets are folded with CRLF + space.
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > 74:
            out.append(cur)
            cur = " " + ch
        else:
            cur += ch
    out.append(cur)
    return "\r\n".join(out)


def main():
    opps = json.loads((ROOT / "data" / "opps.json").read_text(encoding="utf-8"))
    today = dt.date.today()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Opportunity Radar//EN",
        "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Opportunity Radar deadlines",
        "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H",
    ]
    n = 0
    for o in opps:
        if o.get("paid"):
            continue  # paid-entry items stay out of the shared deadline feed
        d = o.get("deadline") or ""
        try:
            day = dt.date.fromisoformat(d)
        except ValueError:
            continue
        if day < today:
            continue
        n += 1
        end = day + dt.timedelta(days=1)
        desc = " · ".join(x for x in [o.get("org"), o.get("label"), o.get("deadlineNote"), o.get("url")] if x)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{o.get('id')}@opportunity-radar",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}",
            f"DTEND;VALUE=DATE:{end.strftime('%Y%m%d')}",
            "SUMMARY:" + esc("Closes: " + (o.get("title") or "")),
            "DESCRIPTION:" + esc(desc),
            "URL:" + esc(o.get("url")),
            "BEGIN:VALARM", "TRIGGER:-P7D", "ACTION:DISPLAY",
            "DESCRIPTION:" + esc("7 days left: " + (o.get("title") or "")), "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    (ROOT / "data" / "deadlines.ics").write_text("\r\n".join(fold(l) for l in lines) + "\r\n", encoding="utf-8")
    print(f"wrote data/deadlines.ics with {n} deadlines")


if __name__ == "__main__":
    main()
