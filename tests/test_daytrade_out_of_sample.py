"""The preregistered out-of-sample test follows its plan, and its pieces add up by hand. No network."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from paper_trader.daytrade import out_of_sample as oos
from paper_trader.daytrade.backtest import run_day_backtest
from paper_trader.daytrade.fees import PRESETS

from .daytrade_helpers import breakout_day, flat_day

PLAN = Path(__file__).resolve().parents[1] / "reports" / "out-of-sample-plan.md"


def daily(rows: list[tuple[float, float, float]], start: str = "2026-11-02") -> pd.DataFrame:
    """{Open, Close, Dividends} on consecutive business days."""
    idx = pd.bdate_range(start, periods=len(rows), name="Date")
    return pd.DataFrame(rows, columns=["Open", "Close", "Dividends"], index=idx)


def test_the_code_follows_the_written_plan():
    plan = PLAN.read_text()
    assert "**Train:** 2024-01-03 to 2025-06-30" in plan and oos.TRAIN == (date(2024, 1, 3), date(2025, 6, 30))
    assert "**Test:** 2025-07-01 to 2026-11-30" in plan and oos.TEST == (date(2025, 7, 1), date(2026, 11, 30))
    assert oos.SELECT_BY == "questrade" and oos.CASH == 500.0
    c = {x.letter: x for x in oos.CANDIDATES}
    assert [x.letter for x in oos.CANDIDATES] == ["A", "B", "C", "D", "E"]
    assert {k: x.params.reward_risk for k, x in c.items()} == {"A": 2.0, "B": 1.0, "C": 3.0, "D": 2.0, "E": 2.0}
    assert all(x.params.range_minutes == 60 and x.params.no_entry_last_minutes == 60 for x in oos.CANDIDATES)
    assert [k for k, x in c.items() if x.trend_filter] == ["D"]
    assert c["E"].watchlist == ("XLF", "SPYM")
    assert c["A"].watchlist == ("XLF", "F", "T", "PFE", "INTC", "SOFI", "AAL", "SNAP", "NIO")
    assert oos.TREND_SESSIONS == 20


def test_the_trend_filter_uses_only_closes_before_the_session():
    closes = [100.0 + k for k in range(25)]  # rising: every session after the 20th is above its average
    d = daily([(c, c, 0.0) for c in closes])
    days = [x.date() for x in d.index]
    allowed = oos.trend_days(d, days)
    assert days[:20] == sorted(set(days[:20]) - allowed)  # no 20-close average before the 21st session
    assert allowed == set(days[20:])
    crashed = d.copy()
    crashed.iloc[22, crashed.columns.get_loc("Close")] = 1.0  # a crash on day 22 only
    after = oos.trend_days(crashed, days)
    assert days[22] in after  # the day's own close can't stop it trading that day
    assert days[23] not in after  # the next session knows about it


def test_the_pick_is_the_best_training_end_value_and_a_tie_goes_to_the_earlier_letter():
    bt = lambda v: SimpleNamespace(end_value=v)  # noqa: E731
    assert oos.pick({"A": bt(400), "B": bt(450), "C": bt(300), "D": bt(449.99), "E": bt(10)}) == "B"
    assert oos.pick({"A": bt(400), "B": bt(450), "C": bt(450), "D": bt(1), "E": bt(1)}) == "B"


def test_baseline_g_buys_each_open_and_sells_each_close():
    d = daily([(85.00, 86.10, 0.50)])
    got = oos.open_to_close(d, [d.index[0].date()], PRESETS["questrade"])
    # 490 / 85.0425 -> 5 shares; sold at 86.10 - 0.04305; no dividend (nothing held overnight)
    assert round(got.iat[-1], 5) == round(500 - 5 * 85.0425 + 5 * (86.10 - 0.04305), 5) == 505.07225
    cibc = oos.open_to_close(d, [d.index[0].date()], PRESETS["cibc"]).iat[-1]
    assert round(cibc, 5) == round(500 - 5 * 85.0425 + 5 * (86.10 - 0.04305) - 13.90, 5)


def test_the_split_of_a_funds_return_into_overnight_and_daytime():
    d = daily([(100, 101, 0), (102, 103, 1), (103, 102, 0)])
    s = oos.overnight_and_daytime(d, d.index[0].date(), d.index[-1].date())
    assert s["daytime"] == pytest.approx(101 / 100 * 103 / 102 * 102 / 103 - 1)
    assert s["overnight"] == pytest.approx((102 + 1) / 101 * 103 / 103 - 1)
    assert s["both"] == pytest.approx((1 + s["overnight"]) * (1 + s["daytime"]) - 1)
    assert s["sessions"] == 3


def test_sitting_out_a_session_means_no_trade_there_and_the_same_hold():
    days = [date(2026, 11, 23), date(2026, 11, 24)]
    bars = {"AAA": pd.concat([breakout_day(x) for x in days]), "SPYM": pd.concat([flat_day(x, 80.0) for x in days])}
    every = run_day_backtest(bars, bars["SPYM"], PRESETS["questrade"], 30, 500.0, ["AAA"])
    some = run_day_backtest(bars, bars["SPYM"], PRESETS["questrade"], 30, 500.0, ["AAA"], trade_days={days[1]})
    assert [t.day for t in every.trades] == days and [t.day for t in some.trades] == [days[1]]
    assert np.isnan(some.rule_returns.iloc[0]) and not np.isnan(some.rule_returns.iloc[1])
    assert some.hold_equity.tolist() == every.hold_equity.tolist()
