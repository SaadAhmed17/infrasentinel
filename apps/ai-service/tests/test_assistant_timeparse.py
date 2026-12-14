"""Time phrases resolved against a fixed "now" (assistant/timeparse.py, R3).

as_of is Monday 2026-12-14 16:12 in Pakistan (11:12 UTC) unless a test says otherwise. Phrases are
general administrator language, not taken from any evaluation item.
"""

from datetime import datetime, timedelta, timezone

import pytest

from assistant.timeparse import TimeError, resolve

AS_OF = datetime(2026, 12, 14, 11, 12, tzinfo=timezone.utc)  # 16:12 PKT, a Monday
PK = "Asia/Karachi"


def pkt(day: int, hour: int = 0, minute: int = 0, month: int = 12, year: int = 2026) -> datetime:
    """A Pakistan local time (UTC+5, no daylight saving) as UTC."""
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc) - timedelta(hours=5)


@pytest.mark.parametrize("text, start, end", [
    ("what happened today?", pkt(14), AS_OF),
    ("any incidents yesterday", pkt(13), pkt(14)),
    ("show alerts from the day before yesterday", pkt(12), pkt(13)),
    ("what happened this morning on server 1", pkt(14), pkt(14, 12)),
    ("anything this afternoon", pkt(14, 12), AS_OF),
    ("yesterday afternoon", pkt(13, 12), pkt(13, 18)),
    ("yesterday evening", pkt(13, 18), pkt(13, 21)),
    ("what went wrong last night", pkt(13, 21), pkt(14, 6)),
    ("failed logins after 2 pm", pkt(14, 14), AS_OF),
    ("failed logins after 2 pm yesterday", pkt(13, 14), pkt(14)),
    ("cpu since 9:30 am", pkt(14, 9, 30), AS_OF),
    ("anything after 3 today", pkt(14, 15), AS_OF),  # a bare 1-6 means the afternoon
    ("before 10 am today", pkt(14), pkt(14, 10)),
    ("incidents between 1 pm and 3 pm", pkt(14, 13), pkt(14, 15)),
    ("incidents between 1 and 3 pm", pkt(14, 13), pkt(14, 15)),
    ("from 10:15 to 11:45 yesterday", pkt(13, 10, 15), pkt(13, 11, 45)),
    ("was there an alert around 2:40 pm", pkt(14, 14, 25), pkt(14, 14, 55)),
    ("in the last hour", AS_OF - timedelta(hours=1), AS_OF),
    ("last 30 minutes", AS_OF - timedelta(minutes=30), AS_OF),
    ("past 24 hours", AS_OF - timedelta(hours=24), AS_OF),
    ("over the last two days", AS_OF - timedelta(days=2), AS_OF),
    ("in the last 2 weeks", AS_OF - timedelta(weeks=2), AS_OF),
    ("past week", AS_OF - timedelta(days=7), AS_OF),
    ("this week", pkt(14), AS_OF),  # Monday
    ("last week", pkt(7), pkt(14)),  # the previous calendar week
    ("this month", pkt(1), AS_OF),
    ("last month", pkt(1, month=11), pkt(1)),
    ("the brute force in august", pkt(1, month=8), pkt(1, month=9)),
    ("incidents in march 2026", pkt(1, month=3), pkt(1, month=4)),
    ("on 13 december", pkt(13), pkt(14)),
    ("december 2nd", pkt(2), pkt(3)),
    ("on 2026-11-30", pkt(30, month=11), pkt(1)),
    ("on saturday", pkt(12), pkt(13)),
    ("last monday", pkt(7), pkt(8)),
    ("since yesterday", pkt(13), AS_OF),
])
def test_phrases_resolve_to_local_ranges_in_utc(text, start, end):
    r = resolve(text, AS_OF, PK)
    assert (r.kind, r.start, r.end) == ("period", start, end), r


@pytest.mark.parametrize("text, kind", [
    ("what is the cpu usage right now", "now"),
    ("which servers are currently offline", "now"),
    ("has this ip ever attacked us", "all_time"),
    ("how many incidents in total", "all_time"),
    ("what will the cpu be tomorrow", "future"),
    ("will server 2 crash next week", "future"),
    ("anything this evening", "future"),  # asked at 16:12, so the evening has not started
    ("failed logins after 5 pm", "future"),
])
def test_now_all_time_and_future(text, kind):
    assert resolve(text, AS_OF, PK).kind == kind


@pytest.mark.parametrize("text", [
    "which incidents are open",
    "after 3 failed attempts was the ip blocked",  # a count, not a time
    "activity from 10.20.1.5",  # an IP address, not 10:20
    "at 2 servers",
    "will you list the rules",  # a request, not a forecast
])
def test_text_without_a_time_gives_none(text):
    assert resolve(text, AS_OF, PK) is None


def test_a_range_never_ends_after_as_of_and_the_label_is_local():
    r = resolve("what happened today", AS_OF, PK)
    assert r.end == AS_OF and r.label() == "2026-12-14 00:00-16:12 PKT"
    assert resolve("yesterday", AS_OF, PK).label() == "2026-12-13 00:00-24:00 PKT"
    assert resolve("last week", AS_OF, PK).label() == "2026-12-07 00:00 to 2026-12-14 00:00 PKT"
    start, end = r.naive_utc()
    assert start == pkt(14).replace(tzinfo=None) and end == AS_OF.replace(tzinfo=None)
    assert start.tzinfo is None and end.tzinfo is None  # as the database's timestamp columns hold it


def test_the_default_timezone_is_pakistan_and_a_bad_name_is_refused():
    assert resolve("today", AS_OF).start == pkt(14)
    with pytest.raises(TimeError):
        resolve("today", AS_OF, "Mars/Olympus")
    with pytest.raises(ValueError):
        resolve("today", AS_OF.replace(tzinfo=None), PK)


def test_daylight_saving_days_have_their_real_length():
    london = "Europe/London"
    spring = datetime(2026, 3, 29, 12, 0, tzinfo=timezone.utc)  # 13:00 BST; clocks went forward at 01:00 UTC
    morning = resolve("this morning", spring, london)
    assert morning.start == datetime(2026, 3, 29, 0, 0, tzinfo=timezone.utc)
    assert morning.end == datetime(2026, 3, 29, 11, 0, tzinfo=timezone.utc)  # 12:00 BST: an 11-hour morning
    autumn = datetime(2026, 10, 26, 12, 0, tzinfo=timezone.utc)
    day = resolve("yesterday", autumn, london)  # Sunday 25 October: 25 hours long
    assert day.end - day.start == timedelta(hours=25)


def test_month_and_year_boundaries():
    new_year = datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)  # 2027-01-01 03:00 PKT, a Friday
    assert resolve("yesterday", new_year, PK).start == pkt(31)
    assert (resolve("last month", new_year, PK).start, resolve("last month", new_year, PK).end) == (
        pkt(1), pkt(1, month=1, year=2027))
    assert resolve("in august", new_year, PK).start == pkt(1, month=8)
    assert resolve("on 31 december", new_year, PK).start == pkt(31)
    assert resolve("this week", new_year, PK).start == pkt(28)  # Monday 2026-12-28
    assert resolve("this year", new_year, PK).start == pkt(1, month=1, year=2027)
