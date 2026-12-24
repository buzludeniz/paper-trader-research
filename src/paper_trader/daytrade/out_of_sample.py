"""The preregistered out-of-sample test: reports/out-of-sample-plan.md.

Five variations of the opening-range breakout run on the training period. The one with
the highest Questrade end value runs again, alone, on the test period, and is compared
with holding SPYM there. The split, the candidates and the way the pick is made are the
plan's, written before this module first ran; nothing here looks at the test period
to choose anything.

Simulation only: past results, not a forecast, not advice. Nothing is bought.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime

import pandas as pd

from ..data import NEW_YORK, load_history
from . import market_hours
from .backtest import BENCHMARK, WATCHLIST, DayBacktest, run_day_backtest, scale_prices
from .fees import FREE, PRESETS, FeePreset, size_trade
from .intraday import bar_end, closed_sessions, load_many
from .orb import OrbParams

TRAIN = (date(2024, 1, 3), date(2025, 6, 30))
TEST = (date(2025, 7, 1), date(2026, 11, 30))
SELECT_BY = "questrade"
CASH = 500.0
TREND_SESSIONS = 20
WATCH60 = [s for s in WATCHLIST if s != BENCHMARK]  # the report's 60-minute watchlist
SIXTY = replace(OrbParams(), range_minutes=60)
LABEL = "Simulation: past results, not a forecast, not advice. Nothing is bought."
PLAN_COMMIT: str | None = None  # the plan had its own commit in the private working history; this repository starts from one commit


@dataclass(frozen=True)
class Candidate:
    letter: str
    rule: str
    params: OrbParams
    watchlist: tuple[str, ...]
    trend_filter: bool = False


CANDIDATES = [
    Candidate("A", "The report's rule: target at twice the risk", SIXTY, tuple(WATCH60)),
    Candidate("B", "Target at once the risk", replace(SIXTY, reward_risk=1.0), tuple(WATCH60)),
    Candidate("C", "Target at three times the risk", replace(SIXTY, reward_risk=3.0), tuple(WATCH60)),
    Candidate("D", "Rule A, only after SPY closed above its 20-session average", SIXTY, tuple(WATCH60), True),
    Candidate("E", "Rule A on the two funds only (XLF, SPYM)", SIXTY, ("XLF", BENCHMARK)),
]


@dataclass
class Inputs:
    """The 60-minute bars (SPYM is SPY scaled to SPYM's price) and SPYM's daily prices, likewise."""

    bars: dict[str, pd.DataFrame]
    bench_daily: pd.DataFrame
    spy_daily: pd.DataFrame
    scale: float


def trend_days(daily: pd.DataFrame, days: list[date], sessions: int = TREND_SESSIONS) -> set[date]:
    """Sessions whose previous session closed above the average of the ``sessions`` closes ending there.

    Only closes before the session count, so the filter is known before it opens.
    """
    close = daily["Close"].astype(float)
    above = (close > close.rolling(sessions).mean()).shift(1, fill_value=False).astype(bool)
    known = dict(zip(pd.DatetimeIndex(above.index).date, above))
    return {d for d in days if known.get(d, False)}


def run_candidate(c: Candidate, inp: Inputs, fees: FeePreset, period: tuple[date, date]) -> DayBacktest:
    days = None
    if c.trend_filter:
        days = trend_days(inp.spy_daily, [d.date() for d in pd.DatetimeIndex(inp.spy_daily.index)])
    return run_day_backtest(inp.bars, inp.bars[BENCHMARK], fees, 60, CASH, list(c.watchlist), c.params,
                            start=period[0], end=period[1], bench_daily=inp.bench_daily, trade_days=days)


def pick(train: dict[str, DayBacktest]) -> str:
    """The plan's selection: the highest end value on the training period (a tie goes to the earlier letter)."""
    return max(sorted(train), key=lambda k: (train[k].end_value, -ord(k)))


def open_to_close(daily: pd.DataFrame, days: list[date], fees: FeePreset, cash: float = CASH) -> pd.Series:
    """Baseline G: buy SPYM at each session's official open and sell at its close, sized like the rule.

    It holds nothing overnight, so it gets no dividends.
    """
    d = daily.copy()
    d.index = pd.DatetimeIndex(d.index).date
    equity, values = float(cash), []
    for day in days:
        if day in d.index:
            size = size_trade(equity, float(d.at[day, "Open"]), fees)
            if size.shares > 0:
                bought = size.shares * size.price
                sold = size.shares * fees.sell_price(float(d.at[day, "Close"]))
                equity += sold - bought - 2 * fees.per_trade - fees.fx * (bought + sold)
        values.append(equity)
    return pd.Series(values, index=days, name="open_to_close")


def overnight_and_daytime(daily: pd.DataFrame, start: date, end: date) -> dict[str, float]:
    """A fund's return split into close-to-next-open (with dividends, before tax) and open-to-close."""
    d = daily.loc[pd.Timestamp(start):pd.Timestamp(end)]
    o, c, dv = d["Open"].astype(float), d["Close"].astype(float), d["Dividends"].astype(float)
    daytime = float((c / o).prod())
    overnight = float(((o + dv) / c.shift(1)).iloc[1:].prod())
    return {"overnight": overnight - 1, "daytime": daytime - 1, "both": overnight * daytime - 1,
            "sessions": len(d), "start": d.index[0].date(), "end": d.index[-1].date()}


@dataclass
class Result:
    train: dict[str, DayBacktest]  # every candidate, at the selection preset
    chosen: str
    test: dict[str, DayBacktest]  # the pick, at every preset and before costs
    test_all: dict[str, DayBacktest]  # every candidate, at the selection preset (shown, not used)
    baseline: dict[str, dict[str, pd.Series]]  # period -> preset -> account
    split: dict[str, float]
    scale: float  # SPY to SPYM

    def beats(self) -> dict[str, bool]:
        return {k: bt.end_value > bt.hold_end_value for k, bt in self.test.items()}

    def success(self) -> bool:
        """The plan's bar: above the hold at Questrade and at one other preset, after fees."""
        b = self.beats()
        return b[SELECT_BY] and any(b[k] for k in PRESETS if k != SELECT_BY)


def run(inp: Inputs) -> Result:
    letters = {c.letter: c for c in CANDIDATES}
    select = PRESETS[SELECT_BY]
    train = {k: run_candidate(c, inp, select, TRAIN) for k, c in letters.items()}
    chosen = pick(train)
    test = {key: run_candidate(letters[chosen], inp, fees, TEST) for key, fees in [*PRESETS.items(), ("free", FREE)]}
    test_all = {k: (test[SELECT_BY] if k == chosen else run_candidate(c, inp, select, TEST))
                for k, c in letters.items()}
    baseline = {name: {key: open_to_close(inp.bench_daily, bts[chosen].days, fees)
                       for key, fees in [*PRESETS.items(), ("free", FREE)]}
                for name, bts in (("train", train), ("test", test_all))}
    first = train[chosen].days[0]
    last = test[SELECT_BY].days[-1]
    return Result(train, chosen, test, test_all, baseline, overnight_and_daytime(inp.spy_daily, first, last),
                  inp.scale)


def check_prices_reach_the_end(hourly: dict[str, pd.DataFrame], daily: dict[str, pd.DataFrame]) -> None:
    """Raise an error if a symbol's prices stop before the test period does, or are missing.

    That happens when a download fails and older saved prices stand in. The hold would lose later dividends, a rule or
    baseline G would sit out the last sessions, and SPYM's scale would come from another day: not the plan's test.
    """
    close = pd.Timestamp(market_hours.session_close(TEST[1]))
    short = []
    for s in [*WATCH60, "SPY"]:
        end = bar_end(hourly[s].index[-1], 60) if s in hourly and len(hourly[s]) else None
        if end is None or end < close:
            short.append(f"{s} hourly ({'none' if end is None else f'to {end:%d %b %Y, %H:%M}'})")
    for s, df in daily.items():
        if df.empty or df.index[-1].date() < TEST[1]:
            short.append(f"{s} daily ({'none' if df.empty else f'to {df.index[-1]:%d %b %Y}'})")
    if short:
        raise ValueError(
            f"No out-of-sample report: the test period runs to the close of {TEST[1]:%d %b %Y}, and these prices stop "
            f"earlier: {', '.join(short)}. Run it again without --offline when Yahoo can be reached."
        )


def load_inputs(refresh: bool | str = "auto", loader=None, daily_loader=None, now: datetime | None = None) -> Inputs:
    """The cached 60-minute bars and daily prices (downloading only what is missing or stale).

    They must all reach the end of the test period: see check_prices_reach_the_end.
    """
    loader = loader or load_many
    daily_loader = daily_loader or load_history
    now = now or datetime.now(NEW_YORK)
    bars = closed_sessions(loader(WATCH60, "60m", refresh=refresh), now)
    spy60 = closed_sessions(loader(["SPY"], "60m", refresh=refresh), now)
    spy_daily = daily_loader("SPY", refresh=refresh)
    spym_daily = daily_loader(BENCHMARK, refresh=refresh)
    check_prices_reach_the_end(bars | spy60, {"SPY": spy_daily, BENCHMARK: spym_daily})
    both = spy_daily.index.intersection(spym_daily.index)
    scale = float(spym_daily.at[both[-1], "Close"]) / float(spy_daily.at[both[-1], "Close"])
    bars[BENCHMARK] = scale_prices(spy60["SPY"], scale)
    return Inputs(bars, scale_prices(spy_daily, scale), spy_daily, scale)


# -- the report -------------------------------------------------------------------------------


def _usd(x: float) -> str:
    return f"-${-x:,.2f}" if x < 0 else f"${x:,.2f}"


def _span(bt: DayBacktest) -> str:
    return f"{bt.days[0]:%d %b %Y} to {bt.days[-1]:%d %b %Y}, {len(bt.days)} sessions"


def report(r: Result, made: date | None = None, plan_commit: str | None = PLAN_COMMIT) -> str:
    letters = {c.letter: c for c in CANDIDATES}
    q = PRESETS[SELECT_BY].label
    pick_bt = r.test[SELECT_BY]
    planned = (
        f"committed (commit {plan_commit}) before any of this ran"
        if plan_commit
        else "written before any of this ran (this repository starts from a single commit, so its history can't show that order)"
    )
    out = [
        "# Out-of-sample test: results",
        "",
        f"Made {(made or date.today()):%d %b %Y}. {LABEL}",
        "",
        f"The plan, the split and the candidates are in [out-of-sample-plan.md](out-of-sample-plan.md),"
        f" {planned}. $500 at the start of each period. SPYM is SPY's hourly bars and daily"
        f" prices scaled to SPYM's price (×{r.scale:.5f}), because SPYM's own hourly history on Yahoo has a gap.",
        "",
        f"## 1. Training period: choosing the rule ({_span(r.train['A'])})",
        "",
        f"All five candidates under {q}. The SPYM hold over the same sessions ends at"
        f" {_usd(r.train['A'].hold_end_value)} ({r.train['A'].stats()['hold_return']:+.1%}).",
        "",
        "| | Rule | End value | Return | Trades | Won |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for k, bt in r.train.items():
        s = bt.stats()
        mark = " **(the pick)**" if k == r.chosen else ""
        out.append(f"| {k}{mark} | {letters[k].rule} | {_usd(s['end_value'])} | {s['total_return']:+.1%} | "
                   f"{s['trades']} | {s['win_rate']:.0%} |")
    out += [
        "",
        f"The pick is **{r.chosen}**, the highest end value under {q}.",
        "",
        f"## 2. Test period: the pick alone ({_span(pick_bt)})",
        "",
        "| Fees | Rule end value | Rule return | SPYM hold | Hold return | Above the hold? |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for key, bt in r.test.items():
        s = bt.stats()
        out.append(f"| {bt.fees.label} | {_usd(s['end_value'])} | {s['total_return']:+.1%} | "
                   f"{_usd(s['hold_end_value'])} | {s['hold_return']:+.1%} | {'yes' if r.beats()[key] else 'no'} |")
    verdict = ("The pick ended above the hold under Questrade and another fee preset: the plan's bar is met."
               if r.success() else
               "The pick did not end above the hold under Questrade and another fee preset: the plan's bar is not "
               "met. Per the plan, no further variants are tried (see [verdict.md](verdict.md)).")
    out += ["", f"**{verdict}**", "",
            "The hold keeps SPYM's dividends after the 15% US withholding a TFSA can't recover, and is valued at the "
            "last official close without being sold.", "",
            f"## 3. Every candidate on the test period (shown for transparency; the verdict rests on the pick)", "",
            f"Under {q}. The SPYM hold ends at {_usd(pick_bt.hold_end_value)} "
            f"({pick_bt.stats()['hold_return']:+.1%}).", "",
            "| | Rule | End value | Return | Trades |", "|---|---|---:|---:|---:|"]
    for k, bt in r.test_all.items():
        s = bt.stats()
        out.append(f"| {k} | {letters[k].rule} | {_usd(s['end_value'])} | {s['total_return']:+.1%} | {s['trades']} |")
    out += ["", "## 4. Baseline G: SPYM bought at every open and sold at every close", "",
            "No rule at all: the daytime part of the market's return, with the same costs and sizing.", "",
            "| Fees | Training end value | Test end value |", "|---|---:|---:|"]
    for key in r.baseline["train"]:
        label = PRESETS[key].label if key in PRESETS else FREE.label
        out.append(f"| {label} | {_usd(r.baseline['train'][key].iat[-1])} | {_usd(r.baseline['test'][key].iat[-1])} |")
    s = r.split
    out += ["", f"## 5. Where SPY's return came from, {s['start']:%d %b %Y} to {s['end']:%d %b %Y}", "",
            f"Over {s['sessions']} sessions, from Yahoo's daily prices, before costs and tax:", "",
            "| Part | Return |", "|---|---:|",
            f"| Overnight (each close to the next open, dividends included) | {s['overnight']:+.1%} |",
            f"| Daytime (each open to its close) | {s['daytime']:+.1%} |",
            f"| Both | {s['both']:+.1%} |", "",
            "A day trader is out of the market overnight, so the most a day trader could have had from the S&P 500 "
            "itself is the daytime part, before costs.", ""]
    return "\n".join(out)
