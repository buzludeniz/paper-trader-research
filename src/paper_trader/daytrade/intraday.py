"""Intraday bars and headlines from Yahoo Finance through yfinance, cached locally.

With data.py, this is the only module that touches the network, and only to read
public prices and headlines. No account, no key.

Yahoo's limits (checked 2026-11-30, yfinance 1.8.0): 30-minute bars go back 60 days,
60-minute bars 730 days. Bars are indexed by their start time in New York. The bar
still in progress is included, so every load drops bars that haven't finished.

Each symbol's bars are cached as ``<cache>/intraday/<SYMBOL>_<interval>.csv``. A new
download is merged into the cache rather than replacing it, so the history kept here
grows past Yahoo's 60-day window the longer the bot runs.
"""

from __future__ import annotations

import json
import logging
import os
import time as _time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from ..data import NEW_YORK, default_cache_dir, validate_symbol
from . import market_hours

log = logging.getLogger(__name__)

BAR_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]
#: interval -> (how far back Yahoo goes, minutes per bar)
INTERVALS = {"30m": ("60d", 30), "60m": ("730d", 60)}
NEWS_MAX_AGE = timedelta(minutes=30)


class DataUnavailable(RuntimeError):
    """Yahoo returned nothing, refused, or rate-limited us. The caller logs it and skips."""

    def __init__(self, message: str, rate_limited: bool = False):
        super().__init__(message)
        self.rate_limited = rate_limited


BarFetcher = Callable[[str, str], pd.DataFrame]
NewsFetcher = Callable[[str], list]


def _wrap(symbol: str, what: str, exc: Exception) -> DataUnavailable:
    limited = type(exc).__name__ == "YFRateLimitError"
    return DataUnavailable(f"{what} for {symbol}: {type(exc).__name__}: {exc}", rate_limited=limited)


def fetch_bars_yahoo(symbol: str, interval: str) -> pd.DataFrame:
    """Download all the intraday bars Yahoo has for one symbol (no key needed)."""
    import yfinance as yf  # imported lazily so tests never touch the network

    period = INTERVALS[interval][0]
    try:
        raw = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False, actions=False)
    except Exception as exc:  # YFRateLimitError, network errors: all mean "no data this time"
        raise _wrap(symbol, f"{interval} bars", exc) from exc
    if raw is None or raw.empty:
        raise DataUnavailable(f"Yahoo returned no {interval} bars for {symbol}")
    df = raw[BAR_COLUMNS].copy()
    df.index = pd.DatetimeIndex(df.index).tz_convert(NEW_YORK)
    df.index.name = "Time"
    return df


def fetch_news_yahoo(symbol: str) -> list[dict]:
    """Recent headlines for one symbol: title, published time, provider and link."""
    import yfinance as yf

    try:
        raw = yf.Ticker(symbol).news
    except Exception as exc:
        raise _wrap(symbol, "news", exc) from exc
    items = []
    for item in raw or []:
        content = item.get("content") or {}
        title = content.get("title")
        if not title:
            continue
        items.append(
            {
                "title": title.strip(),
                "published": content.get("pubDate") or "",
                "provider": (content.get("provider") or {}).get("displayName") or "",
                "url": (content.get("canonicalUrl") or {}).get("url") or "",
            }
        )
    items.sort(key=lambda it: it["published"], reverse=True)
    return items


def bar_end(start: pd.Timestamp, minutes: int) -> pd.Timestamp:
    """When a bar finishes: its start plus its length, but never after the session close."""
    close = pd.Timestamp(market_hours.session_close(start.date()))
    return min(start + pd.Timedelta(minutes=minutes), close)


def drop_unfinished(df: pd.DataFrame, minutes: int, now: datetime) -> pd.DataFrame:
    """Keep only bars that have finished by ``now``, inside regular hours."""
    if df.empty:
        return df
    now_ts = pd.Timestamp(now).tz_convert(NEW_YORK)
    keep = [
        bar_end(t, minutes) <= now_ts
        and market_hours.session_open(t.date()) <= t.to_pydatetime() < market_hours.session_close(t.date())
        for t in df.index
    ]
    return df[keep]


def cache_path(symbol: str, interval: str, cache_dir: Path) -> Path:
    return cache_dir / "intraday" / f"{symbol}_{interval}.csv"


def read_cache(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, index_col="Time")
    df.index = pd.DatetimeIndex(pd.to_datetime(df.index, utc=True)).tz_convert(NEW_YORK)
    df.index.name = "Time"
    return df[BAR_COLUMNS]


def load_bars(
    symbol: str,
    interval: str = "30m",
    cache_dir: Path | None = None,
    refresh: bool | str = "auto",
    now: datetime | None = None,
    fetcher: BarFetcher = fetch_bars_yahoo,
) -> pd.DataFrame:
    """One symbol's finished intraday bars, from the cache when it is fresh enough.

    refresh="auto" downloads when the cache was written before the latest bar that has
    finished (or the latest session close, outside market hours). True always downloads,
    False never does. A failed download raises DataUnavailable; nothing half-written
    reaches the cache.
    """
    sym = validate_symbol(symbol)
    minutes = INTERVALS[interval][1]
    now = (now or datetime.now(NEW_YORK)).astimezone(NEW_YORK)
    cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
    path = cache_path(sym, interval, cache_dir)

    cached = read_cache(path) if path.exists() else None
    if refresh == "auto":
        need = cached is None or path.stat().st_mtime < latest_finished_boundary(now, minutes).timestamp()
    else:
        need = bool(refresh)
    if need:
        fresh = fetcher(sym, interval)
        merged = fresh if cached is None else pd.concat([cached, fresh])
        merged = merged[~merged.index.duplicated(keep="last")].sort_index()
        merged = drop_unfinished(merged, minutes, now)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        merged.to_csv(tmp, float_format="%.6f", date_format="%Y-%m-%dT%H:%M:%S%z")
        tmp.replace(path)
        # The cache's age is read on the same clock as ``now`` (the real one outside tests).
        os.utime(path, (now.timestamp(), now.timestamp()))
        return merged
    if cached is None:
        raise FileNotFoundError(f"No cached {interval} bars for {sym} in {path.parent}; run without --offline once")
    return drop_unfinished(cached, minutes, now)


def latest_finished_boundary(now: datetime, minutes: int) -> datetime:
    """The most recent moment a bar finished: a bar boundary today, or the last session close."""
    now = now.astimezone(NEW_YORK)
    d = now.date()
    if market_hours.market_is_open(now):
        opened = market_hours.session_open(d)
        steps = int((now - opened).total_seconds() // (minutes * 60))
        if steps >= 1:
            return opened + timedelta(minutes=minutes * steps)
        return market_hours.latest_session_close(now)
    return market_hours.latest_session_close(now)


def load_many(
    symbols: list[str],
    interval: str = "30m",
    cache_dir: Path | None = None,
    refresh: bool | str = "auto",
    now: datetime | None = None,
    fetcher: BarFetcher = fetch_bars_yahoo,
    pause: float = 1.0,
    rate_limit_wait: float = 60.0,
    retries: int = 2,
    sleep: Callable[[float], None] = _time.sleep,
    stop_on_rate_limit: bool = False,
) -> dict[str, pd.DataFrame]:
    """Bars for several symbols, one request at a time with a pause between them.

    On a rate limit it logs, waits ``rate_limit_wait`` seconds (doubling each time) and
    tries again, ``retries`` times at most; then it gives up on that symbol. Other errors
    skip the symbol at once. Symbols that fail are left out of the result and logged.
    With ``stop_on_rate_limit`` a rate limit that outlasts the retries raises instead,
    so a scheduled run can skip itself rather than go on asking.

    A symbol whose download fails but which has cached bars keeps those, with a warning:
    leaving it out would quietly change the watchlist. The newest-bar stamp (``stamp``)
    then shows which symbols are behind.
    """
    out: dict[str, pd.DataFrame] = {}
    for n, sym in enumerate(symbols):
        wait = rate_limit_wait
        for attempt in range(retries + 1):
            try:
                out[sym] = load_bars(sym, interval, cache_dir, refresh, now, fetcher)
                break
            except DataUnavailable as exc:
                if exc.rate_limited and attempt < retries:
                    log.warning("Rate limited by Yahoo (%s). Waiting %.0f s before trying again.", exc, wait)
                    sleep(wait)
                    wait *= 2
                    continue
                if exc.rate_limited and stop_on_rate_limit:
                    raise
                try:
                    out[sym] = load_bars(sym, interval, cache_dir, False, now, fetcher)
                    log.warning("Using the cached %s bars for %s, up to %s: %s", interval, sym,
                                out[sym].index.max() if len(out[sym]) else "none", exc)
                except FileNotFoundError:
                    log.warning("Skipping %s: %s", sym, exc)
                break
            except FileNotFoundError as exc:  # offline, and this symbol was never downloaded
                log.warning("Skipping %s: %s", sym, exc)
                break
        if pause and n < len(symbols) - 1 and refresh is not False:
            sleep(pause)
    return out


def closed_sessions(bars: dict[str, pd.DataFrame], now: datetime | None = None) -> dict[str, pd.DataFrame]:
    """Only the bars of sessions that have closed by ``now``.

    The cache keeps today's finished bars for the live bot, but a backtest that took a
    half-finished session would sell at "the close" before the close has happened.
    """
    now = (now or datetime.now(NEW_YORK)).astimezone(NEW_YORK)
    last = market_hours.latest_session_close(now).date()
    return {s: df[pd.Index(df.index.date) <= last] for s, df in bars.items()}


def stamp(bars: dict[str, pd.DataFrame], minutes: int) -> dict:
    """When the data ends: the newest bar across ``bars``, and any symbol whose bars stop earlier.

    Returns {"start", "end"} (ISO, New York time) of the newest bar, "shown" (a sentence)
    and "behind" ({symbol: ISO start of its own newest bar}) for symbols missing that session.
    """
    lasts = {s: df.index.max() for s, df in bars.items() if len(df)}
    if not lasts:
        raise ValueError("no bars to stamp")
    newest = max(lasts.values())
    end = bar_end(newest, minutes)
    behind = {s: t.isoformat() for s, t in sorted(lasts.items()) if t.date() < newest.date()}
    shown = (f"Newest bar: {newest:%a %d %b %Y}, {newest:%H:%M} to {end:%H:%M} New York time"
             f"{' (the last bar of that session)' if end == pd.Timestamp(market_hours.session_close(newest.date())) else ''}.")
    if behind:
        shown += " Behind: " + ", ".join(f"{s} (to {pd.Timestamp(t):%d %b})" for s, t in behind.items()) + "."
    return {"start": newest.isoformat(), "end": end.isoformat(), "shown": shown, "behind": behind}


def _news_key(item: dict) -> str:
    """One story: its link, or its title and time when it has no link."""
    return item.get("url") or f"{item['title']}|{item['published']}"


def merge_news(old: list[dict], new: list[dict]) -> list[dict]:
    """Every headline seen so far, newest first, each once (a re-sent one keeps its latest form).

    Yahoo returns only the latest few headlines a symbol has, so the cache keeps the
    older ones: that history is what a news filter is later tested on.
    """
    merged: dict[str, dict] = {}
    for it in [*new, *old]:  # the new download first, so it wins a tie on time (the sort is stable)
        merged.setdefault(_news_key(it), it)
    return sorted(merged.values(), key=lambda it: it["published"], reverse=True)


def news_path(symbol: str, cache_dir: Path) -> Path:
    return cache_dir / "news" / f"{symbol}.json"


def load_news(
    symbol: str,
    cache_dir: Path | None = None,
    now: datetime | None = None,
    fetcher: NewsFetcher = fetch_news_yahoo,
    offline: bool = False,
) -> list[dict]:
    """Every cached headline for one symbol, newest first, asking Yahoo at most every 30 minutes.

    A download is merged into the cache, never replaces it. A failed download raises
    DataUnavailable and leaves the cache as it was.
    """
    sym = validate_symbol(symbol)
    now = (now or datetime.now(NEW_YORK)).astimezone(NEW_YORK)
    cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
    path = news_path(sym, cache_dir)
    cached = json.loads(path.read_text()) if path.exists() else None
    if cached is not None and (offline or now - datetime.fromisoformat(cached["fetched"]) < NEWS_MAX_AGE):
        return cached["items"]
    if offline:
        return []
    items = merge_news(cached["items"] if cached else [], fetcher(sym))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"fetched": now.isoformat(), "items": items}, indent=1))
    tmp.replace(path)
    return items


def load_news_many(
    symbols: list[str],
    cache_dir: Path | None = None,
    now: datetime | None = None,
    fetcher: NewsFetcher = fetch_news_yahoo,
    offline: bool = False,
    pause: float = 1.0,
    rate_limit_wait: float = 60.0,
    retries: int = 2,
    sleep: Callable[[float], None] = _time.sleep,
) -> dict[str, list[dict]]:
    """Headlines for several symbols, one request at a time, with load_many's rate-limit handling.

    A symbol whose download fails keeps its cached headlines (or none), with a warning.
    """
    cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
    asked = []

    def counted(sym: str) -> list:
        asked.append(sym)
        return fetcher(sym)

    out: dict[str, list[dict]] = {}
    for n, sym in enumerate(symbols):
        wait = rate_limit_wait
        asked.clear()
        for attempt in range(retries + 1):
            try:
                out[sym] = load_news(sym, cache_dir, now, counted, offline)
                break
            except DataUnavailable as exc:
                if exc.rate_limited and attempt < retries:
                    log.warning("Rate limited by Yahoo (%s). Waiting %.0f s before trying again.", exc, wait)
                    sleep(wait)
                    wait *= 2
                    continue
                out[sym] = load_news(sym, cache_dir, now, fetcher, offline=True)
                log.warning("Using the %d cached headlines for %s: %s", len(out[sym]), sym, exc)
                break
        if pause and asked and n < len(symbols) - 1:  # pause only after asking Yahoo
            sleep(pause)
    return out
