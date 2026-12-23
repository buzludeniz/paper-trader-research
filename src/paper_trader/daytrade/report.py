"""The day-trade backtest and Monte Carlo report, per fee preset, against holding SPYM."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

import pandas as pd

from . import montecarlo
from .backtest import BENCHMARK, DIVIDEND_KEPT, WATCHLIST, DayBacktest, run_day_backtest, scale_prices
from .fees import FREE, PRESETS
from .intraday import stamp
from .orb import LABEL, OrbParams, day_bars


@dataclass
class Variant:
    """One backtest window: bar length, the matching opening range, and its bars."""

    name: str
    bar_minutes: int
    params: OrbParams
    bars: dict[str, pd.DataFrame]
    bench: pd.DataFrame
    note: str = ""
    #: The benchmark's daily Open, Close and Dividends: its official prices and its payouts.
    daily: pd.DataFrame | None = None


def data_stamp(v: Variant) -> dict:
    """The newest bar the window's backtest saw (the benchmark's bars included)."""
    bars = dict(v.bars)
    if not any(df is v.bench for df in bars.values()):
        bars[f"{BENCHMARK} (from SPY)"] = v.bench
    return stamp(bars, v.bar_minutes)


def run_variant(v: Variant, cash: float, watchlist: list[str]) -> dict[str, DayBacktest]:
    out = {}
    for key, fees in [*PRESETS.items(), ("free", FREE)]:
        out[key] = run_day_backtest(v.bars, v.bench, fees, v.bar_minutes, cash, watchlist, v.params,
                                    bench_daily=v.daily)
    return out


def last_bench_close(v: Variant, day: date) -> float:
    """The benchmark's close on ``day``: the official one when the daily prices have it."""
    if v.daily is not None:
        hit = v.daily[pd.DatetimeIndex(v.daily.index).date == day]
        if len(hit):
            return float(hit["Close"].iat[-1])
    return float(day_bars(v.bench, day)["Close"].iat[-1])


def hold_sale_cost(v: Variant, bt: DayBacktest) -> float:
    """What selling the hold at the last close would cost: the fee, slippage and conversion."""
    if bt.hold_shares == 0:
        return 0.0
    px = last_bench_close(v, bt.days[-1])
    sold = bt.hold_shares * bt.fees.sell_price(px)
    return bt.fees.per_trade + bt.hold_shares * px - sold + bt.fees.fx * sold


def usd(x: float, places: int = 2) -> str:
    """Dollars with the sign in front: -$14.83."""
    return f"{'-' if x < 0 else ''}${abs(x):,.{places}f}"


def results_table(results: dict[str, DayBacktest]) -> str:
    rows = [
        "| Fees | End value | Return | SPYM hold | Trades | Won | Avg win | Avg loss | Commissions | Conversion | Worst drop |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, bt in results.items():
        s = bt.stats()
        n = s["trades"]
        win = f"{s['win_rate']:.0%}" if n else "-"
        gain = f"{usd(s['avg_gain'])} ({s['avg_gain_pct']:+.2%})" if n and s["win_rate"] > 0 else "-"
        loss = f"{usd(s['avg_loss'])} ({s['avg_loss_pct']:+.2%})" if n and s["win_rate"] < 1 else "-"
        rows.append(
            f"| {bt.fees.label} | {usd(s['end_value'])} | {s['total_return']:+.1%} | "
            f"{usd(s['hold_end_value'])} ({s['hold_return']:+.1%}) | {n} | {win} | {gain} | {loss} | "
            f"{usd(s['commissions'])} | {usd(s['conversion'])} | {s['worst_drop']:.1%} |"
        )
    return "\n".join(rows)


def hold_note(v: Variant, results: dict[str, DayBacktest]) -> str:
    """How the SPYM column was valued: official closes, dividends kept, and the sale it leaves out."""
    priced = [(results[k].fees.label.split(" (")[0], results[k]) for k in PRESETS]
    sale = ", ".join(f"{usd(hold_sale_cost(v, bt))} at {name}" for name, bt in priced)
    if v.daily is None:
        return (f"The SPYM column is valued at the last intraday bar's close, and **without dividends**: this run "
                f"had no daily {BENCHMARK} prices. Selling it at the end would cost {sale}.")
    divs = ", ".join(f"{usd(bt.hold_dividends)} at {name}" for name, bt in priced)
    newest = v.daily.index.max()
    behind = (f" The daily prices stop on {newest:%d %b %Y}: later sessions use the last intraday bar's close, "
              f"without dividends." if newest < pd.Timestamp(priced[0][1].days[-1]) else "")
    return (f"The SPYM column is valued at each official close and keeps SPYM's dividends after the "
            f"{1 - DIVIDEND_KEPT:.0%} US withholding a TFSA can't recover (converted where the preset converts): "
            f"{divs}.{behind} It is not sold at the end; selling at the last close would cost {sale}.")


def variant_section(v: Variant, results: dict[str, DayBacktest], cash: float, paths: int) -> str:
    any_bt = next(iter(results.values()))
    days = any_bt.days
    free = results["free"].stats()
    exits = ", ".join(f"{k} {n}" for k, n in sorted(free["exits"].items()))
    parts = [
        f"## {v.name}",
        "",
        f"{len(days)} sessions, {days[0]:%d %b %Y} to {days[-1]:%d %b %Y}. ${cash:,.0f} to start. "
        f"Watchlist: {', '.join(any_bt.watchlist)}. {v.note}".rstrip(),
        "",
        f"Yahoo Finance bars through yfinance. {data_stamp(v)['shown']}",
        "",
        results_table(results),
        "",
        f"Before costs the rule made {free['trades']} trades and won {free['win_rate']:.0%} of them "
        f"(exits: {exits}); the average trade made {free['avg_trade_pct']:+.2%} of the account.",
        "",
        hold_note(v, results),
        "",
        f"### Monte Carlo ({paths:,} paths). {montecarlo.LABEL}",
        "",
    ]
    for key in PRESETS:
        bt = results[key]
        parts += [f"**{bt.fees.label}**", "", montecarlo.table(montecarlo.simulate(bt, paths=paths), cash), ""]
    return "\n".join(parts)


def build(variants: list[Variant], cash: float = 500.0, watchlist: list[str] | None = None,
          paths: int = 10_000, today: date | None = None) -> tuple[str, dict[str, dict[str, DayBacktest]]]:
    watchlist = watchlist or WATCHLIST
    all_results = {}
    sections = []
    for v in variants:
        res = run_variant(v, cash, [s for s in watchlist if s in v.bars])
        all_results[v.name] = res
        sections.append(variant_section(v, res, cash, paths))
    head = [
        "# Day-trade backtest: 30-minute opening-range breakout",
        "",
        f"Made {(today or date.today()):%d %b %Y}. Simulation only: no broker, no real orders. {LABEL}",
        "",
        "**The rule.** Take the high and low of the first 30 minutes. Buy at the next bar's open after the "
        "first bar that closes above that high. Stop at the range low, target at twice the risk, sell at the "
        "close if neither is hit. One trade a day, none in the last hour.",
        "",
        "**Costs.** Each preset's fee on the buy and the sale, conversion where it applies, and slippage of "
        "0.05% or one cent a share (whichever is more) on every market fill. The account keeps both fees plus "
        "2% back as a buffer and buys whole shares with the rest. The SPYM column buys whole SPYM shares at "
        "the first open with the same costs, holds them and keeps the dividends after tax.",
        "",
        "**No look-ahead.** A signal uses only bars that have finished; the fill is the open of the bar after "
        "it; the stop and target are fixed at the fill. Sessions follow the NYSE calendar (holidays, 1 p.m. "
        "closes and the one-off closures since 2001), which matches every one of SPY's daily sessions on "
        "Yahoo from 2001 on. A day worked out by hand is replayed to the cent in tests/test_daytrade_accuracy.py.",
        "",
        "**Monte Carlo.** Each of the paths draws trading sessions at random, with replacement, from the "
        "window. A drawn session repeats the rule's trade that day as a return on the shares (or nothing, "
        "on a day without a signal), and the preset's dollar fees are charged on every simulated trade. "
        "An account too small to pay the fees and buy a share stops trading.",
        "",
        "**Past results, not a promise.** The windows are short, and the watchlist was picked today from "
        "stocks that are liquid now, which can flatter a backtest. The Monte Carlo only reshuffles the same "
        "sessions: it cannot show a market the window didn't have.",
        "",
    ]
    return "\n".join(head + sections + LIMITS), all_results


#: What the simulation leaves out, said once at the end of the report.
LIMITS = [
    "## What this simulation can't capture",
    "",
    "- **The real spread and the queue.** Slippage is a flat 0.05% or one cent a share. A thin stock, a fast "
    "open or a news spike can cost more; a patient limit order can cost less.",
    "- **What happens inside a bar.** Only each bar's open, high, low and close are known. When a bar reaches "
    "both the stop and the target the stop is assumed first, and a stop fills at the stop price (less "
    "slippage) unless the next bar opens through it.",
    "- **The time between the signal and the order.** The fill is the next bar's open, at once. A person "
    "reading an alert fills later, at another price.",
    "- **Halts, partial fills and rejected orders.** Every order fills in full.",
    "- **Hindsight in the watchlist.** The stocks were picked in November 2026 because they are liquid and "
    "cheap now. A stock that fell out of favour or was delisted earlier isn't in the test.",
    "- **Yahoo's data.** Bars are free and unaudited: the hourly history misses 13 and 14 July 2026, has one bar "
    "on 30 January 2026, starts at 13:30 on 2 February 2026, and leaves out the 12:30 to 13:00 bar on early-"
    "close days (the rule then sells at the last bar there is). SPYM's own hourly history has a long gap, so the "
    "two-year window follows SPY scaled to SPYM's price.",
    "- **Taxes and the account.** Gains are untaxed, as in a TFSA, but frequent trading in a TFSA can be "
    "treated by the CRA as business income and taxed. Currency rates are fixed at a 1.5% charge each way; "
    "real CAD/USD moves are left out.",
    "- **The future.** These are past sessions. Nothing here says what the next ones will do.",
    "",
]


def default_variants(bars30: dict[str, pd.DataFrame], bars60: dict[str, pd.DataFrame],
                     spy60: pd.DataFrame | None, spym_daily: pd.DataFrame | None = None,
                     spy_daily: pd.DataFrame | None = None) -> list[Variant]:
    """The 30-minute window (SPYM itself) and the two-year 60-minute one (SPY at SPYM's price).

    ``spym_daily`` and ``spy_daily`` (data.load_history) give the hold its official
    closes and dividends; without them the hold has neither (and the report says so).
    """
    out = []
    if bars30 and BENCHMARK in bars30:
        out.append(Variant("30-minute bars, last 60 days (the rule as specified)", 30, OrbParams(30),
                           bars30, bars30[BENCHMARK], daily=spym_daily))
    if bars60 and spy60 is not None and BENCHMARK in bars30:
        scale = float(bars30[BENCHMARK]["Close"].iat[-1]) / float(spy60["Close"].iat[-1])
        out.append(Variant(
            "60-minute bars, last 2 years (a longer check with a 60-minute range)", 60, replace(OrbParams(), range_minutes=60),
            bars60, scale_prices(spy60, scale),
            "Yahoo keeps 30-minute bars for 60 days only, so this check uses the first hour as the range. "
            "SPYM's own hourly history has a gap, so the SPYM column follows SPY (its prices and dividends) "
            "scaled to SPYM's price.",
            daily=None if spy_daily is None else scale_prices(spy_daily, scale),
        ))
    return out
