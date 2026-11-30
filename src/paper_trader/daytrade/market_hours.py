"""US stock market hours: the regular session, NYSE holidays and the 1 p.m. early closes.

All times are New York time. The rules below are the NYSE's published ones. Closures
announced at short notice (a national day of mourning, for example) can't be
predicted: past ones are listed in SPECIAL_CLOSURES, and on a new one Yahoo returns
no bars and the bot simply finds nothing. The calendar was checked against every SPY
session Yahoo has (see tests/test_daytrade_accuracy.py and reports/daytrade-backtest.md).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import lru_cache

from ..data import NEW_YORK

OPEN = time(9, 30)
CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)

#: Full-day closures outside the yearly rules, since 2001.
SPECIAL_CLOSURES: dict[date, str] = {
    date(2001, 9, 11): "September 11 attacks",
    date(2001, 9, 12): "September 11 attacks",
    date(2001, 9, 13): "September 11 attacks",
    date(2001, 9, 14): "September 11 attacks",
    date(2004, 6, 11): "National Day of Mourning (Ronald Reagan)",
    date(2007, 1, 2): "National Day of Mourning (Gerald Ford)",
    date(2012, 10, 29): "Hurricane Sandy",
    date(2012, 10, 30): "Hurricane Sandy",
    date(2018, 12, 5): "National Day of Mourning (George H. W. Bush)",
    date(2025, 1, 9): "National Day of Mourning (Jimmy Carter)",
}


def _easter(year: int) -> date:
    """Western Easter Sunday (the anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(d: date) -> date:
    """Saturday holidays move to Friday, Sunday ones to Monday."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=64)
def holidays(year: int) -> dict[date, str]:
    """NYSE full-day closures in ``year``."""
    out: dict[date, str] = {}
    new_year = date(year, 1, 1)
    # A Saturday New Year's Day is not made up on the Friday before (that is the old year's Dec 31).
    if new_year.weekday() != 5:
        out[_observed(new_year)] = "New Year's Day"
    out[_nth_weekday(year, 1, 0, 3)] = "Martin Luther King Jr. Day"
    out[_nth_weekday(year, 2, 0, 3)] = "Washington's Birthday"
    out[_easter(year) - timedelta(days=2)] = "Good Friday"
    out[_last_weekday(year, 5, 0)] = "Memorial Day"
    if year >= 2022:
        out[_observed(date(year, 6, 19))] = "Juneteenth"
    out[_observed(date(year, 7, 4))] = "Independence Day"
    out[_nth_weekday(year, 9, 0, 1)] = "Labor Day"
    out[_nth_weekday(year, 11, 3, 4)] = "Thanksgiving Day"
    out[_observed(date(year, 12, 25))] = "Christmas Day"
    out.update({d: name for d, name in SPECIAL_CLOSURES.items() if d.year == year})
    return out


@lru_cache(maxsize=64)
def early_closes(year: int) -> frozenset[date]:
    """Days the market closes at 1 p.m.: July 3, the day after Thanksgiving, Christmas Eve.

    July 3 and December 24 are early closes only when they fall Monday to Thursday;
    on a Friday they are the observed holiday or a normal day.
    """
    days = {_nth_weekday(year, 11, 3, 4) + timedelta(days=1)}
    for d in (date(year, 7, 3), date(year, 12, 24)):
        if d.weekday() <= 3:
            days.add(d)
    return frozenset(days)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def session_open(d: date) -> datetime:
    return datetime.combine(d, OPEN, tzinfo=NEW_YORK)


def session_close(d: date) -> datetime:
    return datetime.combine(d, EARLY_CLOSE if d in early_closes(d.year) else CLOSE, tzinfo=NEW_YORK)


def market_is_open(now: datetime) -> bool:
    now = now.astimezone(NEW_YORK)
    d = now.date()
    return is_trading_day(d) and session_open(d) <= now < session_close(d)


def previous_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def next_trading_day(d: date) -> date:
    d += timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def latest_session_close(now: datetime) -> datetime:
    """The close of the most recent session that has ended at or before ``now``."""
    now = now.astimezone(NEW_YORK)
    d = now.date()
    if is_trading_day(d) and now >= session_close(d):
        return session_close(d)
    return session_close(previous_trading_day(d))


def status_line(now: datetime) -> str:
    """One line saying whether the market is open, and why not when it isn't."""
    now = now.astimezone(NEW_YORK)
    d = now.date()
    if d.weekday() >= 5:
        return f"Market closed: {d:%A}."
    if d in holidays(d.year):
        return f"Market closed: {holidays(d.year)[d]}."
    if now < session_open(d):
        return f"Market not open yet: it opens at 9:30 New York time ({session_open(d):%H:%M %Z})."
    if now >= session_close(d):
        early = " (early close)" if d in early_closes(d.year) else ""
        return f"Market closed for the day at {session_close(d):%H:%M} New York time{early}."
    return f"Market open until {session_close(d):%H:%M} New York time."
