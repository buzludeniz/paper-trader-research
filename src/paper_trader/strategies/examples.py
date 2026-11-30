"""Textbook example strategies. None of them is a recommendation.

They exist to exercise the backtester and to show what fees do to a strategy
that trades more than buy-and-hold does.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .base import Strategy


def _weights_frame(close: pd.DataFrame, symbols: list[str]) -> pd.DataFrame:
    return pd.DataFrame(0.0, index=close.index, columns=symbols)


class BuyAndHold(Strategy):
    """Buy once on the first day and never trade again. Used as the benchmark."""

    name = "buy_hold"
    description = "Buy an S&P 500 ETF on day one and hold it."

    def __init__(self, symbol: str = "SPY"):
        self.symbol = symbol.upper()

    @property
    def symbols(self) -> list[str]:
        return [self.symbol]

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        w = _weights_frame(close, self.symbols)
        w[self.symbol] = 1.0
        return w

    def rebalance_days(self, close: pd.DataFrame, targets: pd.DataFrame) -> pd.Series:
        return pd.Series(False, index=close.index)  # the engine's first-day buy is the only trade

    def params(self) -> dict[str, Any]:
        return {"symbol": self.symbol}


class SmaCrossover(Strategy):
    """Hold the stock ETF while its 50-day average is above its 200-day average.

    When the fast average drops below the slow one, sell and hold a short-term
    Treasury ETF (SHV) instead, a stand-in for cash that earns interest.
    Set risk_off="" to sit in plain cash, which earns nothing in this simulation.
    """

    name = "sma_cross"
    description = "Trend following: in the S&P 500 while the 50-day average is above the 200-day, else short-term Treasuries."

    def __init__(self, symbol: str = "SPY", fast: int = 50, slow: int = 200, risk_off: str = "SHV"):
        if fast >= slow:
            raise ValueError("fast window must be shorter than slow window")
        self.symbol = symbol.upper()
        self.fast = int(fast)
        self.slow = int(slow)
        self.risk_off = risk_off.upper() if risk_off else ""

    @property
    def symbols(self) -> list[str]:
        return [self.symbol] + ([self.risk_off] if self.risk_off else [])

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        px = close[self.symbol]
        fast = px.rolling(self.fast, min_periods=self.fast).mean()
        slow = px.rolling(self.slow, min_periods=self.slow).mean()
        risk_on = (fast > slow).astype(float)  # NaN during warm-up compares False: risk-off
        w = _weights_frame(close, self.symbols)
        w[self.symbol] = risk_on
        if self.risk_off:
            w[self.risk_off] = 1.0 - risk_on
        return w

    def params(self) -> dict[str, Any]:
        return {"symbol": self.symbol, "fast": self.fast, "slow": self.slow, "risk_off": self.risk_off or "cash"}


class MonthlyRebalance(Strategy):
    """Fixed mix (60% stocks / 40% bonds by default), put back on target every month."""

    name = "monthly_rebalance"
    description = "Classic 60/40: 60% S&P 500 ETF, 40% US bond ETF, rebalanced on the first trading day of each month."

    def __init__(self, weights: dict[str, float] | str | None = None):
        if weights is None:
            weights = {"SPY": 0.6, "AGG": 0.4}
        if isinstance(weights, str):  # "SPY=0.6,AGG=0.4" from the command line
            weights = {k.strip().upper(): float(v) for k, v in (p.split("=") for p in weights.split(","))}
        total = sum(weights.values())
        if total > 1.0 + 1e-9 or any(v < 0 for v in weights.values()):
            raise ValueError("weights must be non-negative and sum to at most 1")
        self.weights = {k.upper(): float(v) for k, v in weights.items()}

    @property
    def symbols(self) -> list[str]:
        return list(self.weights)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        w = _weights_frame(close, self.symbols)
        for sym, weight in self.weights.items():
            w[sym] = weight
        return w

    def rebalance_days(self, close: pd.DataFrame, targets: pd.DataFrame) -> pd.Series:
        month = pd.Series(close.index.to_period("M"), index=close.index)
        first_of_month = month.ne(month.shift())
        first_of_month.iloc[0] = False
        return first_of_month

    def params(self) -> dict[str, Any]:
        return {"weights": ",".join(f"{k}={v:g}" for k, v in self.weights.items())}


def wilder_rsi(px: pd.Series, length: int) -> pd.Series:
    delta = px.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    avg_loss = loss.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - 100.0 / (1.0 + rs)
    return rsi.where(avg_loss != 0.0, 100.0).where(avg_gain.notna())


class Rsi2MeanReversion(Strategy):
    """Short-term 'buy the dip' rule popularised by Larry Connors.

    Buy when the 2-day RSI falls below 10 while the price is above its 200-day
    average; sell when the close rises above its 5-day average. It trades often,
    which is the point: it shows what per-trade fees do. Out of the market it holds cash.
    """

    name = "rsi2"
    description = "Short-term dip buying: buy the S&P 500 ETF after a sharp 2-day drop in an uptrend, sell on the bounce."

    def __init__(self, symbol: str = "SPY", rsi_len: int = 2, entry: float = 10.0, trend: int = 200, exit_ma: int = 5):
        self.symbol = symbol.upper()
        self.rsi_len = int(rsi_len)
        self.entry = float(entry)
        self.trend = int(trend)
        self.exit_ma = int(exit_ma)

    @property
    def symbols(self) -> list[str]:
        return [self.symbol]

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        px = close[self.symbol]
        rsi = wilder_rsi(px, self.rsi_len).to_numpy()
        trend = px.rolling(self.trend, min_periods=self.trend).mean().to_numpy()
        exit_ma = px.rolling(self.exit_ma, min_periods=self.exit_ma).mean().to_numpy()
        p = px.to_numpy()
        held = np.zeros(len(px))
        in_pos = False
        for i in range(len(p)):
            if not in_pos:
                if p[i] > trend[i] and rsi[i] < self.entry:  # NaN comparisons are False
                    in_pos = True
            elif p[i] > exit_ma[i]:
                in_pos = False
            held[i] = 1.0 if in_pos else 0.0
        w = _weights_frame(close, self.symbols)
        w[self.symbol] = held
        return w

    def params(self) -> dict[str, Any]:
        return {"symbol": self.symbol, "rsi_len": self.rsi_len, "entry": self.entry, "trend": self.trend, "exit_ma": self.exit_ma}
