"""Synthetic intraday bars for the day-trade tests. Nothing here touches the network."""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from paper_trader.data import NEW_YORK
from paper_trader.daytrade import market_hours


def session_bars(day: date, rows: list[tuple[float, float, float, float]], minutes: int = 30) -> pd.DataFrame:
    """Bars from 9:30 on ``day``, one (open, high, low, close) tuple per bar."""
    start = pd.Timestamp(market_hours.session_open(day))
    idx = pd.DatetimeIndex([start + pd.Timedelta(minutes=minutes * k) for k in range(len(rows))], name="Time")
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx)
    df["Volume"] = 1_000_000
    return df


def flat_day(day: date, price: float = 10.0, n: int = 13, minutes: int = 30) -> pd.DataFrame:
    return session_bars(day, [(price, price + 0.05, price - 0.05, price)] * n, minutes)


def breakout_day(day: date, signal_bar: int = 1, after: list[tuple[float, float, float, float]] | None = None,
                 n: int = 13) -> pd.DataFrame:
    """Opening range 9.90-10.10 (bar 0), a close of 10.20 on ``signal_bar``, then ``after`` bars.

    Bars between the range and the signal stay inside the range. Remaining bars after
    ``after`` are quiet at 10.20, inside stop 9.90 and target well above.
    """
    rows = [(10.0, 10.10, 9.90, 10.0)]
    rows += [(10.0, 10.05, 9.95, 10.0)] * (signal_bar - 1)
    rows.append((10.0, 10.25, 9.98, 10.20))
    rows += after or []
    while len(rows) < n:
        rows.append((10.20, 10.25, 10.15, 10.20))
    return session_bars(day, rows[:n])


def ny(y, m, d, hh, mm) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=NEW_YORK)
