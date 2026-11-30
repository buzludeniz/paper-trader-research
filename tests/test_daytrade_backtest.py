"""The intraday backtest, the SPYM hold, and the Monte Carlo on the rule's trades."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from paper_trader.daytrade import montecarlo
from paper_trader.daytrade.backtest import DayBacktest, hold_benchmark, run_day_backtest, synthetic_benchmark
from paper_trader.daytrade.fees import FREE, PRESETS, FeePreset
from paper_trader.daytrade.report import Variant, build
from paper_trader.daytrade.orb import OrbParams

from .daytrade_helpers import breakout_day, flat_day

DAYS = [date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 30)]  # skips Thanksgiving week's end


def _bars(days, maker):
    return pd.concat([maker(d) for d in days])


@pytest.fixture
def two_stock_bars():
    """AAA breaks out every day and drifts to a close of 10.20; BBB never moves; SPYM flat at 80."""
    return {
        "AAA": _bars(DAYS, breakout_day),
        "BBB": _bars(DAYS, flat_day),
        "SPYM": _bars(DAYS, lambda d: flat_day(d, 80.0)),
    }


def test_backtest_trades_once_a_day_and_counts_fees(two_stock_bars):
    cibc = PRESETS["cibc"]
    bt = run_day_backtest(two_stock_bars, two_stock_bars["SPYM"], cibc, 30, 500.0, ["AAA", "BBB"])
    assert bt.days == DAYS
    assert len(bt.trades) == 4 and {t.symbol for t in bt.trades} == {"AAA"}
    assert all(t.commissions == pytest.approx(13.90) for t in bt.trades)
    assert bt.end_value == pytest.approx(500.0 + sum(t.pnl for t in bt.trades))
    # each trade buys at 10.21 and sells at 10.19: it loses the spread and both fees
    assert all(t.pnl < -13.9 for t in bt.trades)
    s = bt.stats()
    assert s["trades"] == 4 and s["win_rate"] == 0.0 and s["commissions"] == pytest.approx(55.60)


def test_before_costs_the_drift_is_a_small_gain(two_stock_bars):
    bt = run_day_backtest(two_stock_bars, two_stock_bars["SPYM"], FREE, 30, 500.0, ["AAA", "BBB"])
    assert all(t.pnl == pytest.approx(0.0) for t in bt.trades)  # bought at 10.20, sold at 10.20
    assert bt.end_value == pytest.approx(500.0)


def test_rule_returns_do_not_depend_on_the_account(two_stock_bars):
    poor = run_day_backtest(two_stock_bars, two_stock_bars["SPYM"], PRESETS["cibc"], 30, 20.0, ["AAA", "BBB"])
    assert poor.trades == []  # $20 can't pay the fees and a share
    assert poor.rule_returns.notna().all()  # but the rule still traded every session
    assert poor.rule_returns.iloc[0] == pytest.approx(10.19 / 10.21 - 1)


def test_hold_benchmark_buys_whole_shares_once():
    days = DAYS[:2]
    bench = pd.concat([flat_day(days[0], 80.0), flat_day(days[1], 88.0)])
    equity, shares, returns, dividends = hold_benchmark(bench, days, 500.0, PRESETS["cibc"])
    assert dividends == 0.0  # no daily prices given: no dividends
    px = 80.0 + 0.04
    assert shares == int((500 - 6.95) // px)
    assert equity.iloc[-1] == pytest.approx(500 - 6.95 - shares * px + shares * 88.0)
    assert returns.tolist() == pytest.approx([0.0, 0.1])


def test_synthetic_benchmark_keeps_the_moves_at_a_new_price():
    spy = pd.concat([flat_day(DAYS[0], 700.0), flat_day(DAYS[1], 770.0)])
    s = synthetic_benchmark(spy, 85.0)
    assert s["Close"].iat[-1] == pytest.approx(85.0)
    assert s["Close"].iat[0] / s["Close"].iat[-1] == pytest.approx(700 / 770)


# -- Monte Carlo -------------------------------------------------------------------------------


def _fake_bt(rule_returns, hold_returns, fees, cash=500.0):
    days = [date(2026, 1, 5) + timedelta(days=k) for k in range(len(rule_returns))]
    return DayBacktest(
        fees=fees, bar_minutes=30, cash=cash, watchlist=["X"], params=OrbParams(), days=days, trades=[],
        equity=pd.Series(cash, index=days), hold_equity=pd.Series(cash, index=days), hold_shares=0,
        hold_returns=pd.Series(hold_returns, index=days), rule_returns=pd.Series(rule_returns, index=days),
    )


def test_monte_carlo_with_no_edge_and_no_costs_stays_put():
    bt = _fake_bt([0.0, np.nan, 0.0], [0.0, 0.0, 0.0], FREE)
    for o in montecarlo.simulate(bt, paths=500):
        assert o.median == pytest.approx(500.0) and o.p_below_start == 0.0
        assert o.hold_median == pytest.approx(500.0)


def test_monte_carlo_charges_dollar_commissions_per_simulated_trade():
    fees = FeePreset("flat", "flat", per_trade=5.0, slippage_pct=0, slippage_cents=0)
    bt = _fake_bt([0.0], [0.0], fees)  # one session, always a trade, zero return
    week, month, quarter = montecarlo.simulate(bt, paths=200)
    assert week.median == pytest.approx(500 - 5 * 10)
    assert month.median == pytest.approx(500 - 21 * 10)
    assert month.p_below_start == 1.0
    # $500 less $10 a session reaches $10 after 49 trades; $10 can't cover the fees and the
    # cushion, so trading stops there rather than going below zero.
    assert quarter.median == pytest.approx(10.0)


def test_monte_carlo_sessions_without_a_signal_change_nothing():
    fees = FeePreset("flat", "flat", per_trade=5.0, slippage_pct=0, slippage_cents=0)
    bt = _fake_bt([np.nan], [0.0], fees)
    assert all(o.median == pytest.approx(500.0) for o in montecarlo.simulate(bt, paths=50))


def test_monte_carlo_is_reproducible_and_labelled():
    bt = _fake_bt([0.01, -0.01, np.nan, 0.02], [0.001, -0.002, 0.0, 0.003], PRESETS["questrade"])
    a = montecarlo.simulate(bt, paths=300, seed=1)
    b = montecarlo.simulate(bt, paths=300, seed=1)
    assert a == b
    assert "not a forecast" in montecarlo.LABEL
    assert "Chance below $500" in montecarlo.table(a, 500.0)
    assert [montecarlo.chance(p) for p in (1.0, 0.9996, 0.5, 0.004, 0.0)] == ["100%", ">99%", "50%", "<1%", "0%"]


def test_report_has_every_preset_and_the_label(two_stock_bars):
    v = Variant("test", 30, OrbParams(), two_stock_bars, two_stock_bars["SPYM"])
    text, results = build([v], watchlist=["AAA", "BBB"], paths=100, today=date(2026, 11, 30))
    assert set(results["test"]) == {"cibc", "questrade", "wealthsimple", "free"}
    for word in ("CIBC", "Questrade", "Wealthsimple", "before costs", "not a forecast", "SPYM hold"):
        assert word in text
