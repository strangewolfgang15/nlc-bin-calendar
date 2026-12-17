"""Build an iCalendar feed from North Lanarkshire Council's public calendar."""
import datetime as dt
import html
import os
from pathlib import Path
import re
import sys
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

BASE = "https://www.northlanarkshire.gov.uk/bin-collection-dates"
TYPES = {
    "general-waste": ("Grey bin", "General waste", "🗑️"),
    "blue-lidded-recycling-bin": ("Blue bin", "Paper and cardboard", "📦"),
    "glass-metals-plastics-and-cartons": ("Green-lid bin", "Glass, metal, plastic and cartons", "♻️"),
    "food-and-garden": ("Brown bin", "Food and garden waste", "🌿"),
}
BROWN = "food-and-garden"
MONTHS = {dt.date(2000, n, 1).strftime("%B"): n for n in range(1, 13)}
DATE_RE = r"\d{1,2}(?:st|nd|rd|th)?\s+(?:" + "|".join(MONTHS) + r")\s+\d{4}"
WEEKDAY = r"(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s+)?"

def clean(text):
    return " ".join(text.split())

class Tables(HTMLParser):
    """Collect visible table cells, captions and nearby notice headings."""
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.text = []
        self.table = self.row = self.cell = None
        self.caption = False
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            self.table = {"before": clean(" ".join(self.text))[-500:],
                          "caption": "", "rows": []}
        elif self.table is not None:
            if tag == "caption":
                self.caption = True
            elif tag == "tr":
                self.row = []
            elif tag in ("td", "th") and self.row is not None:
                self.cell = [attrs.get("class", ""), ""]

    def handle_data(self, data):
        self.text.append(data)
        if self.table is not None and self.caption:
            self.table["caption"] += data
        if self.cell is not None:
            self.cell[1] += data

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.cell[1] = clean(self.cell[1])
            self.row.append(tuple(self.cell))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.table["rows"].append(self.row)
            self.row = None
        elif tag == "caption":
            self.caption = False
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None

def property_calendar_url(source):
    url = urlsplit(source)
    if (url.scheme != "https" or url.netloc != "www.northlanarkshire.gov.uk"
            or not re.fullmatch(r"/bin-collection-dates/\d+/\d+/?", url.path)
            or url.query or url.fragment):
        raise ValueError("Invalid property-specific council URL")
    return urlunsplit(("https", url.netloc, url.path.replace(
        "/bin-collection-dates/", "/bin-collection-calendar/").rstrip("/"), "", ""))

def fetch(url):
    request = Request(url, headers={"User-Agent": "NLC-BinCalendar/1.0 (personal calendar; daily refresh)"})
    with urlopen(request, timeout=45) as response:
        return response.read(3_000_000).decode("utf-8", errors="replace")

def parse_calendar(source):
    events, months = set(), set()
    for table in Tables(source).tables:
        match = re.fullmatch(r"([A-Za-z]+)\s+(\d{4})", clean(table["caption"]))
        if not match or match[1] not in MONTHS:
            continue
        year, month = int(match[2]), MONTHS[match[1]]
        months.add((year, month))
        for row in table["rows"]:
            for classes, label in row:
                if not classes or not label.isdigit():
                    continue
                keys = []
                for cls in classes.split():
                    parts = cls.split("--")
                    if all(p in TYPES for p in parts):
                        keys.extend(parts)
                if not keys:
                    raise ValueError("Unknown calendar cell style")
                day = dt.date(year, month, int(label))
                events.update((day, kind) for kind in keys)
    if len(months) < 6 or len(events) < 25 or set(k for _, k in events) != set(TYPES):
        raise ValueError("Calendar format or completeness check failed")
    return events

def notice_date(value):
    value = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", value)
    return dt.datetime.strptime(clean(value), "%d %B %Y").date()

def festive_adjustments(events, notice):
    """Apply explicitly dated council notices; retain the confirmed 2026/27 blackout."""
    parsed = Tables(notice)
    text = clean(" ".join(parsed.text))
    suspensions = [(dt.date(2026, 12, 14), dt.date(2027, 1, 10))]
    for match in re.finditer(
        r"no\s+food\s*/\s*garden\s*\(brown bin\)\s+collections\s+between\s+"
        + WEEKDAY + "(" + DATE_RE + r")\s+and\s+" + WEEKDAY + "(" + DATE_RE + ")",
        text, flags=re.I):
        suspensions.append((notice_date(match[1]), notice_date(match[2])))
    # The current council notice has a heading per original collection date,
    # followed by a table of replacement dates for the affected bin types.
    result = set(events)
    for table in parsed.tables:
        matches = list(re.finditer(r"Collections due on\s+" + WEEKDAY +
                                  "(" + DATE_RE + ")", table["before"], re.I))
        if not matches:
            continue
        original = notice_date(matches[-1][1])
        for row in table["rows"]:
            if len(row) < 2:
                continue
            name = row[0][1].lower()
            kind = (("blue-lidded-recycling-bin" if "blue" in name else
                     "glass-metals-plastics-and-cartons" if "green" in name else
                     "general-waste" if "grey" in name or "general waste" in name else
                     None))
            new_date = re.search(DATE_RE, row[1][1], flags=re.I)
            if kind and new_date and (original, kind) in result:
                result.discard((original, kind))
                result.add((notice_date(new_date[0]), kind))
    return {(day, kind) for day, kind in result
            if kind != BROWN or not any(start <= day <= end for start, end in suspensions)}

def ics_escape(text):
    return text.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")

def fold(line):
    """iCalendar lines may be at most 75 octets, without splitting a UTF-8 character."""
    chunks, segment, size = [], "", 0
    for char in line:
        n = len(char.encode("utf-8"))
        if size + n > 75:
            chunks.append(segment)
            segment, size = " ", 1
        segment += char
        size += n
    return "\r\n".join(chunks + [segment])

def calendar_bytes(events, stamp):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//NLC Personal Bin Calendar//EN",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Bin collections",
             "X-WR-TIMEZONE:Europe/London", "X-PUBLISHED-TTL:PT24H",
             "REFRESH-INTERVAL;VALUE=DURATION:PT24H"]
    for day, kind in sorted(events):
        name, details, emoji = TYPES[kind]
        lines += ["BEGIN:VEVENT",
                  f"UID:{kind}-{day:%Y%m%d}@nlc-bin-calendar",
                  f"DTSTAMP:{stamp:%Y%m%dT%H%M%SZ}",
                  f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
                  f"DTEND;VALUE=DATE:{day + dt.timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{ics_escape(emoji + ' ' + name)}",
                  f"DESCRIPTION:{ics_escape(details + '. Please put your bin out by 7am.')}",
                  "TRANSP:TRANSPARENT",
                  "BEGIN:VALARM", "TRIGGER:-PT6H", "ACTION:DISPLAY",
                  f"DESCRIPTION:{ics_escape('Put out the ' + name.lower())}",
                  "END:VALARM", "END:VEVENT"]
    lines += ["END:VCALENDAR"]
    return ("\r\n".join(fold(line) for line in lines) + "\r\n").encode()

def build_page(events, today):
    items = "".join(
        f"<li><strong>{html.escape(TYPES[k][2] + ' ' + TYPES[k][0])}</strong>"
        f"<span>{d.strftime('%A %d %B %Y')}</span></li>"
        for d, k in sorted(events) if d >= today
    )
    feed = "webcal://strangewolfgang15.github.io/nlc-bin-calendar/calendar.ics"
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bin collections</title>
<style>
body{{font:16px/1.5 system-ui,sans-serif;margin:0;background:#f4f5f2;color:#202a28}}
main{{max-width:560px;margin:0 auto;padding:32px 20px}}
h1{{font-size:2rem;margin:0 0 8px}} a{{color:#055f55}}
.button{{display:block;text-align:center;background:#12685c;color:#fff;padding:15px;border-radius:12px;text-decoration:none;font-weight:700}}
ul{{list-style:none;padding:0}} li{{background:white;border:1px solid #e4e7e3;border-radius:12px;margin:8px 0;padding:14px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}}
.small{{font-size:.9rem;color:#56655d}}
</style><main><h1>Bin collections</h1><p>North Lanarkshire · Put bins out by 7am.</p>
<a class="button" href="{feed}">Subscribe on Apple Calendar</a>
<p><a href="calendar.ics">Calendar feed (.ics)</a> · Updated {today:%d %B %Y}</p>
<p class="small">Dates are checked daily against the council's published schedule. Calendar app refresh times vary.</p>
<h2>Upcoming collections</h2><ul>{items}</ul>
<p class="small">Source: <a href="{BASE}">North Lanarkshire Council</a>. No address or property identifier is published.</p>
</main></html>"""

def main():
    try:
        url = property_calendar_url(os.environ.get("NLC_COLLECTION_URL", ""))
        now = dt.datetime.now(dt.timezone.utc)
        today = now.astimezone(ZoneInfo("Europe/London")).date()
        events = festive_adjustments(parse_calendar(fetch(url)), fetch(BASE))
        if max(day for day, _ in events) < today + dt.timedelta(days=30):
            raise ValueError("Calendar has insufficient future coverage")
        out = Path("public")
        out.mkdir(exist_ok=True)
        (out / "calendar.ics").write_bytes(calendar_bytes(events, now))
        (out / "index.html").write_text(build_page(events, today), encoding="utf-8")
        print(f"Generated {len(events)} collection events.")
    except Exception as exc:
        # Never log the property URL, response body, or request exception details.
        print(f"Calendar build failed ({type(exc).__name__}); previous deployment retained.", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
