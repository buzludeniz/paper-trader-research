"""The intraday backtest: the opening-range rule on a small account, against holding SPYM.

Each session the rule makes at most one trade (see orb.py), sized on the cash the
account holds that morning. The benchmark buys whole shares of SPYM at the first
session's open, with the same fee, conversion and slippage, holds them and keeps
their dividends after tax (see hold_benchmark).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from . import market_hours
from .fees import FeePreset
from .orb import OrbParams, Trade, day_bars, trade_for_day

#: The default watchlist: an S&P 500 ETF, a bank ETF and liquid stocks under about $60,
#: so a $500 account buys several whole shares of each. Picked on 2026-11-30 by price
#: and volume only (median 10 to 90 million shares a day over the last 60 days).
WATCHLIST = ["SPYM", "XLF", "F", "T", "PFE", "INTC", "SOFI", "AAL", "SNAP", "NIO"]
BENCHMARK = "SPYM"
#: Account size used to read the rule's own per-session returns (see rule_returns).
NOTIONAL = 1_000_000.0


@dataclass
class DayBacktest:
    fees: FeePreset
    bar_minutes: int
    cash: float
    watchlist: list[str]
    params: OrbParams
    days: list[date]
    trades: list[Trade]
    equity: pd.Series  # account value at each session's close
    hold_equity: pd.Series  # SPYM bought on day one and held
    hold_shares: int
    hold_returns: pd.Series  # SPYM's own return each session (first day: open to close)
    #: The rule's own trade each session, as a return on the shares after slippage and
    #: conversion but before commissions, sized as if the account were large (NaN: no
    #: trade). Unlike ``trades`` it doesn't depend on what earlier trades did to the
    #: account, so a fee-drained account doesn't hide the sessions it could no longer trade.
    rule_returns: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    trade_by_day: dict[date, Trade] = field(default_factory=dict)
    hold_dividends: float = 0.0  # SPYM dividends the hold kept, after withholding and conversion

    @property
    def end_value(self) -> float:
        return float(self.equity.iloc[-1])

    @property
    def total_return(self) -> float:
        return self.end_value / self.cash - 1.0

    @property
    def hold_end_value(self) -> float:
        return float(self.hold_equity.iloc[-1])

    @property
    def hold_return(self) -> float:
        return self.hold_end_value / self.cash - 1.0

    def stats(self) -> dict:
        pnl = np.array([t.pnl for t in self.trades])
        wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
        r = np.array([t.return_on_cash for t in self.trades])
        dd = (self.equity / self.equity.cummax() - 1.0).min() if len(self.equity) else 0.0
        reasons = pd.Series([t.exit_reason.split(" ")[0] for t in self.trades]).value_counts().to_dict()
        return {
            "sessions": len(self.days),
            "trades": len(self.trades),
            "win_rate": float(len(wins) / len(pnl)) if len(pnl) else float("nan"),
            "avg_gain": float(wins.mean()) if len(wins) else 0.0,
            "avg_loss": float(losses.mean()) if len(losses) else 0.0,
            "avg_gain_pct": float(r[pnl > 0].mean()) if len(wins) else 0.0,
            "avg_loss_pct": float(r[pnl <= 0].mean()) if len(losses) else 0.0,
            "avg_trade_pct": float(r.mean()) if len(r) else 0.0,
            "commissions": float(sum(t.commissions for t in self.trades)),
            "conversion": float(sum(t.fx_buy + t.fx_sell for t in self.trades)),
            "end_value": self.end_value,
            "total_return": self.total_return,
            "worst_drop": float(dd),
            "hold_end_value": self.hold_end_value,
            "hold_return": self.hold_return,
            "exits": reasons,
        }


def sessions_in(bars: dict[str, pd.DataFrame]) -> list[date]:
    days: set[date] = set()
    for df in bars.values():
        days.update(df.index.date)
    return sorted(d for d in days if market_hours.is_trading_day(d))


#: Share of a US dividend a Canadian TFSA keeps: 15% US withholding tax is taken at
#: source and, unlike in an RRSP, can't be recovered.
DIVIDEND_KEPT = 0.85


def hold_benchmark(
    bench: pd.DataFrame, days: list[date], cash: float, fees: FeePreset, daily: pd.DataFrame | None = None
) -> tuple[pd.Series, int, pd.Series, float]:
    """Buy whole shares at the first session's open, value them at every session's close.

    ``daily`` (Open, Close, Dividends by date, from data.load_history) gives the official
    open and close, which the last intraday bar's close can miss by the closing auction,
    and the dividends. A dividend is paid on its ex-date to shares held the night
    before, so one whose ex-date is the first session is not paid. It is kept in cash
    after the US withholding tax (DIVIDEND_KEPT) and the preset's currency conversion.
    Without ``daily`` the intraday bars give the prices and no dividends are paid.

    Returns the account each session, the shares, SPYM's total return each session
    (dividend included; the first session from the open) and the dividends kept.
    The shares are valued at the close, not sold: selling would add one fee, slippage
    and conversion (the report states what that would cost).
    """
    opens, closes, divs = {}, {}, {}
    if daily is not None and len(daily):
        dd = daily.copy()
        dd.index = pd.DatetimeIndex(dd.index).date
    else:
        dd = None
    for d in days:
        if dd is not None and d in dd.index:
            opens[d], closes[d] = float(dd.at[d, "Open"]), float(dd.at[d, "Close"])
            divs[d] = float(dd.at[d, "Dividends"]) if "Dividends" in dd.columns else 0.0
            continue
        b = day_bars(bench, d)
        if b.empty:
            continue
        opens[d], closes[d] = float(b["Open"].iat[0]), float(b["Close"].iat[-1])
    if not closes:
        raise ValueError("The benchmark has no bars in the backtest window")
    first = min(closes)
    first_open = opens[first]
    px = fees.buy_price(first_open)
    shares = int((cash - fees.per_trade) // (px * (1 + fees.fx)))
    left = cash - fees.per_trade - shares * px * (1 + fees.fx)
    per_share = pd.Series({d: (v * DIVIDEND_KEPT * (1 - fees.fx) if d > first else 0.0) for d, v in divs.items()},
                          dtype=float).reindex(days).fillna(0.0)
    close = pd.Series(closes).reindex(days).ffill().bfill()
    equity = left + shares * (close + per_share.cumsum())
    prev = close.shift(1)
    prev.iloc[0] = first_open
    returns = (close + per_share) / prev - 1.0
    return equity, shares, returns, float(shares * per_share.sum())


def run_day_backtest(
    bars: dict[str, pd.DataFrame],
    bench: pd.DataFrame,
    fees: FeePreset,
    bar_minutes: int = 30,
    cash: float = 500.0,
    watchlist: list[str] | None = None,
    params: OrbParams = OrbParams(),
    start: date | None = None,
    end: date | None = None,
    bench_daily: pd.DataFrame | None = None,
    trade_days: set[date] | None = None,
) -> DayBacktest:
    """The rule over the sessions in ``bars`` (between ``start`` and ``end``), and the hold.

    ``bench_daily``: the benchmark's daily Open, Close and Dividends (see hold_benchmark).
    ``trade_days``: when given, the rule sits out every other session (a filter decided
    before the session opens); the hold is unaffected.
    """
    watchlist = watchlist or [s for s in WATCHLIST if s in bars]
    days = [d for d in sessions_in({s: bars[s] for s in watchlist if s in bars})
            if (start is None or d >= start) and (end is None or d <= end)]
    if not days:
        raise ValueError("No trading sessions in the bars given")
    equity_now = float(cash)
    values, trades, by_day, rule = [], [], {}, []
    for d in days:
        today = {s: day_bars(bars[s], d) for s in watchlist if s in bars}
        today = {s: b for s, b in today.items() if not b.empty}
        if trade_days is not None and d not in trade_days:
            today = {}  # sitting out: no signal, no trade
        trade = trade_for_day(today, bar_minutes, watchlist, equity_now, fees, params)
        if trade is not None:
            trades.append(trade)
            by_day[d] = trade
            equity_now += trade.pnl
        values.append(equity_now)
        notional = trade_for_day(today, bar_minutes, watchlist, NOTIONAL, fees, params)
        rule.append(notional.position_return if notional is not None else float("nan"))
    equity = pd.Series(values, index=days, name="account")
    hold, shares, hold_returns, dividends = hold_benchmark(bench, days, cash, fees, bench_daily)
    return DayBacktest(fees, bar_minutes, float(cash), list(watchlist), params, days, trades, equity, hold,
                       shares, hold_returns, pd.Series(rule, index=days, name="rule_return"), by_day, dividends)


def synthetic_benchmark(proxy: pd.DataFrame, target_price: float) -> pd.DataFrame:
    """Scale another S&P 500 fund's bars to SPYM's price level.

    SPYM's own 60-minute history on Yahoo has a 253-day hole in 2025, so the two-year
    backtest holds SPY's moves at SPYM's share price instead (both track the S&P 500).
    """
    return scale_prices(proxy, target_price / float(proxy["Close"].iat[-1]))


def scale_prices(df: pd.DataFrame, scale: float) -> pd.DataFrame:
    """Prices (and dividends, when there are any) times ``scale``: the same returns at another price."""
    out = df.copy()
    for col in ("Open", "High", "Low", "Close", "Dividends"):
        if col in out.columns:
            out[col] = out[col] * scale
    return out
