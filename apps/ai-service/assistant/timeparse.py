"""Time phrases in a question, resolved to a UTC range against a fixed "now" (as_of) in the user's
timezone (the new pipeline, R3).

Every function takes as_of: the current time in the live service, T_eval in the evaluation. Nothing
here reads the clock, and the tools never use the database's NOW(), so a question means the same
thing on every run.

The text must already be normalised by assistant/router.py (lower case, Roman Urdu words mapped to
English), so this module only knows English phrases. Conventions, chosen so an answer is easy to
check and stated in the answer itself:
- a day runs from local midnight to the next; a range never ends after as_of;
- morning 00:00-12:00 (as eval_rag/regression.py), afternoon 12:00-17:00, evening 17:00-21:00,
  night 21:00-24:00; "last night" is 21:00 yesterday to 06:00 today;
- "last week" and "last month" are the previous calendar week (Monday to Monday) and month;
  "past week", "last 7 days" and "in the last week" are the 7 days before as_of;
- a clock time without am/pm from 1 to 6 means the afternoon ("after 5" is 17:00), 7 to 12 as written;
- "around 4:50 pm" is 15 minutes either side.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

DEFAULT_TIMEZONE = "Asia/Karachi"
AROUND_MINUTES = 15

PARTS_OF_DAY = {"morning": (0, 12), "afternoon": (12, 17), "evening": (17, 21), "night": (21, 24)}
MONTHS = {name: n for n, name in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}
MONTHS.update({name[:3]: n for name, n in list(MONTHS.items())})
MONTHS["sept"] = 9
WEEKDAYS = {name: n for n, name in enumerate(
    ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"])}
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
                "forty": 40, "fifty": 50, "sixty": 60}
UNITS = {"minute": timedelta(minutes=1), "min": timedelta(minutes=1), "hour": timedelta(hours=1),
         "hr": timedelta(hours=1), "day": timedelta(days=1), "week": timedelta(weeks=1)}

_NUM = r"(\d{1,3}|" + "|".join(NUMBER_WORDS) + r")"
_CLOCK = r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?"
_MONTH = r"(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")"

_RE_ISO_DATE = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
_RE_DAY_MONTH = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH + r"\b(?:\s+(20\d\d))?")
_RE_MONTH_DAY = re.compile(r"\b" + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(20\d\d))?")
_RE_IN_MONTH = re.compile(r"\b(?:in|during|of|for)\s+" + _MONTH + r"\b(?:\s+(20\d\d))?")
_RE_WEEKDAY = re.compile(r"\b(?:on|last|this)?\s*(" + "|".join(WEEKDAYS) + r")\b")
_RE_BETWEEN = re.compile(r"\b(?:between|from)\s+" + _CLOCK + r"\s+(?:and|to|till|until|-)\s+" + _CLOCK)
_RE_AFTER = re.compile(r"\b(?:after|since|from)\s+" + _CLOCK + r"(?!\s*(?:minute|min|hour|hr|day|week|month))")
_RE_BEFORE = re.compile(r"\b(?:before|until|till|by)\s+" + _CLOCK + r"(?!\s*(?:minute|min|hour|hr|day|week|month))")
_RE_AROUND = re.compile(r"\b(?:around|about|at|near)\s+" + _CLOCK)
_RE_RELATIVE = re.compile(r"\b(?:last|past|previous|within(?: the)? last|in the (?:last|past)|over the (?:last|past))"
                          r"\s+(?:" + _NUM + r"\s+)?(minute|min|hour|hr|day|week)s?\b")
_RE_FUTURE = re.compile(r"\b(tomorrow|next (?:week|month|hour|day|year)|will(?! you\b)|going to|forecast|predict\w*)\b")
_RE_NOW = re.compile(r"\b(right now|now|currently|current|at the moment|at present|presently|at this moment)\b")
_RE_ALL_TIME = re.compile(r"\b(ever|in total|all time|all-time|so far|till date|to date|since the beginning)\b")


class TimeError(ValueError):
    """An unknown timezone name."""


@dataclass(frozen=True)
class TimeRange:
    """kind: "period" (start-end), "now" (start = end = as_of), "all_time" (no start), or
    "future" (the question asks about a time after as_of: nothing is recorded there yet)."""

    start: datetime | None  # aware UTC; None for all_time
    end: datetime  # aware UTC
    kind: str
    phrase: str
    tz: str

    @property
    def empty(self) -> bool:
        return self.kind == "period" and self.start is not None and self.start >= self.end

    def naive_utc(self) -> tuple[datetime | None, datetime]:
        """As the database columns hold time: UTC without a timezone."""
        strip = lambda dt: None if dt is None else dt.astimezone(timezone.utc).replace(tzinfo=None)
        return strip(self.start), strip(self.end)

    def label(self) -> str:
        """The range as the answer states it, in local time: '2026-12-14 00:00-16:12 PKT'."""
        zone = ZoneInfo(self.tz)
        end = self.end.astimezone(zone)
        if self.kind == "now":
            return f"now ({end.strftime('%Y-%m-%d %H:%M %Z')})"
        if self.kind == "all_time" or self.start is None:
            return f"all records up to {end.strftime('%Y-%m-%d %H:%M %Z')}"
        start = self.start.astimezone(zone)
        if start.date() == end.date():
            return f"{start.strftime('%Y-%m-%d %H:%M')}-{end.strftime('%H:%M %Z')}"
        if end.time() == time(0) and end.date() == start.date() + timedelta(days=1):
            return f"{start.strftime('%Y-%m-%d %H:%M')}-24:00 {end.strftime('%Z')}"
        return f"{start.strftime('%Y-%m-%d %H:%M')} to {end.strftime('%Y-%m-%d %H:%M %Z')}"


def zone(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or DEFAULT_TIMEZONE)
    except (KeyError, ValueError) as err:  # ZoneInfoNotFoundError is a KeyError
        raise TimeError(f"unknown timezone {tz_name!r}") from err


def resolve(text: str, as_of: datetime, tz_name: str | None = None) -> TimeRange | None:
    """The time range a normalised question asks about, or None if it names no time."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    tz = zone(tz_name)
    name = tz_name or DEFAULT_TIMEZONE
    now_local = as_of.astimezone(tz)
    text = " ".join(text.lower().split())

    def local(day: date, hour: int = 0, minute: int = 0) -> datetime:
        if hour >= 24:
            return datetime.combine(day + timedelta(days=1), time(0), tz)
        return datetime.combine(day, time(hour, minute), tz)

    def period(start: datetime, end: datetime, phrase: str) -> TimeRange:
        start_utc, end_utc = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        if start_utc > as_of:
            return TimeRange(start_utc, end_utc, "future", phrase, name)
        return TimeRange(start_utc, min(end_utc, as_of.astimezone(timezone.utc)), "period", phrase, name)

    future = _RE_FUTURE.search(text)
    if future:
        start = local(now_local.date() + timedelta(days=1)) if future.group(1) == "tomorrow" else as_of
        return TimeRange(start.astimezone(timezone.utc), start.astimezone(timezone.utc) + timedelta(days=1),
                         "future", future.group(1), name)

    day, day_phrase = _anchor_day(text, now_local)
    joined = lambda *parts: " ".join(p for p in parts if p)

    clock = _clock_range(text, day or now_local.date(), local)
    if clock:
        start, end, phrase = clock
        return period(start, end, joined(day_phrase, phrase))

    m = re.search(r"\b(?:(this|yesterday|last)\s+)?(morning|afternoon|evening|night)\b|\btonight\b", text)
    if m:
        word = m.group(0)
        if word == "last night":
            return period(local(now_local.date() - timedelta(days=1), 21), local(now_local.date(), 6), word)
        which = "night" if word == "tonight" else m.group(2)
        base = now_local.date() - timedelta(days=1) if m.group(1) == "yesterday" else (day or now_local.date())
        lo, hi = PARTS_OF_DAY[which]
        phrase = word if m.group(1) or day_phrase in ("", "today") else joined(day_phrase, word)
        return period(local(base, lo), local(base, hi), phrase)

    if day is not None:
        if re.search(r"\bsince\s+" + re.escape(day_phrase.split()[-1]) + r"\b", text):
            return period(local(day), as_of, "since " + day_phrase)
        return period(local(day), local(day + timedelta(days=1)), day_phrase)

    span = _calendar_span(text, now_local, local)
    if span:
        return period(*span)

    relative = _RE_RELATIVE.search(text)
    if relative:
        count = relative.group(1)
        n = 1 if count is None else (int(count) if count.isdigit() else NUMBER_WORDS[count])
        unit = UNITS[relative.group(2)]
        return period(as_of - n * unit, as_of, relative.group(0))

    if _RE_NOW.search(text):
        at = as_of.astimezone(timezone.utc)
        return TimeRange(at, at, "now", _RE_NOW.search(text).group(1), name)
    if _RE_ALL_TIME.search(text):
        return TimeRange(None, as_of.astimezone(timezone.utc), "all_time", _RE_ALL_TIME.search(text).group(1), name)
    return None


def _anchor_day(text: str, now_local: datetime) -> tuple[date | None, str]:
    """A single named day: a date, a weekday, today, yesterday, the day before yesterday."""
    today = now_local.date()
    m = _RE_ISO_DATE.search(text)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3))), m.group(0)
    for regex, order in ((_RE_DAY_MONTH, "dm"), (_RE_MONTH_DAY, "md")):
        m = regex.search(text)
        if m:
            d, mon = (m.group(1), m.group(2)) if order == "dm" else (m.group(2), m.group(1))
            year = int(m.group(3)) if m.group(3) else None
            found = _past_date(today, MONTHS[mon], int(d), year)
            if found:
                return found, m.group(0)
    if re.search(r"\bday before yesterday\b", text):
        return today - timedelta(days=2), "the day before yesterday"
    if re.search(r"\byesterday\b", text) and not re.search(r"\byesterday (morning|afternoon|evening|night)\b", text):
        return today - timedelta(days=1), "yesterday"
    if re.search(r"\b(today|todays|today's|tonight)\b", text):
        return today, "today"
    m = _RE_WEEKDAY.search(text)
    if m:
        back = (today.weekday() - WEEKDAYS[m.group(1)]) % 7
        if back == 0 and m.group(0).strip().startswith("last"):
            back = 7
        return today - timedelta(days=back), m.group(0).strip()
    return None, ""


def _calendar_span(text: str, now_local: datetime, local):
    today = now_local.date()
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    if re.search(r"\b(this week|current week)\b", text):
        return local(monday), now_local, "this week"
    if re.search(r"\b(past|in the last|over the last|within the last) week\b", text):
        return now_local - timedelta(days=7), now_local, "the past 7 days"
    if re.search(r"\b(last|previous) week\b", text):
        return local(monday - timedelta(days=7)), local(monday), "last week"
    if re.search(r"\b(this month|current month)\b", text):
        return local(first), now_local, "this month"
    if re.search(r"\b(last|previous) month\b", text):
        prev = (first - timedelta(days=1)).replace(day=1)
        return local(prev), local(first), "last month"
    if re.search(r"\b(this year)\b", text):
        return local(today.replace(month=1, day=1)), now_local, "this year"
    m = _RE_IN_MONTH.search(text)
    if m:
        month = MONTHS[m.group(1)]
        year = int(m.group(2)) if m.group(2) else (today.year if month <= today.month else today.year - 1)
        start = date(year, month, 1)
        end = date(year + (month == 12), month % 12 + 1, 1)
        return local(start), local(end), m.group(0)
    return None


def _clock_range(text: str, day: date, local):
    """(start, end, phrase) for between/after/before/around a clock time on the given day."""
    m = _RE_BETWEEN.search(text)
    if m:
        h2, m2, mer2 = _hour(m.group(4), m.group(6)), int(m.group(5) or 0), m.group(6)
        h1 = _hour(m.group(1), m.group(3) or mer2)
        return local(day, h1, int(m.group(2) or 0)), local(day, h2, m2), m.group(0)
    m = _RE_AFTER.search(text)
    if m and _is_clock(m, text):
        return local(day, _hour(m.group(1), m.group(3)), int(m.group(2) or 0)), local(day, 24), m.group(0)
    m = _RE_BEFORE.search(text)
    if m and _is_clock(m, text):
        return local(day), local(day, _hour(m.group(1), m.group(3)), int(m.group(2) or 0)), m.group(0)
    m = _RE_AROUND.search(text)
    if m and _is_clock(m, text):
        at = local(day, _hour(m.group(1), m.group(3)), int(m.group(2) or 0))
        return at - timedelta(minutes=AROUND_MINUTES), at + timedelta(minutes=AROUND_MINUTES), m.group(0)
    return None


# What may follow a bare hour ("after 5") for it to be a clock time, so that "after 3 failed
# attempts" or "at 2 servers" is not read as a time.
_BARE_HOUR_FOLLOWERS = re.compile(r"\s*($|[?.,!;]|o'?clock\b|today\b|yesterday\b|tonight\b|on\b|in the\b|pkt\b|utc\b|and\b)")


def _is_clock(m: re.Match, text: str) -> bool:
    """A real clock time: an hour 0-23 with minutes 0-59, and a bare hour only where a time fits."""
    hour, minute, meridiem = int(m.group(1)), m.group(2), m.group(3)
    if hour > 23 or (minute is not None and int(minute) > 59) or (meridiem and not 1 <= hour <= 12):
        return False
    if re.match(r"[.:]?\d", text[m.end():]) or re.search(r"\d[.:]$", text[:m.start(1)]):
        return False  # part of an IP address or a longer number, e.g. "from 10.20.1.5"
    return bool(meridiem or minute) or bool(_BARE_HOUR_FOLLOWERS.match(text, m.end()))


def _hour(hour: str, meridiem: str | None) -> int:
    h = int(hour)
    meridiem = (meridiem or "").replace(".", "")
    if meridiem == "pm":
        return h if h == 12 else h + 12
    if meridiem == "am":
        return 0 if h == 12 else h
    return h + 12 if 1 <= h <= 6 else h


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _past_date(today: date, month: int, day: int, year: int | None) -> date | None:
    """The date with that month and day: in the given year, or the latest one not after today."""
    if year:
        return _safe_date(year, month, day)
    found = _safe_date(today.year, month, day)
    if found and found > today:
        found = _safe_date(today.year - 1, month, day)
    return found
