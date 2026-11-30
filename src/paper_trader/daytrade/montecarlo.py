"""Monte Carlo on the backtest's past trades: resampled past results, not a forecast.

Each simulated path starts with the account's cash and draws trading sessions at
random, with replacement, from the backtest. A session where the rule traded repeats
that trade's return on the shares (after slippage and conversion); a session without
a signal changes nothing. The per-session returns are the rule's own (``rule_returns``),
so sessions the backtest account could no longer afford still count. Commissions are charged in dollars on each simulated trade, because a
flat $6.95 weighs more as the account shrinks. Drawing whole sessions keeps the rule's
real trade frequency.

Holding SPYM is resampled on the same drawn sessions, so the two columns face the
same luck.

Limits, said plainly: the paths can only recombine what already happened in the
backtest window. Streaks, a crash or a regime the window didn't contain don't appear.
Whole-share rounding is ignored here (a few dollars on $500).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .backtest import DayBacktest
from .fees import CUSHION

LABEL = "Resampled past results, not a forecast."
HORIZONS = {"1 week": 5, "1 month": 21, "3 months": 63}
SEED = 2026  # every report and the replay page use these same draws


@dataclass(frozen=True)
class Outcome:
    horizon: str
    sessions: int
    p_below_start: float
    p5: float
    median: float
    p95: float
    hold_p_below_start: float
    hold_median: float
    hold_p5: float
    hold_p95: float


def draw_sessions(n: int, paths: int, longest: int, seed: int) -> np.ndarray:
    """Which backtest session each path repeats at each step: shape (paths, longest).

    The same seed gives the same draws for every preset, so presets face the same luck.
    The replay page (view.py) embeds these draws and recomputes the paths from them.
    """
    return np.random.default_rng(seed).integers(0, n, size=(paths, longest))


def simulate(
    bt: DayBacktest,
    horizons: dict[str, int] = HORIZONS,
    paths: int = 10_000,
    seed: int = SEED,
    cash: float | None = None,
) -> list[Outcome]:
    cash = float(bt.cash if cash is None else cash)
    fees = bt.fees
    n = len(bt.days)
    if n == 0:
        raise ValueError("The backtest has no sessions to resample")
    trade_r = bt.rule_returns.reindex(bt.days).to_numpy(dtype=float)
    hold_r = bt.hold_returns.reindex(bt.days).to_numpy(dtype=float)

    longest = max(horizons.values())
    draws = draw_sessions(n, paths, longest, seed)

    equity = np.full(paths, cash)
    invested_hold = (cash - fees.per_trade) / (1 + fees.fx)
    hold_left = cash - fees.per_trade - invested_hold * (1 + fees.fx)
    hold_growth = np.ones(paths)
    marks = {}
    for step in range(longest):
        j = draws[:, step]
        r = trade_r[j]
        trades = ~np.isnan(r)
        amount = np.maximum(equity - (2 * fees.per_trade + CUSHION * equity), 0.0)
        can = trades & (amount > 0)
        equity = np.where(can, equity + amount * np.nan_to_num(r) - 2 * fees.per_trade, equity)
        hold_growth *= 1 + hold_r[j]
        for name, h in horizons.items():
            if step + 1 == h:
                marks[name] = (equity.copy(), hold_left + invested_hold * hold_growth)

    out = []
    for name, h in horizons.items():
        acct, hold = marks[name]
        out.append(
            Outcome(
                horizon=name,
                sessions=h,
                p_below_start=float((acct < cash).mean()),
                p5=float(np.percentile(acct, 5)),
                median=float(np.median(acct)),
                p95=float(np.percentile(acct, 95)),
                hold_p_below_start=float((hold < cash).mean()),
                hold_median=float(np.median(hold)),
                hold_p5=float(np.percentile(hold, 5)),
                hold_p95=float(np.percentile(hold, 95)),
            )
        )
    return out


def chance(p: float) -> str:
    """A share of paths, without rounding 99.6% up to "100%" or 0.4% down to "0%"."""
    if 0.995 <= p < 1.0:
        return ">99%"
    if 0.0 < p < 0.005:
        return "<1%"
    return f"{p:.0%}"


def table(outcomes: list[Outcome], cash: float) -> str:
    lines = [
        f"| After | Chance below ${cash:,.0f} | 5th pct | Median | 95th pct | SPYM hold: below ${cash:,.0f} | SPYM median |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for o in outcomes:
        lines.append(
            f"| {o.horizon} ({o.sessions} sessions) | {chance(o.p_below_start)} | ${o.p5:,.0f} | ${o.median:,.0f} | "
            f"${o.p95:,.0f} | {chance(o.hold_p_below_start)} | ${o.hold_median:,.0f} |"
        )
    return "\n".join(lines)
