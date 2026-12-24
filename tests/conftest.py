"""Synthetic price helpers. No test touches the network."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from paper_trader.data import COLUMNS, Prices


def history(close, start="2020-01-02", open_=None, dividends=None, adj_factor=None) -> pd.DataFrame:
    """A daily history in the cache format. open defaults to the previous close."""
    close = np.asarray(close, dtype=float)
    idx = pd.bdate_range(start, periods=len(close), name="Date")
    if open_ is None:
        open_ = np.concatenate([[close[0]], close[:-1]])
    adj = close if adj_factor is None else close * np.asarray(adj_factor, dtype=float)
    df = pd.DataFrame(
        {
            "Open": np.asarray(open_, dtype=float),
            "High": close,
            "Low": close,
            "Close": close,
            "AdjClose": adj,
            "Volume": 1_000_000,
            "Dividends": 0.0 if dividends is None else np.asarray(dividends, dtype=float),
        },
        index=idx,
    )
    return df[COLUMNS]


def random_walk(n: int, seed: int, start_price: float = 100.0, drift: float = 0.0003, vol: float = 0.012) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return start_price * np.exp(np.cumsum(rng.normal(drift, vol, n)))


def prices_of(adjusted: bool = True, **closes) -> Prices:
    return Prices.from_histories({sym: history(c) for sym, c in closes.items()}, adjusted=adjusted)


@pytest.fixture
def walk_prices() -> Prices:
    n = 900
    return prices_of(
        SPY=random_walk(n, 1),
        AGG=random_walk(n, 2, drift=0.0001, vol=0.003),
        SHV=random_walk(n, 3, drift=0.00005, vol=0.0003),
    )


@pytest.fixture
def cache_dir(tmp_path: Path, monkeypatch) -> Path:
    d = tmp_path / "cache"
    d.mkdir()
    monkeypatch.setenv("PAPER_TRADER_CACHE", str(d))
    return d


@pytest.fixture
def yahoo_down(monkeypatch) -> None:
    """Every daily download fails: a stand-in takes yfinance's place, so nothing reaches the network."""

    class Ticker:
        def __init__(self, symbol: str):
            pass

        def history(self, **kwargs):
            raise ConnectionError("Yahoo can't be reached")

    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=Ticker))


def write_cache(cache_dir: Path, **histories: pd.DataFrame) -> None:
    for sym, df in histories.items():
        df.to_csv(cache_dir / f"{sym}.csv")


def save_in_between(monkeypatch, other) -> None:
    """The next file to be saved is written, then ``other`` runs, and only then does the file get its name."""
    rename = Path.replace

    def late(self, target):
        monkeypatch.setattr(Path, "replace", rename)
        other()
        return rename(self, target)

    monkeypatch.setattr(Path, "replace", late)
