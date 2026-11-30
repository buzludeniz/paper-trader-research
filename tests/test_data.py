import os
from datetime import datetime

import pandas as pd
import pytest

from paper_trader.data import (
    NEW_YORK,
    Prices,
    drop_unfinished_bar,
    latest_close_moment,
    load_history,
    validate_symbol,
)

from .conftest import history


@pytest.mark.parametrize("sym", ["SPY", "agg", "BRK-B", " qqq "])
def test_accepts_us_tickers(sym):
    assert validate_symbol(sym) == sym.strip().upper()


@pytest.mark.parametrize("sym", ["SHOP.TO", "XIU.TO", "^GSPC", "", "TOOLONGX", "BTC-USD"])
def test_refuses_non_us_or_odd_tickers(sym):
    with pytest.raises(ValueError):
        validate_symbol(sym)


def test_cache_is_used_until_refresh(tmp_path):
    calls = []

    def fake_fetch(sym):
        calls.append(sym)
        return history([100, 101, 102])

    first = load_history("SPY", cache_dir=tmp_path, fetcher=fake_fetch)
    again = load_history("SPY", cache_dir=tmp_path, fetcher=fake_fetch)
    assert calls == ["SPY"]
    assert (tmp_path / "SPY.csv").exists()
    pd.testing.assert_frame_equal(first, again, check_freq=False)

    load_history("SPY", cache_dir=tmp_path, fetcher=fake_fetch, refresh=True)
    assert calls == ["SPY", "SPY"]


def test_offline_without_cache_fails(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_history("SPY", cache_dir=tmp_path, refresh=False)


def test_unfinished_bar_is_dropped_while_market_open():
    df = history([1, 2, 3], start="2026-11-26")  # Thu, Fri, Mon 30 Nov
    during = datetime(2026, 11, 30, 15, 0, tzinfo=NEW_YORK)
    after = datetime(2026, 11, 30, 17, 0, tzinfo=NEW_YORK)
    assert drop_unfinished_bar(df, during).index[-1] == pd.Timestamp("2026-11-27")
    assert drop_unfinished_bar(df, after).index[-1] == pd.Timestamp("2026-11-30")


def test_latest_close_moment():
    mon_afternoon = datetime(2026, 11, 30, 15, 0, tzinfo=NEW_YORK)
    mon_evening = datetime(2026, 11, 30, 18, 0, tzinfo=NEW_YORK)
    sunday = datetime(2026, 11, 29, 12, 0, tzinfo=NEW_YORK)
    assert latest_close_moment(mon_afternoon) == datetime(2026, 11, 27, 16, 30, tzinfo=NEW_YORK)
    assert latest_close_moment(mon_evening) == datetime(2026, 11, 30, 16, 30, tzinfo=NEW_YORK)
    assert latest_close_moment(sunday) == datetime(2026, 11, 27, 16, 30, tzinfo=NEW_YORK)


def test_cache_written_before_the_close_is_refreshed_after_it(tmp_path):
    calls = []

    def fake_fetch(sym):
        calls.append(sym)
        return history([100, 101, 102])

    load_history("SPY", cache_dir=tmp_path, fetcher=fake_fetch)
    path = tmp_path / "SPY.csv"
    written = datetime(2026, 11, 30, 15, 0, tzinfo=NEW_YORK).timestamp()
    os.utime(path, (written, written))
    load_history("SPY", cache_dir=tmp_path, fetcher=fake_fetch, max_age_hours=1e9,
                 now=datetime(2026, 11, 30, 15, 30, tzinfo=NEW_YORK))
    assert len(calls) == 1  # same session, market still open: cache is fine
    load_history("SPY", cache_dir=tmp_path, fetcher=fake_fetch, max_age_hours=1e9,
                 now=datetime(2026, 11, 30, 17, 0, tzinfo=NEW_YORK))
    assert len(calls) == 2  # the close has passed since the cache was written


def test_adjusted_and_raw_prices():
    h = history([100, 100, 99], dividends=[0, 0, 1.0], adj_factor=[0.99, 0.99, 1.0])
    h["Open"] = [100, 100, 99.5]
    adj = Prices.from_histories({"SPY": h}, adjusted=True)
    raw = Prices.from_histories({"SPY": h}, adjusted=False)
    assert adj.close["SPY"].tolist() == pytest.approx([99, 99, 99])
    assert adj.open["SPY"].iloc[0] == pytest.approx(99.0)
    assert adj.dividends["SPY"].sum() == 0
    assert raw.close["SPY"].tolist() == [100, 100, 99]
    assert raw.dividends["SPY"].tolist() == [0, 0, 1.0]
    # signals always use the total-return close, in both modes
    pd.testing.assert_frame_equal(adj.signal_close, raw.signal_close)
