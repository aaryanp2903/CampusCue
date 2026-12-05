"""Turn messy deadline text into (title, IST datetime, notes).

Handles: today/aaj, tomorrow/kal, day after tomorrow/parso, weekdays
("fri", "next friday"), "in 3 days", numeric dates (12/11 = 12 Nov,
Indian DD/MM), "12 dec", "dec 12", times ("5pm", "17:30", "5:30 pm"),
and parts of day (morning/subah, evening/shaam, night/raat, eod, noon).
"""
import re
from datetime import datetime, timedelta, time

from config import IST

WEEKDAYS = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2, "thu": 3, "thur": 3, "thurs": 3, "thursday": 3,
    "fri": 4, "friday": 4, "sat": 5, "saturday": 5, "sun": 6, "sunday": 6,
}
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
PART_OF_DAY = {
    "morning": time(9, 0), "subah": time(9, 0),
    "noon": time(12, 0), "afternoon": time(14, 0), "dopahar": time(14, 0),
    "evening": time(18, 0), "shaam": time(18, 0), "sham": time(18, 0),
    "night": time(21, 0), "raat": time(21, 0), "rat": time(21, 0),
    "eod": time(23, 59), "midnight": time(23, 59),
}
FILLER = {"due", "by", "on", "at", "before", "tak", "ko", "ka", "ki", "-", ":"}
DEFAULT_TIME = time(23, 59)

WD = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
MN = "|".join(sorted(MONTHS, key=len, reverse=True))
PD = "|".join(sorted(PART_OF_DAY, key=len, reverse=True))

RE_TIME_AMPM = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b")
RE_TIME_24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
RE_NUM_DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b")
RE_DAY_MON = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({MN})\b")
RE_MON_DAY = re.compile(rf"\b({MN})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b")
RE_IN_DAYS = re.compile(r"\bin\s+(\d{1,2})\s+days?\b|\b(\d{1,2})\s+din\s+(?:baad|bad|mein|me)\b")
RE_WEEKDAY = re.compile(rf"\b(?:(next|this|agle|agla)\s+)?({WD})\b")
RE_REL = re.compile(r"\b(day after tomorrow|tomorrow|tmrw|tmr|today|tonight|aaj|kal|parso|parson)\b")
RE_PART = re.compile(rf"\b({PD})\b")


class ParseError(Exception):
    pass


def parse_deadline(text: str, now: datetime | None = None):
    """Return (title, due_ist, notes). Raises ParseError if no date found."""
    now = now or datetime.now(IST)
    today = now.date()
    low = text.lower()
    spans = []  # (start, end) of text used for date/time, removed from title
    notes = []

    def take(m):
        spans.append(m.span())

    # ---------- time ----------
    t = None
    if m := RE_TIME_AMPM.search(low):
        h, mins, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if 1 <= h <= 12 and mins < 60:
            h = h % 12 + (12 if ap == "pm" else 0)
            t = time(h, mins)
            take(m)
    if t is None and (m := RE_TIME_24.search(low)):
        t = time(int(m.group(1)), int(m.group(2)))
        take(m)

    # ---------- date ----------
    d = None
    if m := RE_NUM_DATE.search(low):
        day, mon, yr = int(m.group(1)), int(m.group(2)), m.group(3)
        year = int(yr) + (2000 if yr and len(yr) == 2 else 0) if yr else today.year
        try:
            d = datetime(year, mon, day).date()
            if not yr and d < today:
                d = d.replace(year=year + 1)
                notes.append("that date has passed this year, so I used next year")
            take(m)
            notes.append(f"read {m.group(0)} as day/month")
        except ValueError:
            raise ParseError(f"'{m.group(0)}' is not a valid date (I read dates as DD/MM).")
    if d is None and (m := RE_DAY_MON.search(low) or RE_MON_DAY.search(low)):
        g1, g2 = m.group(1), m.group(2)
        day, mon = (int(g1), MONTHS[g2]) if g1.isdigit() else (int(g2), MONTHS[g1])
        try:
            d = datetime(today.year, mon, day).date()
        except ValueError:
            raise ParseError(f"'{m.group(0)}' is not a valid date.")
        if d < today:
            d = d.replace(year=today.year + 1)
        take(m)
    if d is None and (m := RE_IN_DAYS.search(low)):
        d = today + timedelta(days=int(m.group(1) or m.group(2)))
        take(m)
    if d is None and (m := RE_REL.search(low)):
        word = m.group(1)
        if word in ("today", "tonight", "aaj"):
            d = today
            if word == "tonight" and t is None:
                t = time(21, 0)
        elif word in ("tomorrow", "tmrw", "tmr", "kal"):
            d = today + timedelta(days=1)
            if word == "kal":
                notes.append("read 'kal' as tomorrow")
        else:
            d = today + timedelta(days=2)
        take(m)
    if d is None and (m := RE_WEEKDAY.search(low)):
        target = WEEKDAYS[m.group(2)]
        ahead = (target - today.weekday()) % 7
        if ahead == 0:
            ahead = 7  # "friday" said on a Friday means next week
        d = today + timedelta(days=ahead)
        take(m)

    # ---------- part of day ----------
    if t is None and (m := RE_PART.search(low)):
        t = PART_OF_DAY[m.group(1)]
        take(m)
    elif m := RE_PART.search(low):
        take(m)  # e.g. "5pm shaam" - drop the extra word from the title

    if d is None:
        if t is None:
            raise ParseError("I couldn't find a date. Try: /add DBMS file due Friday 5pm")
        # only a time given: today if still ahead, else tomorrow
        d = today if datetime.combine(today, t, IST) > now else today + timedelta(days=1)

    if t is None:
        t = DEFAULT_TIME
        notes.append("no time given, so I used 11:59 PM")

    due = datetime.combine(d, t, IST)
    if due <= now:
        raise ParseError(f"That works out to {due:%a %d %b, %I:%M %p}, which is already past.")

    # ---------- title = text minus date/time words ----------
    keep = list(text)
    for s, e in spans:
        for i in range(s, e):
            keep[i] = " "
    words = [w for w in "".join(keep).split() if w.lower() not in FILLER]
    while words and words[-1].lower() in FILLER | {"next", "this"}:
        words.pop()
    title = " ".join(words).strip(" ,.-")
    if not title:
        raise ParseError("What is the deadline for? Try: /add DBMS file due Friday 5pm")
    return title, due, notes