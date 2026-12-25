"""Free daily prices for US-listed stocks and ETFs, cached locally as CSV.

Source: Yahoo Finance through the `yfinance` package. It needs no account and no key.
Only US-listed tickers are accepted (no `.TO`, `.V` or other exchange suffixes),
because that is all a Canadian resident could trade through a broker API anyway.

Each symbol is cached as ``<cache_dir>/<SYMBOL>.csv`` with these columns:

    Open, High, Low, Close   split-adjusted prices as traded
    AdjClose                 Close adjusted for splits and dividends (total return)
    Volume, Dividends        dividends per share, on the ex-dividend date
"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from typing import Callable, Iterable
from uuid import uuid4
from zoneinfo import ZoneInfo

import pandas as pd

log = logging.getLogger(__name__)

COLUMNS = ["Open", "High", "Low", "Close", "AdjClose", "Volume", "Dividends"]
NEW_YORK = ZoneInfo("America/New_York")
# A daily bar is final once the US market has closed (16:00 New York) plus a margin.
MARKET_FINAL = dtime(16, 30)

_SYMBOL_RE = re.compile(r"^[A-Z]{1,5}(-[A-Z])?$")

Fetcher = Callable[[str], pd.DataFrame]


def default_cache_dir() -> Path:
    env = os.environ.get("PAPER_TRADER_CACHE")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "data" / "cache"


def validate_symbol(symbol: str) -> str:
    """Return the symbol upper-cased, or raise if it is not a plain US ticker."""
    sym = symbol.strip().upper()
    if not _SYMBOL_RE.match(sym):
        raise ValueError(
            f"{symbol!r} is not a plain US-listed ticker. This tool only uses US-listed "
            "stocks and ETFs (for example SPY, AGG, BRK-B); exchange suffixes such as .TO are refused."
        )
    return sym


def fetch_yahoo(symbol: str) -> pd.DataFrame:
    """Download the full daily history of one symbol from Yahoo Finance (no key needed)."""
    import yfinance as yf  # imported lazily so tests never touch the network

    raw = yf.Ticker(symbol).history(period="max", interval="1d", auto_adjust=False, actions=True)
    if raw is None or raw.empty:
        raise RuntimeError(f"No price data returned for {symbol}")
    df = raw.rename(columns={"Adj Close": "AdjClose"})
    df.index = pd.DatetimeIndex(df.index).tz_localize(None).normalize()
    df.index.name = "Date"
    return df[COLUMNS]


def drop_unfinished_bar(df: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Drop today's bar while the US market is still open; its 'close' is not final yet."""
    now = (now or datetime.now(NEW_YORK)).astimezone(NEW_YORK)
    today = pd.Timestamp(now.date())
    if now.time() < MARKET_FINAL:
        return df[df.index < today]
    return df[df.index <= today]


def latest_close_moment(now: datetime | None = None) -> datetime:
    """The most recent weekday 16:30 New York time at or before ``now`` (holidays ignored)."""
    now = (now or datetime.now(NEW_YORK)).astimezone(NEW_YORK)
    moment = now.replace(hour=MARKET_FINAL.hour, minute=MARKET_FINAL.minute, second=0, microsecond=0)
    if now < moment:
        moment -= timedelta(days=1)
    while moment.weekday() >= 5:
        moment -= timedelta(days=1)
    return moment


def _cache_path(symbol: str, cache_dir: Path) -> Path:
    return cache_dir / f"{symbol}.csv"


def save_whole(path: Path, write: Callable[[Path], object]) -> None:
    """Save a file by writing another one and renaming it: a write cut off halfway leaves the old file whole.

    Each save writes to a name of its own, because two commands may save the same symbol at the same moment.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        write(tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _read_cache(path: Path, now: datetime | None) -> pd.DataFrame:
    df = pd.read_csv(path, index_col="Date", parse_dates=["Date"])
    return drop_unfinished_bar(df[COLUMNS], now)


def load_history(
    symbol: str,
    cache_dir: Path | None = None,
    refresh: bool | str = "auto",
    max_age_hours: float = 12.0,
    fetcher: Fetcher = fetch_yahoo,
    now: datetime | None = None,
    fallback: bool = True,
) -> pd.DataFrame:
    """Return one symbol's daily history, from the local cache when it is fresh enough.

    refresh: True re-downloads, False never downloads (cache must exist), and
    "auto" re-downloads when the cache was written before the latest market close,
    or is older than ``max_age_hours``.

    A failed download falls back to the cached prices, however old, with a warning that
    gives their last date. It is raised when nothing is cached or ``fallback`` is False.
    """
    sym = validate_symbol(symbol)
    cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
    path = _cache_path(sym, cache_dir)

    stale = True
    if path.exists():
        mtime = path.stat().st_mtime
        age_hours = (time.time() - mtime) / 3600
        stale = age_hours > max_age_hours or mtime < latest_close_moment(now).timestamp()

    if refresh is True or (refresh == "auto" and (stale or not path.exists())):
        try:
            fresh = fetcher(sym)
        except Exception as exc:  # a rate limit, a network error, no data: all mean "nothing new this time"
            cached = _read_cache(path, now) if fallback and path.exists() else None
            if cached is None or cached.empty:
                raise
            log.warning("Using the cached daily prices for %s, up to %s: %s: %s",
                        sym, cached.index[-1].date(), type(exc).__name__, exc)
            return cached
        df = drop_unfinished_bar(fresh, now)
        save_whole(path, lambda tmp: df.to_csv(tmp, float_format="%.6f"))
        return df

    if not path.exists():
        raise FileNotFoundError(f"No cached prices for {sym} in {cache_dir}; run `paper-trader fetch {sym}`")
    return _read_cache(path, now)


@dataclass
class Prices:
    """Aligned daily prices for several symbols (rows are trading days, columns symbols).

    open / close are what fills and valuations use. signal_close is always the
    total-return close, so strategies see the same signals in backtest and paper mode.
    dividends is cash paid per share on the ex-date (all zero in adjusted mode, where
    dividends are already folded into the prices).
    """

    open: pd.DataFrame
    close: pd.DataFrame
    signal_close: pd.DataFrame
    dividends: pd.DataFrame
    adjusted: bool
    #: decisions the engine has already checked for look-ahead on these prices, as hashes
    checked: set[int] = field(default_factory=set, init=False, repr=False, compare=False)

    @property
    def index(self) -> pd.DatetimeIndex:
        return self.close.index

    @property
    def symbols(self) -> list[str]:
        return list(self.close.columns)

    @classmethod
    def from_histories(cls, histories: dict[str, pd.DataFrame], adjusted: bool = True) -> "Prices":
        """Build aligned frames.

        adjusted=True (backtests): prices include reinvested dividends, the usual
        total-return convention, applied the same way to every strategy and the benchmark.
        adjusted=False (paper mode): prices as traded, with dividends credited as cash.
        """
        idx = sorted(set().union(*(h.index for h in histories.values())))
        index = pd.DatetimeIndex(idx, name="Date")
        frames: dict[str, dict[str, pd.Series]] = {"open": {}, "close": {}, "signal": {}, "div": {}}
        for sym, h in histories.items():
            h = h.reindex(index)
            factor = h["AdjClose"] / h["Close"]
            if adjusted:
                frames["open"][sym] = h["Open"] * factor
                frames["close"][sym] = h["AdjClose"]
                frames["div"][sym] = pd.Series(0.0, index=index)
            else:
                frames["open"][sym] = h["Open"]
                frames["close"][sym] = h["Close"]
                frames["div"][sym] = h["Dividends"].fillna(0.0)
            frames["signal"][sym] = h["AdjClose"]
        return cls(
            open=pd.DataFrame(frames["open"]),
            close=pd.DataFrame(frames["close"]),
            signal_close=pd.DataFrame(frames["signal"]),
            dividends=pd.DataFrame(frames["div"]),
            adjusted=adjusted,
        )


def load_prices(
    symbols: Iterable[str],
    adjusted: bool = True,
    cache_dir: Path | None = None,
    refresh: bool | str = "auto",
    fetcher: Fetcher = fetch_yahoo,
    fallback: bool = True,
) -> Prices:
    """Several symbols' daily prices, aligned by day.

    When a download fails and an older cache stands in, every symbol stops where that cache
    stops. A later day would have no price for the failed symbol: a strategy would read that
    as a signal, and the paper ledger, which never goes back to a day, would trade on it.
    """
    syms = sorted({validate_symbol(s) for s in symbols})
    failed: list[str] = []

    def noted(sym: str) -> pd.DataFrame:
        try:
            return fetcher(sym)
        except Exception:
            failed.append(sym)
            raise

    histories = {s: load_history(s, cache_dir=cache_dir, refresh=refresh, fetcher=noted, fallback=fallback)
                 for s in syms}
    if failed:
        end = min(histories[s].index[-1] for s in failed)
        histories = {s: h.loc[:end] for s, h in histories.items()}
    return Prices.from_histories(histories, adjusted=adjusted)
