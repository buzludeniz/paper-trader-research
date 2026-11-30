"""Plain performance numbers: total return, yearly return, worst drop, trades and fees."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .engine import BacktestResult


@dataclass(frozen=True)
class Summary:
    name: str
    start: pd.Timestamp
    end: pd.Timestamp
    initial_cash: float
    end_value: float
    total_return: float
    cagr: float  # average yearly return, compounded
    max_drawdown: float  # worst peak-to-bottom drop, negative
    drawdown_peak: pd.Timestamp
    drawdown_trough: pd.Timestamp
    drawdown_recovered: pd.Timestamp | None
    trades: int
    fees: float
    slippage: float
    exposure: float  # average share of the account held in ETFs rather than cash


def max_drawdown(equity: pd.Series) -> tuple[float, pd.Timestamp, pd.Timestamp, pd.Timestamp | None]:
    running_peak = equity.cummax()
    dd = equity / running_peak - 1.0
    trough = dd.idxmin()
    peak = equity.loc[:trough].idxmax()
    after = equity.loc[trough:]
    recovered = after[after >= equity.loc[peak]]
    return float(dd.min()), peak, trough, (recovered.index[0] if len(recovered) else None)


def cagr(equity: pd.Series, initial_cash: float) -> float:
    years = (equity.index[-1] - equity.index[0]).days / 365.25
    if years <= 0:
        return 0.0
    return (equity.iloc[-1] / initial_cash) ** (1.0 / years) - 1.0


def yearly_returns(equity: pd.Series, initial_cash: float) -> pd.Series:
    """Return per calendar year. The first and last years may be partial."""
    year_end = equity.groupby(equity.index.year).last()
    previous = year_end.shift(1)
    previous.iloc[0] = initial_cash
    out = year_end / previous - 1.0
    out.index.name = "year"
    return out


def summarize(result: BacktestResult, name: str | None = None) -> Summary:
    eq = result.equity
    dd, peak, trough, recovered = max_drawdown(eq)
    return Summary(
        name=name or result.strategy.name,
        start=eq.index[0],
        end=eq.index[-1],
        initial_cash=result.initial_cash,
        end_value=float(eq.iloc[-1]),
        total_return=float(eq.iloc[-1] / result.initial_cash - 1.0),
        cagr=float(cagr(eq, result.initial_cash)),
        max_drawdown=dd,
        drawdown_peak=peak,
        drawdown_trough=trough,
        drawdown_recovered=recovered,
        trades=result.account.trades,
        fees=result.account.fees_paid,
        slippage=result.account.slippage_paid,
        exposure=float(result.invested.mean()),
    )
