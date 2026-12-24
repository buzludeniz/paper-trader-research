"""Intraday bars and headlines: the cache, unfinished bars, rate limits. No network."""

from datetime import date

import pandas as pd
import pytest

from paper_trader.daytrade import intraday
from paper_trader.daytrade.intraday import (
    DataUnavailable,
    closed_sessions,
    drop_unfinished,
    load_bars,
    load_many,
    load_news,
    load_news_many,
    stamp,
)

from .conftest import save_in_between
from .daytrade_helpers import flat_day, ny

DAY = date(2026, 11, 30)


def test_unfinished_and_out_of_hours_bars_are_dropped():
    bars = flat_day(DAY)
    pre = pd.DataFrame(bars.iloc[:1].to_numpy(), columns=bars.columns,
                       index=pd.DatetimeIndex([bars.index[0] - pd.Timedelta(minutes=30)], name="Time"))
    df = pd.concat([pre, bars])
    kept = drop_unfinished(df, 30, ny(2026, 11, 30, 10, 45))
    assert list(kept.index.strftime("%H:%M")) == ["09:30", "10:00"]  # 10:30 bar runs to 11:00
    assert len(drop_unfinished(df, 30, ny(2026, 11, 30, 17, 0))) == 13


def test_the_last_hourly_bar_ends_at_the_close():
    hourly = flat_day(DAY, n=7, minutes=60)  # 9:30 ... 15:30, the last one half an hour long
    assert len(drop_unfinished(hourly, 60, ny(2026, 11, 30, 16, 0))) == 7


def test_cache_merges_new_bars_with_old_ones(tmp_path):
    old_day, new_day = date(2026, 11, 27), DAY
    calls = []

    def fetch(sym, interval):
        calls.append((sym, interval))
        return flat_day(new_day) if len(calls) > 1 else flat_day(old_day, n=7)

    first = load_bars("F", "30m", tmp_path, now=ny(2026, 11, 27, 14, 0), fetcher=fetch)
    assert len(first) == 7
    again = load_bars("F", "30m", tmp_path, refresh="auto", now=ny(2026, 11, 27, 14, 5), fetcher=fetch)
    assert len(calls) == 1 and len(again) == 7  # fresh: no download
    later = load_bars("F", "30m", tmp_path, now=ny(2026, 11, 30, 16, 5), fetcher=fetch)
    assert len(calls) == 2
    assert len(later) == 7 + 13  # the old day survived although the new download lacks it
    assert later.index.tz is not None and str(later.index.tz) == "America/New_York"


@pytest.mark.parametrize("name, save", [
    ("intraday/F_30m.csv", lambda d, now: load_bars("F", "30m", d, True, now, lambda s, i: flat_day(DAY))),
    ("news/F.json", lambda d, now: load_news("F", d, now, lambda s: [_headline("A", "2026-11-30T13:00:00Z")])),
])
def test_two_commands_may_save_the_same_symbol_at_once(tmp_path, monkeypatch, name, save):
    now = ny(2026, 11, 30, 17, 0)
    save_in_between(monkeypatch, lambda: save(tmp_path, now))
    assert len(save(tmp_path, now))
    assert [f.relative_to(tmp_path).as_posix() for f in tmp_path.rglob("*.*")] == [name]


def test_offline_without_a_cache_fails(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_bars("F", "30m", tmp_path, refresh=False, now=ny(2026, 11, 30, 12, 0))


def test_rate_limit_waits_then_retries_and_never_hammers(tmp_path):
    waits, calls = [], []

    def fetch(sym, interval):
        calls.append(sym)
        if sym == "F" and calls.count("F") < 3:
            raise DataUnavailable("YFRateLimitError: Too Many Requests", rate_limited=True)
        if sym == "T":
            raise DataUnavailable("Yahoo returned no 30m bars for T")
        return flat_day(DAY)

    out = load_many(["F", "T", "SNAP"], "30m", tmp_path, now=ny(2026, 11, 30, 17, 0), fetcher=fetch,
                    pause=1.5, rate_limit_wait=60, retries=2, sleep=waits.append)
    assert set(out) == {"F", "SNAP"}  # T skipped, F got through on its third try
    assert calls == ["F", "F", "F", "T", "SNAP"]
    assert waits == [60, 120, 1.5, 1.5]


def test_rate_limit_gives_up_after_the_retries(tmp_path):
    waits = []

    def fetch(sym, interval):
        raise DataUnavailable("YFRateLimitError", rate_limited=True)

    assert load_many(["F"], "30m", tmp_path, fetcher=fetch, retries=1, sleep=waits.append) == {}
    assert waits == [60.0]
    with pytest.raises(DataUnavailable):  # a scheduled run stops rather than go on asking
        load_many(["F", "T"], "30m", tmp_path, fetcher=fetch, retries=1, sleep=waits.append, stop_on_rate_limit=True)
    assert waits == [60.0, 60.0]


def test_yahoo_errors_are_wrapped(monkeypatch):
    class YFRateLimitError(Exception):
        pass

    err = intraday._wrap("F", "30m bars", YFRateLimitError("Too Many Requests"))
    assert err.rate_limited and "F" in str(err)
    assert not intraday._wrap("F", "news", ValueError("x")).rate_limited


def test_news_is_cached_for_thirty_minutes(tmp_path):
    calls = []

    def fetch(sym):
        calls.append(sym)
        return [{"title": f"Headline {len(calls)}", "published": "2026-11-30T15:00:00Z", "provider": "Wire", "url": ""}]

    first = load_news("F", tmp_path, ny(2026, 11, 30, 10, 0), fetch)
    assert load_news("F", tmp_path, ny(2026, 11, 30, 10, 20), fetch) == first
    assert load_news("F", tmp_path, ny(2026, 11, 30, 10, 31), fetch)[0]["title"] == "Headline 2"
    assert load_news("F", tmp_path, ny(2026, 11, 30, 18, 0), fetch, offline=True)[0]["title"] == "Headline 2"
    assert load_news("T", tmp_path, ny(2026, 11, 30, 18, 0), fetch, offline=True) == []
    assert calls == ["F", "F"]


def _headline(title, published, url="", provider="Wire"):
    return {"title": title, "published": published, "provider": provider, "url": url}


def test_news_downloads_are_merged_so_old_headlines_stay(tmp_path):
    batches = [
        [_headline("B", "2026-11-30T14:00:00Z", "u/b"), _headline("A", "2026-11-30T13:00:00Z", "u/a")],
        [_headline("C", "2026-11-30T16:00:00Z", "u/c"), _headline("B again", "2026-11-30T14:00:00Z", "u/b"),
         _headline("No link", "2026-11-30T15:00:00Z")],
    ]
    fetch = lambda sym: batches.pop(0)  # noqa: E731
    load_news("F", tmp_path, ny(2026, 11, 30, 10, 0), fetch)
    items = load_news("F", tmp_path, ny(2026, 11, 30, 11, 0), fetch)
    assert [it["title"] for it in items] == ["C", "No link", "B again", "A"]  # newest first; A kept; B updated once
    assert load_news("F", tmp_path, ny(2026, 11, 30, 18, 0), fetch, offline=True) == items


def test_a_failed_news_download_leaves_the_cache_as_it_was(tmp_path):
    load_news("F", tmp_path, ny(2026, 11, 30, 10, 0), lambda s: [_headline("A", "2026-11-30T13:00:00Z", "u/a")])
    before = (tmp_path / "news" / "F.json").read_text()

    def fail(sym):
        raise DataUnavailable("news for F: ConnectionError")

    with pytest.raises(DataUnavailable):
        load_news("F", tmp_path, ny(2026, 11, 30, 11, 0), fail)
    assert (tmp_path / "news" / "F.json").read_text() == before


def test_news_rate_limit_waits_then_falls_back_to_the_cache(tmp_path):
    load_news("F", tmp_path, ny(2026, 11, 30, 9, 0), lambda s: [_headline("Old F", "2026-11-30T13:00:00Z", "u/f")])
    waits, calls = [], []

    def fetch(sym):
        calls.append(sym)
        if sym == "F":
            raise DataUnavailable("YFRateLimitError: Too Many Requests", rate_limited=True)
        return [_headline(f"{sym} news", "2026-11-30T15:00:00Z", f"u/{sym}")]

    out = load_news_many(["F", "T", "SNAP"], tmp_path, ny(2026, 11, 30, 17, 0), fetch,
                         pause=1.0, rate_limit_wait=60, retries=2, sleep=waits.append)
    assert calls == ["F", "F", "F", "T", "SNAP"]
    assert waits == [60, 120, 1.0, 1.0]
    assert [it["title"] for it in out["F"]] == ["Old F"] and out["SNAP"][0]["title"] == "SNAP news"


def test_offline_news_asks_nobody_and_never_waits(tmp_path):
    waits = []

    def fetch(sym):
        raise AssertionError("offline must not download")

    assert load_news_many(["F", "T"], tmp_path, fetcher=fetch, offline=True, sleep=waits.append) == {"F": [], "T": []}
    assert waits == []


def test_a_failed_download_keeps_the_cached_bars(tmp_path):
    load_bars("F", "30m", tmp_path, now=ny(2026, 11, 27, 14, 0), fetcher=lambda s, i: flat_day(date(2026, 11, 27), n=7))

    def fail(sym, interval):
        raise DataUnavailable("Yahoo returned no 30m bars for F")

    out = load_many(["F", "T"], "30m", tmp_path, now=ny(2026, 11, 30, 17, 0), fetcher=fail, pause=0)
    assert set(out) == {"F"} and len(out["F"]) == 7  # T has no cache and is skipped


def test_offline_skips_a_symbol_never_downloaded(tmp_path):
    assert load_many(["F"], "30m", tmp_path, refresh=False, now=ny(2026, 11, 30, 17, 0)) == {}


def test_only_closed_sessions_reach_a_backtest():
    bars = {"F": pd.concat([flat_day(date(2026, 11, 25)), flat_day(DAY, n=5)])}
    midday = closed_sessions(bars, ny(2026, 11, 30, 12, 0))["F"]
    assert sorted(set(midday.index.date)) == [date(2026, 11, 25)]
    after = closed_sessions(bars, ny(2026, 11, 30, 16, 0))["F"]
    assert sorted(set(after.index.date)) == [date(2026, 11, 25), DAY]


def test_the_stamp_names_the_newest_bar_and_who_is_behind():
    s = stamp({"F": flat_day(DAY), "T": flat_day(date(2026, 11, 25))}, 30)
    assert s["start"] == "2026-11-30T15:30:00-05:00" and s["end"] == "2026-11-30T16:00:00-05:00"
    assert s["shown"].startswith("Newest bar: Mon 30 Nov 2026, 15:30 to 16:00 New York time (the last bar")
    assert s["behind"] == {"T": "2026-11-25T15:30:00-05:00"} and "Behind: T (to 25 Nov)." in s["shown"]


def test_the_stamp_knows_an_early_close():
    friday = date(2026, 11, 27)  # the day after Thanksgiving: the market closes at 13:00
    s = stamp({"F": flat_day(friday, n=4, minutes=60)}, 60)  # 9:30, 10:30, 11:30, 12:30
    assert s["end"] == "2026-11-27T13:00:00-05:00" and "12:30 to 13:00" in s["shown"]
    assert "(the last bar of that session)" in s["shown"] and s["behind"] == {}
