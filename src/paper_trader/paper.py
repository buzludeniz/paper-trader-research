"""Paper trading: run a strategy forward one trading day at a time with pretend money.

The ledger is a folder of plain files:

    state.json   the simulated account, the benchmark account and the last day processed
    trades.csv   every simulated fill, for the strategy and for the buy-and-hold benchmark
    daily.csv    one row per trading day: balance, cash, returns, fees so far

Paper mode uses prices as traded (not dividend-adjusted) and credits dividends as cash,
like a real account. It shares the backtest's simulated broker, so it has no way to
reach a real one. DRY_RUN is always on.
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from . import DRY_RUN
from .data import Prices
from .engine import Account, Costs, Fill, Simulator
from .strategies import BuyAndHold, make_strategy

STATE = "state.json"
TRADES = "trades.csv"
DAILY = "daily.csv"
TRADE_FIELDS = ["date", "account", "symbol", "side", "shares", "price", "value", "fee"]
DAILY_FIELDS = [
    "date",
    "equity",
    "cash",
    "holdings",
    "day_return",
    "total_return",
    "benchmark_equity",
    "benchmark_total_return",
    "trades_today",
    "fees_to_date",
    "dividends_to_date",
]

PricesLoader = Callable[[list[str]], Prices]


@dataclass
class PaperState:
    strategy: str
    params: dict[str, Any]
    benchmark: str
    initial_cash: float
    costs: dict[str, float]
    start: str
    last_date: str  # last trading day already processed
    account: Account
    benchmark_account: Account
    last_equity: float
    last_benchmark_equity: float
    last_close: dict[str, float] = field(default_factory=dict)
    created: str = ""
    dry_run: bool = True

    def to_json(self) -> str:
        d = asdict(self)
        return json.dumps(d, indent=2, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "PaperState":
        d = json.loads(text)
        d["account"] = Account.from_dict(d["account"])
        d["benchmark_account"] = Account.from_dict(d["benchmark_account"])
        return cls(**d)


def _symbols(state: PaperState) -> list[str]:
    strat = make_strategy(state.strategy, **state.params)
    return sorted(set(strat.symbols) | {state.benchmark})


def load_state(ledger: Path) -> PaperState:
    path = Path(ledger) / STATE
    if not path.exists():
        raise FileNotFoundError(f"No paper account in {ledger}. Start one with `paper-trader paper init`.")
    return PaperState.from_json(path.read_text())


def save_state(ledger: Path, state: PaperState) -> None:
    path = Path(ledger) / STATE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(state.to_json() + "\n")
    tmp.replace(path)


def init_paper(
    ledger: Path,
    strategy: str,
    params: dict[str, Any],
    cash: float,
    costs: Costs,
    benchmark: str,
    load: PricesLoader,
    start: str | None = None,
) -> PaperState:
    """Create a new paper account. Processing begins on ``start`` (default: the latest trading day)."""
    assert DRY_RUN, "paper-trader is simulation only"
    ledger = Path(ledger)
    if (ledger / STATE).exists():
        raise FileExistsError(f"{ledger / STATE} already exists. Use another --ledger folder, or delete it to start over.")
    strat = make_strategy(strategy, **params)  # fail early on a bad name or parameter
    prices = load(sorted(set(strat.symbols) | {benchmark.upper()}))
    idx = prices.index
    first = idx[-1] if start is None else idx[idx >= pd.Timestamp(start)][0]
    pos = idx.get_loc(first)
    if pos == 0:
        raise ValueError("Need at least one trading day of history before the start date")
    state = PaperState(
        strategy=strategy,
        params=params,
        benchmark=benchmark.upper(),
        initial_cash=float(cash),
        costs=asdict(costs),
        start=first.date().isoformat(),
        last_date=idx[pos - 1].date().isoformat(),
        account=Account(cash=float(cash)),
        benchmark_account=Account(cash=float(cash)),
        last_equity=float(cash),
        last_benchmark_equity=float(cash),
        created=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    ledger.mkdir(parents=True, exist_ok=True)
    for name, fields in ((TRADES, TRADE_FIELDS), (DAILY, DAILY_FIELDS)):
        with open(ledger / name, "w", newline="") as f:
            csv.DictWriter(f, fieldnames=fields).writeheader()
    save_state(ledger, state)
    return state


def _adjust_for_splits(state: PaperState, prices: Prices, say: Callable[[str], None]) -> None:
    """If a split happened since the last run, the cached history was rescaled; rescale shares too."""
    last = pd.Timestamp(state.last_date)
    if last not in prices.index:
        return
    for acct in (state.account, state.benchmark_account):
        for sym, shares in list(acct.positions.items()):
            old = state.last_close.get(sym)
            new = prices.close.at[last, sym]
            if not old or not new or math.isnan(new):
                continue
            ratio = old / new
            if abs(ratio - 1.0) > 0.02:
                acct.positions[sym] = int(round(shares * ratio))
                say(f"  Note: {sym} history was rescaled by {ratio:.4g} (a split); shares {shares} -> {acct.positions[sym]}")


def _usd(x: float) -> str:
    return f"${x:,.2f}"


def _holdings(acct: Account) -> str:
    return " ".join(f"{s}:{n}" for s, n in sorted(acct.positions.items())) or "-"


def _fill_text(f: Fill) -> str:
    return f"{f.side} {f.shares} {f.symbol} @ ${f.price:,.2f} (fee ${f.fee:.2f})"


def run_paper(ledger: Path, load: PricesLoader, say: Callable[[str], None] = print) -> list[dict[str, Any]]:
    """Process every trading day after the last one in the ledger. Returns the new daily rows."""
    assert DRY_RUN, "paper-trader is simulation only"
    ledger = Path(ledger)
    state = load_state(ledger)
    if not state.dry_run:
        raise RuntimeError("This ledger is not marked dry-run. paper-trader only simulates.")

    prices = load(_symbols(state))
    _adjust_for_splits(state, prices, say)
    costs = Costs(**state.costs)
    strat = make_strategy(state.strategy, **state.params)
    sim = Simulator(strat, prices, costs, state.account)
    bench = Simulator(BuyAndHold(state.benchmark), prices, costs, state.benchmark_account)

    idx = prices.index
    new_days = [i for i, d in enumerate(idx) if d > pd.Timestamp(state.last_date)]
    if not new_days:
        say(f"No new trading day since {state.last_date}. Nothing to do. (DRY RUN: simulated only)")
        return []

    rows: list[dict[str, Any]] = []
    with open(ledger / TRADES, "a", newline="") as tf, open(ledger / DAILY, "a", newline="") as df:
        trades_w = csv.DictWriter(tf, fieldnames=TRADE_FIELDS)
        daily_w = csv.DictWriter(df, fieldnames=DAILY_FIELDS)
        for i in new_days:
            date = idx[i]
            fills = sim.step(i)
            bfills = bench.step(i)
            for who, fl in (("strategy", fills), ("benchmark", bfills)):
                for f in fl:
                    trades_w.writerow({**f.to_row(), "account": who})
            eq, beq = sim.equity(i), bench.equity(i)
            eq, beq = float(eq), float(beq)
            row = {
                "date": date.date().isoformat(),
                "equity": round(eq, 2),
                "cash": round(float(state.account.cash), 2),
                "holdings": _holdings(state.account),
                "day_return": round(eq / state.last_equity - 1.0, 6),
                "total_return": round(eq / state.initial_cash - 1.0, 6),
                "benchmark_equity": round(beq, 2),
                "benchmark_total_return": round(beq / state.initial_cash - 1.0, 6),
                "trades_today": len(fills),
                "fees_to_date": round(float(state.account.fees_paid), 2),
                "dividends_to_date": round(float(state.account.dividends_received), 2),
            }
            daily_w.writerow(row)
            rows.append(row)
            say(_daily_text(state, row, fills, beq))
            state.last_equity, state.last_benchmark_equity = eq, beq
            state.last_date = row["date"]

    last = idx[new_days[-1]]
    state.last_close = {s: float(prices.close.at[last, s]) for s in prices.symbols if not math.isnan(prices.close.at[last, s])}
    save_state(ledger, state)
    return rows


def _daily_text(state: PaperState, row: dict[str, Any], fills: list[Fill], bench_equity: float) -> str:
    acct = state.account
    bench_day = bench_equity / state.last_benchmark_equity - 1.0
    queued = "rebalance queued for the next open" if acct.pending is not None else "nothing queued"
    lines = [
        f"{row['date']}  DRY RUN, simulated only  [{state.strategy}]",
        f"  {'Account':<10}{_usd(row['equity']):>12}   day {row['day_return']:+.2%}   since {state.start} {row['total_return']:+.2%}",
        f"  {state.benchmark + ' hold':<10}{_usd(bench_equity):>12}   day {bench_day:+.2%}   since {state.start} {row['benchmark_total_return']:+.2%}",
        f"  Holdings {row['holdings']}   cash ${row['cash']:,.2f}",
    ]
    for f in fills:
        lines.append(f"  Filled at the open: {_fill_text(f)}")
    lines.append(f"  Fees so far ${acct.fees_paid:,.2f} over {acct.trades} trades; {queued}")
    return "\n".join(lines)


def status_text(ledger: Path) -> str:
    state = load_state(ledger)
    a = state.account
    return "\n".join(
        [
            f"Paper account in {ledger}  (DRY RUN: simulated only, no broker connection)",
            f"  Strategy {state.strategy}{' ' + str(state.params) if state.params else ''}, started {state.start} with ${state.initial_cash:,.2f}",
            f"  Last day processed {state.last_date}",
            f"  Account ${state.last_equity:,.2f} ({state.last_equity / state.initial_cash - 1:+.2%}); "
            f"holdings {_holdings(a)}; cash ${a.cash:,.2f}",
            f"  {state.benchmark} buy-and-hold ${state.last_benchmark_equity:,.2f} "
            f"({state.last_benchmark_equity / state.initial_cash - 1:+.2%})",
            f"  Trades {a.trades}, fees ${a.fees_paid:,.2f}, dividends ${a.dividends_received:,.2f}",
        ]
    )
