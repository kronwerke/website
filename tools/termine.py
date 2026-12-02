#!/usr/bin/env python3
"""Builds the calendar of the site from tools/termine.json:

  termine.json       every date for programs, with offset and in UTC
  kalender.ics       the same as a calendar to subscribe to, in German
  en/calendar.ics    and in English

Usage: python3 tools/termine.py OUT   (OUT is the site's folder, "." in the repository)

An entry of tools/termine.json:
  id       stays the same for ever: calendars recognise the event by it
  start    "2027-01-16T18:00" in the file's timezone, or "2026-12-20" for a whole day
  end      the same form, optional. A timed event without it is one hour long in the
           calendar files and has "end": null in termine.json
  updated  the day the entry last changed; calendars take a change only with a newer one
  title, text, url  {"de": ..., "en": ...}; text and url are optional
  where    optional, a place as plain text
"""
import json, os, re, sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

SITE = "https://kronwerke.com"
FEEDS = {"de": "kalender.ics", "en": "en/calendar.ics"}
NAMES = {"de": "Kronwerke Termine", "en": "Kronwerke dates"}
ABOUT = {"de": "Season-Start und Events von Kronwerke", "en": "Season start and events of Kronwerke"}


def fail(msg):
    sys.exit("tools/termine.json: " + msg)


def moment(s, tz, what):
    """A day ("2026-12-20") or a local time ("2027-01-16T18:00") of the file."""
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", s):
            return date.fromisoformat(s)
        if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", s):
            return datetime.fromisoformat(s).replace(tzinfo=tz)
    except ValueError:
        pass
    fail(f"{what} {s!r} is neither YYYY-MM-DD nor YYYY-MM-DDTHH:MM")


def load(path):
    with open(path, encoding="utf-8") as f:
        src = json.load(f)
    tz = ZoneInfo(src["timezone"])
    seen, events = set(), []
    for e in src["events"]:
        i = e.get("id", "")
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", i):
            fail(f"id {i!r}: lower case letters, digits and hyphens only")
        if i in seen:
            fail(f"id {i!r} is there twice")
        seen.add(i)
        start = moment(e["start"], tz, f"{i}: start")
        end = moment(e["end"], tz, f"{i}: end") if e.get("end") else None
        whole = not isinstance(start, datetime)
        if end is not None:
            if isinstance(end, datetime) == whole:
                fail(f"{i}: start and end must both be days or both be times")
            if end < start or (not whole and end == start):
                fail(f"{i}: end is before start")
        for lang in FEEDS:
            if not e.get("title", {}).get(lang):
                fail(f"{i}: title.{lang} is missing")
        try:
            updated = date.fromisoformat(e["updated"])
        except (KeyError, ValueError):
            fail(f"{i}: updated must be a day, YYYY-MM-DD")
        events.append({"id": i, "start": start, "end": end, "whole": whole, "updated": updated,
                       "title": e["title"], "text": e.get("text", {}), "url": e.get("url", {}),
                       "where": e.get("where", "")})
    events.sort(key=lambda e: (e["start"].isoformat()[:10], e["start"].isoformat(), e["id"]))
    return src["timezone"], events


def utc(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def public(zone, events):
    out = []
    for e in events:
        s, t = e["start"], e["end"]
        item = {"id": e["id"], "title": e["title"], "all_day": e["whole"]}
        if e["whole"]:
            item.update(start=s.isoformat(), end=t.isoformat() if t else None)
        else:
            item.update(start=s.isoformat(), end=t.isoformat() if t else None,
                        start_utc=utc(s), end_utc=utc(t) if t else None)
        if e["text"]:
            item["description"] = e["text"]
        if e["url"]:
            item["url"] = e["url"]
        if e["where"]:
            item["location"] = e["where"]
        item["updated"] = e["updated"].isoformat()
        out.append(item)
    return {
        "name": "Kronwerke",
        "about": "Dates of the Minecraft server Kronwerke. start and end carry the offset of "
                 "the timezone; an all_day event has days instead, end is its last day. "
                 "end is null when no end is set.",
        "timezone": zone,
        "calendar": {lang: f"{SITE}/{p}" for lang, p in FEEDS.items()},
        "events": out,
    }


def esc(s):
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def fold(line):
    """No line of a calendar file is longer than 75 bytes; the rest goes on with a space."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not out else 74):
            out.append(cur)
            cur = b""
        cur += b
    out.append(cur)
    return "\r\n ".join(p.decode("utf-8") for p in out)


def stamp(t):
    return t.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def ics(lang, zone, events):
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Kronwerke//Termine//" + lang.upper(),
         "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
         "NAME:" + esc(NAMES[lang]), "X-WR-CALNAME:" + esc(NAMES[lang]),
         "DESCRIPTION:" + esc(ABOUT[lang]), "X-WR-CALDESC:" + esc(ABOUT[lang]),
         "X-WR-TIMEZONE:" + zone, "URL:" + f"{SITE}/{FEEDS[lang]}",
         "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H"]
    for e in events:
        s, t = e["start"], e["end"]
        changed = datetime(e["updated"].year, e["updated"].month, e["updated"].day, tzinfo=timezone.utc)
        L += ["BEGIN:VEVENT", f"UID:{e['id']}@kronwerke.com", "DTSTAMP:" + stamp(changed),
              "LAST-MODIFIED:" + stamp(changed)]
        if e["whole"]:
            # the end of a whole day event is the day after its last day
            L += ["DTSTART;VALUE=DATE:" + s.strftime("%Y%m%d"),
                  "DTEND;VALUE=DATE:" + ((t or s) + timedelta(days=1)).strftime("%Y%m%d")]
        else:
            L += ["DTSTART:" + stamp(s), "DTEND:" + stamp(t or s + timedelta(hours=1))]
        L.append("SUMMARY:" + esc(e["title"][lang]))
        if e["text"].get(lang):
            L.append("DESCRIPTION:" + esc(e["text"][lang]))
        if e["url"].get(lang):
            L.append("URL:" + e["url"][lang])
        if e["where"]:
            L.append("LOCATION:" + esc(e["where"]))
        L += ["STATUS:CONFIRMED", "TRANSP:TRANSPARENT", "END:VEVENT"]
    L.append("END:VCALENDAR")
    return "\r\n".join(fold(x) for x in L) + "\r\n"


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = sys.argv[1]
    zone, events = load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "termine.json"))
    with open(os.path.join(out, "termine.json"), "w", encoding="utf-8") as f:
        json.dump(public(zone, events), f, ensure_ascii=False, indent=2)
        f.write("\n")
    for lang, p in FEEDS.items():
        with open(os.path.join(out, p), "w", encoding="utf-8", newline="") as f:
            f.write(ics(lang, zone, events))
    print(f"{len(events)} event(s): termine.json, " + ", ".join(FEEDS.values()))


if __name__ == "__main__":
    main()
