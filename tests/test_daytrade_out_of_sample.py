"""The preregistered out-of-sample test follows its plan, and its pieces add up by hand. No network."""

import sys
from datetime import date
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from paper_trader.cli import main
from paper_trader.data import load_history
from paper_trader.daytrade import out_of_sample as oos
from paper_trader.daytrade.backtest import run_day_backtest
from paper_trader.daytrade.fees import PRESETS

from .conftest import history, write_cache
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


@pytest.fixture
def saved(cache_dir) -> Path:
    """A cache for oos: three sessions of the training period and the last three of the test period."""
    days = [date(2025, 6, d) for d in (26, 27, 30)] + [date(2026, 11, d) for d in (25, 27, 30)]
    (cache_dir / "intraday").mkdir()
    for sym in [*oos.WATCH60, "SPY"]:
        bars = pd.concat([flat_day(d, n=4 if d.day == 27 and d.month == 11 else 7, minutes=60) for d in days])
        bars.to_csv(cache_dir / "intraday" / f"{sym}_60m.csv")
    closes = np.linspace(500, 700, len(pd.bdate_range("2025-05-01", "2026-11-30")))
    write_cache(cache_dir, SPY=history(closes, "2025-05-01"), SPYM=history(closes / 8, "2025-05-01"))
    return cache_dir


def cut(path: Path, rows: int) -> None:
    path.write_text("".join(path.read_text().splitlines(keepends=True)[:-rows]))


def test_prices_that_reach_the_end_of_the_test_period_make_a_report(saved, tmp_path):
    out = tmp_path / "oos.md"
    assert main(["oos", "--offline", "--out", str(out)]) == 0
    assert "to 30 Nov 2026, 3 sessions" in out.read_text()


@pytest.mark.parametrize("name, rows, says", [
    ("SPY.csv", 1, "SPY daily (to 27 Nov 2026)"),
    ("SPYM.csv", 6, "SPYM daily (to 20 Nov 2026)"),
    ("intraday/F_60m.csv", 7, "F hourly (to 27 Nov 2026, 13:00)"),
    ("intraday/SPY_60m.csv", 3, "SPY hourly (to 30 Nov 2026, 13:30)"),  # saved while the market was open
])
def test_prices_that_end_before_the_test_period_does_make_no_report(saved, tmp_path, name, rows, says):
    """The hold, the pick and SPYM's scale would all follow from other days than the plan's."""
    out = tmp_path / "oos.md"
    out.write_text("the last good report")
    cut(saved / name, rows)
    with pytest.raises(ValueError, match="30 Nov 2026") as stop:
        main(["oos", "--offline", "--out", str(out)])
    assert f": {says}." in str(stop.value)  # it names these prices and no others
    assert out.read_text() == "the last good report"


def test_the_check_passes_only_prices_that_reach_the_last_close():
    """Each symbol cut at each of its bars around the end of the period, while the others go on after it."""
    sessions = [(date(2026, 11, 27), 4), (date(2026, 11, 30), 7), (date(2026, 12, 1), 7)]
    hourly = pd.concat([flat_day(d, n=n, minutes=60) for d, n in sessions])
    bars = dict.fromkeys([*oos.WATCH60, "SPY"], hourly)
    days = dict.fromkeys(["SPY", "SPYM"], history(np.full(30, 5.0), "2026-11-02"))
    cuts = [(f"{s} hourly", bars | {s: hourly[:n]}, days, n >= 4 + 7) for s in bars for n in range(len(hourly) + 1)]
    cuts += [(f"{s} daily", bars, days | {s: df[:n]}, n >= 21) for s, df in days.items() for n in range(len(df) + 1)]
    for what, b, d, whole in cuts:  # 30 Nov is the 21st weekday of the month
        if whole:
            oos.check_prices_reach_the_end(b, d)
        else:
            with pytest.raises(ValueError, match=rf"stop earlier: {what} \([^()]*\)\. "):
                oos.check_prices_reach_the_end(b, d)


@pytest.mark.parametrize("sym", ["NIO", "SPY"])
def test_a_symbol_without_hourly_bars_makes_no_report(saved, tmp_path, sym):
    (saved / "intraday" / f"{sym}_60m.csv").unlink()
    with pytest.raises(ValueError, match=rf": {sym} hourly \(none\)\."):
        main(["oos", "--offline", "--out", str(tmp_path / "oos.md")])


def test_a_failed_download_with_old_saved_prices_makes_no_report(saved, yahoo_down):
    cut(saved / "SPY.csv", 6)
    cut(saved / "SPYM.csv", 6)
    hourly = lambda symbols, interval, refresh: oos.load_many(symbols, interval, refresh=False)  # noqa: E731
    with pytest.raises(ValueError, match=r": SPY daily \(to 20 Nov 2026\), SPYM daily \(to 20 Nov 2026\)\."):
        oos.load_inputs(refresh=True, loader=hourly)


def test_the_advice_in_the_error_leads_to_a_report(saved, tmp_path, monkeypatch):
    """Short prices saved a moment ago count as fresh: without --refresh, Yahoo isn't asked again."""
    whole = {s: load_history(s, refresh=False).rename(columns={"AdjClose": "Adj Close"}) for s in ("SPY", "SPYM")}

    class Ticker:
        def __init__(self, symbol: str):
            self.symbol = symbol

        def history(self, interval, **kwargs):
            return whole[self.symbol] if interval == "1d" else flat_day(date(2026, 11, 30), n=7, minutes=60)

    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=Ticker))
    monkeypatch.setattr(oos, "load_many", partial(oos.load_many, pause=0))
    cut(saved / "SPY.csv", 6)
    out = tmp_path / "oos.md"
    with pytest.raises(ValueError, match="Run it again with --refresh when Yahoo can be reached"):
        main(["oos", "--out", str(out)])
    assert main(["oos", "--refresh", "--out", str(out)]) == 0
    assert "to 30 Nov 2026, 3 sessions" in out.read_text()
