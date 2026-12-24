"""The simulated broker and the backtest loop.

Timing, to avoid looking into the future:
  * a strategy decides on a day's close, and is refused if later prices change what it decides,
  * the order fills at the NEXT trading day's open, made worse by the slippage,
  * every fill pays the flat per-trade fee,
  * shares are whole shares, as at a Canadian discount broker,
  * leftover cash earns nothing.

Nothing here talks to a broker. Fills are rows in a Python list.
"""

from __future__ import annotations

import copy
import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from .data import Prices
from .strategies import Strategy

CIBC_INVESTORS_EDGE_FEE = 6.95


@dataclass(frozen=True)
class Costs:
    fee_per_trade: float = CIBC_INVESTORS_EDGE_FEE
    slippage: float = 0.0005  # 0.05% worse than the open on every fill
    min_order_value: float = 100.0  # skip trims and top-ups smaller than this


@dataclass(frozen=True)
class Fill:
    date: pd.Timestamp
    symbol: str
    side: str  # "BUY" or "SELL"
    shares: int
    price: float  # per share, after slippage
    fee: float
    slippage_cost: float

    @property
    def value(self) -> float:
        return self.shares * self.price

    def to_row(self) -> dict[str, Any]:
        return {
            "date": self.date.date().isoformat(),
            "symbol": self.symbol,
            "side": self.side,
            "shares": self.shares,
            "price": round(self.price, 4),
            "value": round(self.value, 2),
            "fee": round(self.fee, 2),
        }


@dataclass
class Account:
    cash: float
    positions: dict[str, int] = field(default_factory=dict)
    pending: dict[str, float] | None = None  # target weights to fill at the next open
    started: bool = False
    fees_paid: float = 0.0
    slippage_paid: float = 0.0
    dividends_received: float = 0.0
    trades: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Account":
        return cls(**d)


#: How many days the look-ahead check tries. Up to half of them are days on which the strategy trades.
CHECKED_DAYS = 20


def decide(strategy: Strategy, close: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """The strategy's weights for every day, and the days on whose close it moves to them."""
    days = close.index
    targets = strategy.target_weights(close).reindex(days)
    return targets, strategy.rebalance_days(close, targets).reindex(days, fill_value=False).astype(bool)


def as_traded(targets: pd.DataFrame, rebalance: pd.Series, symbols: pd.Index) -> np.ndarray:
    """What step() makes of a strategy's answer, one row per day: the weights, and whether it moves to them that day.

    A symbol without a weight counts as 0. A day without any weight is no decision. Neither is a day before
    the first purchase: the account holds nothing then, whether the answer is 0 or missing.
    """
    weights = targets.reindex(columns=symbols).to_numpy(dtype=float)
    decided = ~np.isnan(weights).all(axis=1)
    weights = np.nan_to_num(weights)
    decided &= np.logical_or.accumulate((np.abs(weights) > 1e-9).any(axis=1))
    weights[~decided] = np.nan
    return np.column_stack([weights, rebalance & decided])


def check_look_ahead(strategy: Strategy, close: pd.DataFrame, targets: pd.DataFrame, rebalance: pd.Series) -> None:
    """Raise an error if what the strategy decides for a day depends on the prices of later days.

    For a sample of days, every later price is changed and the strategy decides again. Nothing it
    may use up to that day is different, so a different decision means that it looked ahead. Later
    prices are changed and not cut off, because a strategy may know the calendar: which day is
    the last of its month, for example.
    """
    # Random days, the same ones every time. Up to half are drawn from the days on which it trades: a
    # strategy that looks ahead only to time its sales may show it on no other day.
    pick = np.random.default_rng(0)
    trades, all_days = np.flatnonzero(rebalance.to_numpy()[:-1]), np.arange(len(close) - 1)
    days = list(pick.choice(trades, min(CHECKED_DAYS // 2, len(trades)), replace=False))
    days += list(pick.choice(all_days, min(CHECKED_DAYS - len(days), len(all_days)), replace=False))
    answered, failure = False, None
    for t in days:
        # From the next day on every price takes another path, up or down at random: by 17% to 43% at once, then by 3%
        # to 6% a day on top of its real moves. The opposite path comes second, so one of the two turns the next day's
        # move around. Over the years the paths drift so far apart that even a wide lead of one symbol can be lost.
        steps = pick.uniform(0.03, 0.06, close.shape)
        steps[t + 1] *= 6
        steps *= pick.choice([-1.0, 1.0], close.shape)
        steps[: t + 1] = 0.0
        for path in (steps.cumsum(axis=0), -steps.cumsum(axis=0)):
            try:
                again, rebalance_again = decide(copy.deepcopy(strategy), close * np.exp(path))
            except Exception as exc:  # it may stop at prices it finds odd, or need a state this path never reaches
                failure = exc
                continue
            answered = True
            symbols = targets.columns.union(again.columns)
            same = np.isclose(
                as_traded(again, rebalance_again, symbols), as_traded(targets, rebalance, symbols),
                rtol=0.0, atol=1e-9, equal_nan=True,
            ).all(axis=1)
            if not same[: t + 1].all():
                raise ValueError(
                    f"{strategy.name} looks ahead: its decision for {close.index[same.argmin()].date()} changes when "
                    "only later prices do. It may use prices up to that day's close; random numbers need a fixed seed."
                )
    if failure is not None and not answered:
        raise ValueError(
            f"{strategy.name} can't be checked for look-ahead: it fails whenever later prices change"
        ) from failure


class Simulator:
    """Steps one strategy through the price history, one trading day at a time."""

    def __init__(self, strategy: Strategy, prices: Prices, costs: Costs, account: Account):
        missing = set(strategy.symbols) - set(prices.symbols)
        if missing:
            raise ValueError(f"Prices are missing symbols {sorted(missing)} needed by {strategy.name}")
        self.strategy = strategy
        self.prices = prices
        self.costs = costs
        self.account = account
        self.index = prices.index

        # The check below asks copies made before the first answer: a strategy may keep notes from one call to the next.
        fresh = copy.deepcopy(strategy)
        self.targets, self.rebalance = decide(strategy, prices.signal_close[strategy.symbols])
        values = self.targets.to_numpy(dtype=float)
        if np.nanmin(values, initial=0.0) < -1e-9 or np.nanmax(np.nansum(values, axis=1), initial=0.0) > 1 + 1e-9:
            raise ValueError(f"{strategy.name} produced weights outside 0..1 or summing above 1")
        # A report runs each strategy many times on the same prices. The same decisions need one check.
        decisions = hash((type(strategy), *self.targets, values.tobytes(), self.rebalance.to_numpy().tobytes()))
        if decisions not in prices.checked:
            check_look_ahead(fresh, prices.signal_close[strategy.symbols], self.targets, self.rebalance)
            prices.checked.add(decisions)

        self._col = {s: j for j, s in enumerate(prices.symbols)}
        self._open = prices.open.to_numpy(dtype=float)
        self._close = prices.close.ffill().to_numpy(dtype=float)
        self._div = prices.dividends.fillna(0.0).to_numpy(dtype=float)

    # -- one day -----------------------------------------------------------------------

    def step(self, i: int) -> list[Fill]:
        """Process trading day i: dividends, fills at the open, then the close-of-day decision."""
        acct = self.account
        for sym, shares in acct.positions.items():
            d = self._div[i, self._col[sym]]
            if shares and d > 0:
                acct.cash += shares * d
                acct.dividends_received += shares * d

        fills: list[Fill] = []
        if acct.pending is not None:
            fills = self._execute(i, acct.pending)
            acct.pending = None

        if not acct.started or bool(self.rebalance.iat[i]):
            row = self.targets.iloc[i]
            if not row.isna().all():
                acct.pending = {s: float(w) for s, w in row.fillna(0.0).items()}
                acct.started = True
        return fills

    def equity(self, i: int) -> float:
        acct = self.account
        value = acct.cash
        for sym, shares in acct.positions.items():
            px = self._close[i, self._col[sym]]
            if shares and not math.isnan(px):
                value += shares * px
        return value

    # -- fills ---------------------------------------------------------------------------

    def _price_at_open(self, i: int, sym: str) -> float:
        return self._open[i, self._col[sym]]

    def _execute(self, i: int, targets: dict[str, float]) -> list[Fill]:
        acct, costs = self.account, self.costs
        date = self.index[i]
        fee, slip = costs.fee_per_trade, costs.slippage

        opens = {s: self._price_at_open(i, s) for s in set(targets) | set(acct.positions)}
        tradable = {s: px for s, px in opens.items() if not math.isnan(px) and px > 0}

        equity = acct.cash
        for sym, shares in acct.positions.items():
            px = tradable.get(sym, self._close[i - 1, self._col[sym]] if i > 0 else float("nan"))
            if shares and not math.isnan(px):
                equity += shares * px

        desired: dict[str, int] = {}
        for sym in set(targets) | set(acct.positions):
            if sym not in tradable:
                continue  # no price today (not listed yet, or a data gap): leave it alone
            desired[sym] = int(math.floor(targets.get(sym, 0.0) * equity / tradable[sym]))

        fills: list[Fill] = []
        # Sells first, so their cash can pay for the buys.
        for sym in sorted(desired):
            held = acct.positions.get(sym, 0)
            n = held - desired[sym]
            if n <= 0:
                continue
            px = tradable[sym] * (1 - slip)
            full_exit = desired[sym] == 0
            if (not full_exit and n * tradable[sym] < costs.min_order_value) or n * px <= fee:
                continue
            acct.cash += n * px - fee
            acct.positions[sym] = held - n
            fills.append(self._record(date, sym, "SELL", n, px, fee, n * tradable[sym] * slip))

        # The largest weight first, equal ones by name: the last to buy gets the cash that is left.
        for sym in sorted(desired, key=lambda s: (-targets.get(s, 0.0), s)):
            held = acct.positions.get(sym, 0)
            n = desired[sym] - held
            if n <= 0:
                continue
            px = tradable[sym] * (1 + slip)
            n = min(n, int(math.floor((acct.cash - fee) / px)))
            if n <= 0 or n * tradable[sym] < costs.min_order_value:
                continue
            acct.cash -= n * px + fee
            acct.positions[sym] = held + n
            fills.append(self._record(date, sym, "BUY", n, px, fee, n * tradable[sym] * slip))

        acct.positions = {s: n for s, n in acct.positions.items() if n}
        return fills

    def _record(self, date, sym, side, n, px, fee, slippage_cost) -> Fill:
        acct = self.account
        acct.fees_paid += fee
        acct.slippage_paid += slippage_cost
        acct.trades += 1
        return Fill(date, sym, side, int(n), float(px), float(fee), float(slippage_cost))


@dataclass
class BacktestResult:
    strategy: Strategy
    costs: Costs
    initial_cash: float
    equity: pd.Series
    fills: list[Fill]
    account: Account
    invested: pd.Series  # share of equity held in ETFs (not cash) at each close

    @property
    def start(self) -> pd.Timestamp:
        return self.equity.index[0]

    @property
    def end(self) -> pd.Timestamp:
        return self.equity.index[-1]


def run_backtest(
    strategy: Strategy,
    prices: Prices,
    costs: Costs = Costs(),
    cash: float = 10_000.0,
    start: str | pd.Timestamp | None = None,
    end: str | pd.Timestamp | None = None,
) -> BacktestResult:
    """Run one strategy over [start, end]. Earlier history is still visible for warm-up."""
    idx = prices.index
    mask = np.ones(len(idx), dtype=bool)
    if start is not None:
        mask &= idx >= pd.Timestamp(start)
    if end is not None:
        mask &= idx <= pd.Timestamp(end)
    days = np.flatnonzero(mask)
    if len(days) < 2:
        raise ValueError("The backtest window has fewer than two trading days")

    sim = Simulator(strategy, prices, costs, Account(cash=float(cash)))
    fills: list[Fill] = []
    values = np.empty(len(days))
    invested = np.empty(len(days))
    for k, i in enumerate(days):
        fills.extend(sim.step(int(i)))
        values[k] = sim.equity(int(i))
        invested[k] = 1.0 - sim.account.cash / values[k] if values[k] > 0 else 0.0
    equity = pd.Series(values, index=idx[days], name=strategy.name)
    return BacktestResult(
        strategy, costs, float(cash), equity, fills, sim.account, pd.Series(invested, index=idx[days])
    )
