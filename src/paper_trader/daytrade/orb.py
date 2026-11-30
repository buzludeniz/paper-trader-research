"""The day-trade rule: a 30-minute opening-range breakout, long only, one trade a day.

For each stock on the watchlist, each day:

1. The opening range is the high and low of the first 30 minutes (9:30 to 10:00 New York).
2. A signal is the first later bar that closes above the range high.
3. The paper trade buys at the open of the bar after the signal, with a stop at the
   range low and a target at twice the risk above the entry
   (target = entry + 2 x (entry - stop)).
4. It sells at the stop, at the target, or at the close of the last bar of the day,
   whichever comes first. Nothing is held overnight.

When stocks signal on the same bar, the strongest breakout (the close furthest above
the range high, measured in range widths) is taken. Only one trade is made a day; a signal whose next bar opens at or below its stop is not filled,
and a later signal that day can still be taken. No entry in the last hour of the session.

Inside a single bar the order of the high and the low is unknown. If a bar reaches both
the stop and the target, the stop is assumed to come first (the cautious reading).

Each step only uses bars that have finished, so a backtest sees what a live run would.
This is a textbook rule chosen to test the tool. It is not a recommendation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from . import market_hours
from .fees import FeePreset, size_trade

LABEL = "A textbook opening-range breakout, used to test the tool. Not a recommendation."


@dataclass(frozen=True)
class OrbParams:
    range_minutes: int = 30
    reward_risk: float = 2.0
    no_entry_last_minutes: int = 60


@dataclass(frozen=True)
class Signal:
    symbol: str
    day: date
    range_high: float
    range_low: float
    signal_time: pd.Timestamp  # start of the bar that closed above the range
    signal_close: float
    entry_time: pd.Timestamp  # start of the next bar, whose open is the paper fill
    entry_pos: int  # position of that bar in the day's bars

    @property
    def stop(self) -> float:
        return self.range_low

    def target(self, entry: float, reward_risk: float) -> float:
        return entry + reward_risk * (entry - self.stop)

    @property
    def strength(self) -> float:
        """How far the close cleared the range high, in range widths."""
        return (self.signal_close - self.range_high) / (self.range_high - self.range_low)

    def reason(self) -> str:
        return (
            f"{self.symbol} closed at ${self.signal_close:,.2f}, above its first-30-minute high of "
            f"${self.range_high:,.2f} (low ${self.range_low:,.2f})"
        )


@dataclass(frozen=True)
class Entry:
    """A filled paper buy, before its exit is known."""

    signal: Signal
    raw_open: float  # the entry bar's open, before slippage
    price: float  # per share, slippage included
    shares: int
    stop: float
    target: float
    cash_before: float


@dataclass(frozen=True)
class Trade:
    symbol: str
    day: date
    signal_time: pd.Timestamp
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    shares: int
    entry: float  # per share, slippage included
    exit: float  # per share, slippage included
    stop: float
    target: float
    exit_reason: str  # "stop", "target" or "close"
    commissions: float  # both sides
    fx_buy: float  # currency conversion on the buy
    fx_sell: float  # and on the sale
    cash_before: float
    pnl: float  # dollars, after every cost

    @property
    def position_cost(self) -> float:
        """What the shares cost, conversion included, commission not."""
        return self.shares * self.entry + self.fx_buy

    @property
    def position_return(self) -> float:
        """Return on the shares after slippage and conversion, before commissions.

        The Monte Carlo resamples this and charges the dollar commissions separately,
        because a flat $6.95 weighs more on a smaller account.
        """
        return (self.shares * self.exit - self.fx_sell) / self.position_cost - 1.0

    @property
    def return_on_cash(self) -> float:
        return self.pnl / self.cash_before

    def to_row(self) -> dict:
        return {
            "day": self.day.isoformat(),
            "symbol": self.symbol,
            "signal_bar": f"{self.signal_time:%H:%M}",
            "entry_time": f"{self.entry_time:%H:%M}",
            "exit_time": f"{self.exit_time:%H:%M}",
            "shares": self.shares,
            "entry": round(self.entry, 4),
            "exit": round(self.exit, 4),
            "stop": round(self.stop, 4),
            "target": round(self.target, 4),
            "exit_reason": self.exit_reason,
            "commissions": round(self.commissions, 2),
            "conversion": round(self.fx_buy + self.fx_sell, 2),
            "pnl": round(self.pnl, 2),
            "cash_before": round(self.cash_before, 2),
        }


def day_bars(bars: pd.DataFrame, day: date) -> pd.DataFrame:
    """One session's bars, in order."""
    start = pd.Timestamp(market_hours.session_open(day))
    end = pd.Timestamp(market_hours.session_close(day))
    return bars[(bars.index >= start) & (bars.index < end)]


def find_signal(symbol: str, bars: pd.DataFrame, bar_minutes: int, params: OrbParams = OrbParams()) -> Signal | None:
    """The day's first breakout in ``bars`` (one session, finished bars only), or None.

    The bar after the signal must start at least ``no_entry_last_minutes`` before the
    close. It need not have finished: a live run alerts as soon as the signal bar closes.
    """
    if bars.empty:
        return None
    day = bars.index[0].date()
    n_range = params.range_minutes // bar_minutes
    if n_range < 1 or params.range_minutes % bar_minutes:
        raise ValueError(f"A {params.range_minutes}-minute range can't be built from {bar_minutes}-minute bars")
    opened = pd.Timestamp(market_hours.session_open(day))
    first = bars.iloc[:n_range]
    expected = [opened + pd.Timedelta(minutes=bar_minutes * k) for k in range(n_range)]
    if len(first) < n_range or list(first.index) != expected:
        return None  # the opening bars are missing: no range, no trade
    high, low = float(first["High"].max()), float(first["Low"].min())
    if not high > low:
        return None
    last_entry = pd.Timestamp(market_hours.session_close(day)) - pd.Timedelta(minutes=params.no_entry_last_minutes)
    for pos in range(n_range, len(bars)):
        t = bars.index[pos]
        entry_time = t + pd.Timedelta(minutes=bar_minutes)
        if entry_time > last_entry:
            return None
        close = float(bars["Close"].iat[pos])
        if close > high:
            return Signal(symbol, day, high, low, t, close, entry_time, pos + 1)
    return None


def first_signals(
    bars_today: dict[str, pd.DataFrame], bar_minutes: int, watchlist: list[str], params: OrbParams = OrbParams()
) -> list[Signal]:
    """Every stock's first signal today: earliest first; on the same bar, the strongest
    breakout first (how far the close cleared the range high, in range widths); then
    watchlist order."""
    order = {s: k for k, s in enumerate(watchlist)}
    signals = [sig for sym, b in bars_today.items() if (sig := find_signal(sym, b, bar_minutes, params)) is not None]
    return sorted(signals, key=lambda s: (s.signal_time, -s.strength, order.get(s.symbol, len(order))))


def fill(sig: Signal, bars: pd.DataFrame, cash: float, fees: FeePreset, params: OrbParams = OrbParams()) -> Entry | str:
    """Fill the signal at the next bar's open. Returns the Entry, or why it wasn't filled."""
    if sig.entry_pos >= len(bars) or bars.index[sig.entry_pos] != sig.entry_time:
        return "waiting for the next bar"
    raw = float(bars["Open"].iat[sig.entry_pos])
    if raw <= sig.stop:
        return f"not filled: the next bar opened at ${raw:,.2f}, at or below the stop"
    size = size_trade(cash, raw, fees)
    if size.shares < 1:
        return f"not filled: ${size.amount:,.2f} after the buffer doesn't buy one share at ${size.price:,.2f}"
    return Entry(sig, raw, size.price, size.shares, sig.stop, sig.target(raw, params.reward_risk), cash)


def walk_exit(
    bars: pd.DataFrame, entry: Entry, bar_minutes: int, fees: FeePreset
) -> tuple[pd.Timestamp, float, str] | None:
    """Follow finished bars from the entry bar; return (time, price, reason) of the exit, or None if still open.

    A gap through the stop or the target fills at that bar's open. If nothing else
    happens, the trade exits at the close of the session's last bar, once that bar is in.
    """
    day = entry.signal.day
    close_time = pd.Timestamp(market_hours.session_close(day))
    stop, target = entry.stop, entry.target
    for pos in range(entry.signal.entry_pos, len(bars)):
        t = bars.index[pos]
        o, h, lo, c = (float(bars[k].iat[pos]) for k in ("Open", "High", "Low", "Close"))
        if pos > entry.signal.entry_pos:
            if o <= stop:
                return t, fees.sell_price(o), "stop"
            if o >= target:
                return t, o, "target"
        if lo <= stop:
            return t, fees.sell_price(stop), "stop"
        if h >= target:
            return t, target, "target"
        if t + pd.Timedelta(minutes=bar_minutes) >= close_time:
            return t, fees.sell_price(c), "close"
    return None


def close_trade(entry: Entry, exit_time, exit_price: float, reason: str, fees: FeePreset) -> Trade:
    buy_value = entry.shares * entry.price
    sell_value = entry.shares * exit_price
    fx_buy, fx_sell = fees.fx * buy_value, fees.fx * sell_value
    commissions = 2 * fees.per_trade
    sig = entry.signal
    return Trade(
        symbol=sig.symbol, day=sig.day, signal_time=sig.signal_time, entry_time=sig.entry_time,
        exit_time=pd.Timestamp(exit_time), shares=entry.shares, entry=entry.price, exit=exit_price,
        stop=entry.stop, target=entry.target, exit_reason=reason, commissions=commissions,
        fx_buy=fx_buy, fx_sell=fx_sell, cash_before=entry.cash_before,
        pnl=sell_value - buy_value - fx_buy - fx_sell - commissions,
    )


def trade_for_day(
    bars_today: dict[str, pd.DataFrame], bar_minutes: int, watchlist: list[str], cash: float, fees: FeePreset,
    params: OrbParams = OrbParams(),
) -> Trade | None:
    """A whole finished day's one trade: the first signal that gets filled, followed to its exit."""
    for sig in first_signals(bars_today, bar_minutes, watchlist, params):
        entry = fill(sig, bars_today[sig.symbol], cash, fees, params)
        if isinstance(entry, str):
            continue
        bars = bars_today[sig.symbol]
        out = walk_exit(bars, entry, bar_minutes, fees)
        if out is None:  # Yahoo's bars stop early that day: sell at the last close there is
            out = (bars.index[-1], fees.sell_price(float(bars["Close"].iat[-1])), "close (bars end early)")
        return close_trade(entry, *out, fees)
    return None
