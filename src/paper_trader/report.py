"""Markdown and console reports comparing strategies with buy-and-hold."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Sequence

import pandas as pd

from .data import Prices
from .engine import CIBC_INVESTORS_EDGE_FEE, BacktestResult, Costs, run_backtest
from .metrics import Summary, summarize, yearly_returns
from .strategies import BuyAndHold, Strategy


def pct(x: float, sign: bool = True) -> str:
    return f"{x:+.1%}" if sign else f"{x:.1%}"


def money(x: float) -> str:
    return f"${x:,.0f}"


def day(ts: pd.Timestamp | None) -> str:
    return ts.date().isoformat() if ts is not None else "not yet"


@dataclass
class Comparison:
    """One strategy and the buy-and-hold benchmark over the same window and costs."""

    result: BacktestResult
    summary: Summary
    before_costs: Summary
    benchmark: Summary
    benchmark_result: BacktestResult

    @property
    def benchmark_label(self) -> str:
        return f"Buy and hold {self.benchmark_result.strategy.symbols[0]}"


def compare(
    strategy: Strategy,
    prices: Prices,
    costs: Costs,
    cash: float,
    start: str | pd.Timestamp | None,
    end: str | pd.Timestamp | None = None,
    benchmark: str = "SPY",
) -> Comparison:
    result = run_backtest(strategy, prices, costs, cash, start, end)
    free = replace(costs, fee_per_trade=0.0, slippage=0.0)
    gross = run_backtest(strategy, prices, free, cash, start, end)
    bench = run_backtest(BuyAndHold(benchmark), prices, costs, cash, start, end)
    return Comparison(result, summarize(result), summarize(gross), summarize(bench, f"buy_hold {benchmark}"), bench)


def console_summary(c: Comparison) -> str:
    s, b, g = c.summary, c.benchmark, c.before_costs
    rows = [
        ("", c.result.strategy.name, b.name),
        ("Period", f"{day(s.start)} to {day(s.end)}", ""),
        ("End value", money(s.end_value), money(b.end_value)),
        ("Total return", pct(s.total_return), pct(b.total_return)),
        ("Average per year", pct(s.cagr), pct(b.cagr)),
        ("Per year before costs", pct(g.cagr), pct(b.cagr)),
        ("Worst drop", pct(s.max_drawdown), pct(b.max_drawdown)),
        ("Trades", str(s.trades), str(b.trades)),
        ("Fees paid", f"${s.fees:,.2f}", f"${b.fees:,.2f}"),
        ("Slippage cost", f"${s.slippage:,.2f}", f"${b.slippage:,.2f}"),
    ]
    w0 = max(len(r[0]) for r in rows)
    w1 = max(len(r[1]) for r in rows)
    lines = [f"{a:<{w0}}  {x:>{w1}}  {y:>12}" for a, x, y in rows]
    diff = s.cagr - b.cagr
    verdict = "beat" if diff > 0 else "trailed"
    lines.append("")
    lines.append(f"After costs, {c.result.strategy.name} {verdict} buy-and-hold by {abs(diff):.1%} a year.")
    lines.append(c.result.strategy.label)
    return "\n".join(lines)


def _summary_table(comps: Sequence[Comparison]) -> list[str]:
    b = comps[0].benchmark
    lines = [
        "| Strategy | End value | Total return | Per year | Per year before costs | vs buy-and-hold, per year | Worst drop | Trades | Fees paid |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        f"| **{comps[0].benchmark_label}** (benchmark) | {money(b.end_value)} | {pct(b.total_return)} | {pct(b.cagr)} | {pct(b.cagr)} | — | {pct(b.max_drawdown)} | {b.trades} | ${b.fees:,.2f} |",
    ]
    for c in comps:
        s, g = c.summary, c.before_costs
        lines.append(
            f"| {c.result.strategy.name} | {money(s.end_value)} | {pct(s.total_return)} | {pct(s.cagr)} | "
            f"{pct(g.cagr)} | **{pct(s.cagr - b.cagr)}** | {pct(s.max_drawdown)} | {s.trades} | ${s.fees:,.2f} |"
        )
    return lines


def _yearly_table(comps: Sequence[Comparison]) -> list[str]:
    bench = comps[0]
    cols = {bench.benchmark_label: yearly_returns(bench.benchmark_result.equity, bench.result.initial_cash)}
    for c in comps:
        cols[c.result.strategy.name] = yearly_returns(c.result.equity, c.result.initial_cash)
    table = pd.DataFrame(cols)
    first, last = comps[0].summary.start, comps[0].summary.end
    lines = ["| Year | " + " | ".join(table.columns) + " |", "|---|" + "---:|" * len(table.columns)]
    for year, row in table.iterrows():
        label = str(year)
        if year == first.year and (first.month, first.day) > (1, 5):
            label += " (part)"
        if year == last.year and (last.month, last.day) < (12, 24):
            label += " (to date)"
        lines.append(f"| {label} | " + " | ".join(pct(v) for v in row) + " |")
    return lines


def _drawdown_lines(comps: Sequence[Comparison]) -> list[str]:
    lines = ["| Strategy | Worst drop | From the high on | To the low on | Back to the high on |", "|---|---:|---|---|---|"]
    b = comps[0].benchmark
    lines.append(f"| {comps[0].benchmark_label} | {pct(b.max_drawdown)} | {day(b.drawdown_peak)} | {day(b.drawdown_trough)} | {day(b.drawdown_recovered)} |")
    for c in comps:
        s = c.summary
        lines.append(f"| {c.result.strategy.name} | {pct(s.max_drawdown)} | {day(s.drawdown_peak)} | {day(s.drawdown_trough)} | {day(s.drawdown_recovered)} |")
    return lines


def _chart(comps: Sequence[Comparison], path: Path) -> bool:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False
    fig, ax = plt.subplots(figsize=(9, 4.5), dpi=120)
    ax.plot(comps[0].benchmark_result.equity, label=f"{comps[0].benchmark_label} (benchmark)", color="black", linewidth=2)
    for c in comps:
        ax.plot(c.result.equity, label=f"{c.result.strategy.name} (example)", linewidth=1.2)
    ax.set_yscale("log")
    from matplotlib.ticker import FuncFormatter, LogLocator

    dollars = FuncFormatter(lambda v, _: f"${v:,.0f}")
    ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 5.0)))
    ax.yaxis.set_major_formatter(dollars)
    ax.yaxis.set_minor_formatter(FuncFormatter(lambda v, _: ""))
    ax.set_ylabel("Account value, USD (log scale)")
    ax.set_title(f"Simulated growth of {money(comps[0].result.initial_cash)} after fees and slippage")
    ax.grid(True, which="both", alpha=0.3)
    ax.legend(loc="upper left", fontsize=8)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    return True


def build_report(
    prices: Prices,
    strategies: Sequence[Strategy],
    costs: Costs = Costs(),
    cash: float = 10_000.0,
    start: str = "2007-01-01",
    recent_years: int = 10,
    capital_levels: Sequence[float] | None = None,
    benchmark: str = "SPY",
    chart_path: Path | None = None,
    chart_link: str | None = None,
) -> str:
    end = prices.index[-1]
    recent_start = (end - pd.DateOffset(years=recent_years)).normalize()
    windows = [("Full period", start), (f"Last {recent_years} years", recent_start)]

    all_comps: dict[str, list[Comparison]] = {}
    for label, w_start in windows:
        all_comps[label] = [compare(s, prices, costs, cash, w_start, None, benchmark) for s in strategies]

    full = all_comps["Full period"]
    fee = f"${costs.fee_per_trade:.2f} per trade"
    fee_note = " (CIBC Investor's Edge online price)" if costs.fee_per_trade == CIBC_INVESTORS_EDGE_FEE else ""
    benchmark_note = " (an S&P 500 ETF)" if benchmark == "SPY" else ""
    out: list[str] = []
    out += [
        "# Sample backtest report",
        "",
        f"Generated {date.today().isoformat()} from daily prices up to {day(end)}. "
        "**Simulation only.** The strategies are textbook examples, not recommendations, "
        "and nothing here is investment advice.",
        "",
        "## Settings",
        "",
        f"- Starting cash: {money(cash)} (USD), whole shares only, leftover cash earns 0%.",
        f"- Fee: {fee}{fee_note}. "
        f"Slippage: {costs.slippage:.2%} worse than the open on every fill. "
        f"Trims and top-ups under {money(costs.min_order_value)} are skipped.",
        "- A strategy decides on a day's close; its trades fill at the next day's open.",
        "- Prices: Yahoo Finance daily data via `yfinance` (no account or key), adjusted so dividends are reinvested "
        "for every strategy and the benchmark alike.",
        f"- Benchmark: buy {benchmark}{benchmark_note} on the first day and hold it, paying the same fee and slippage.",
        "- Not modelled: currency conversion from CAD, taxes, the 15% US tax withheld on dividends, and the cost "
        "of your time.",
        "",
        "The example strategies:",
        "",
    ]
    for strat in strategies:
        out.append(f"- **{strat.name}**: {strat.description} `{strat.describe()}`")
    out.append("")

    for label, w_start in windows:
        comps = all_comps[label]
        s = comps[0].summary
        out += [f"## {label}: {day(s.start)} to {day(s.end)}", ""]
        out += _summary_table(comps)
        out.append("")
        out.append(
            "\"Per year\" is the compounded average yearly return after fees and slippage. "
            "\"Before costs\" reruns the same strategy with no fee and no slippage, to show how much the costs took. "
            "\"Worst drop\" is the largest fall from a high to a later low."
        )
        out.append("")

    if chart_path is not None and _chart(full, chart_path):
        out += [f"## Growth of {money(cash)}, full period", "", f"![Account value over time]({chart_link or chart_path.name})", ""]

    out += ["## Year by year, full period", ""]
    out += _yearly_table(full)
    out += ["", "## Worst drops, full period", ""]
    out += _drawdown_lines(full)
    out.append("")

    out += [
        "## Does the starting amount matter?",
        "",
        (f"The fee is a flat {fee}, so it costs a small account more, as a share of the money, than a large one. "
         if costs.fee_per_trade else "")
        + "Each cell is the strategy's yearly return minus buy-and-hold's over the full period.",
        "",
        "| Starting cash | " + " | ".join(s.name for s in strategies) + " |",
        "|---:|" + "---:|" * len(strategies),
    ]
    if capital_levels is None:
        capital_levels = sorted({5_000, cash, 50_000})  # a small account, this one and a large one
    for level in capital_levels:
        cells = []
        for strat in strategies:
            c = compare(strat, prices, costs, level, start, None, benchmark)
            cells.append(f"{pct(c.summary.cagr - c.benchmark.cagr)} (fees {money(c.summary.fees)})")
        out.append(f"| {money(level)} | " + " | ".join(cells) + " |")
    out.append("")

    out += [
        "## Caveats",
        "",
        "- One historical path. A rule that worked from 2007 to now can stop working, and these rules were "
        "already famous before 2007, so the results are not a forecast.",
        "- The start date matters: the full period begins just before the 2008 crash, which flatters rules "
        "that step aside in downturns. Compare it with the last-10-years table.",
        "- Daily data only; fills at the open with a fixed slippage are an approximation.",
        "- Frequent trading inside a TFSA can lead the CRA to treat gains as business income.",
        "",
    ]
    return "\n".join(out)
