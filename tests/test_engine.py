import re

import numpy as np
import pandas as pd
import pytest

from paper_trader import engine
from paper_trader.data import Prices
from paper_trader.engine import Account, Costs, Simulator, run_backtest
from paper_trader.report import build_report
from paper_trader.strategies import EXAMPLES, REGISTRY, BuyAndHold, MonthlyRebalance, Strategy, make_strategy

from .conftest import history, prices_of, random_walk


def test_buy_and_hold_fills_next_open_with_fee_and_slippage():
    h = history([100.0] * 5, open_=[100, 50, 100, 100, 100])  # the open of day 2 is 50
    prices = Prices.from_histories({"SPY": h})
    r = run_backtest(BuyAndHold("SPY"), prices, Costs(fee_per_trade=6.95, slippage=0.01), cash=1000)
    assert len(r.fills) == 1
    f = r.fills[0]
    assert f.date == prices.index[1]  # decided on day 1's close, filled on day 2's open
    assert f.price == pytest.approx(50 * 1.01)
    assert f.shares == int((1000 - 6.95) // (50 * 1.01))  # whole shares that cash and fee allow
    assert r.account.cash >= 0
    assert r.account.fees_paid == pytest.approx(6.95)
    assert r.equity.iloc[-1] == pytest.approx(r.account.cash + f.shares * 100)


def test_fees_and_trade_count_match(walk_prices):
    costs = Costs(fee_per_trade=6.95, slippage=0.0005)
    for name in ["sma_cross", "monthly_rebalance", "rsi2"]:
        r = run_backtest(make_strategy(name), walk_prices, costs, cash=10_000)
        assert r.account.trades == len(r.fills)
        assert r.account.fees_paid == pytest.approx(6.95 * len(r.fills))
        assert all(f.shares > 0 for f in r.fills)
        assert (r.equity > 0).all()


def test_costs_lower_returns(walk_prices):
    strat = make_strategy("rsi2", entry=30)
    free = run_backtest(strat, walk_prices, Costs(0, 0, 100), cash=10_000)
    paid = run_backtest(strat, walk_prices, Costs(6.95, 0.0005, 100), cash=10_000)
    assert len(free.fills) > 10
    assert paid.equity.iloc[-1] < free.equity.iloc[-1]


def test_small_rebalances_are_skipped():
    prices = prices_of(SPY=np.linspace(100, 101, 80), AGG=np.full(80, 50.0))
    strat = make_strategy("monthly_rebalance")
    r = run_backtest(strat, prices, Costs(min_order_value=1_000), cash=10_000)
    assert {f.side for f in r.fills} == {"BUY"}  # drift never reaches $1,000, so no trims
    assert len(r.fills) == 2


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_no_look_ahead(name, walk_prices):
    """Weights for day t must not change when later days are removed."""
    strat = make_strategy(name)
    close = walk_prices.signal_close[strat.symbols]
    full = strat.target_weights(close)
    full_rb = strat.rebalance_days(close, full)
    for cut in (250, 401, 777):
        part = strat.target_weights(close.iloc[:cut])
        pd.testing.assert_frame_equal(part, full.iloc[:cut])
        pd.testing.assert_series_equal(strat.rebalance_days(close.iloc[:cut], part), full_rb.iloc[:cut])
    Simulator(strat, walk_prices, Costs(), Account(cash=100))  # the engine's own check lets it through


class NextClose(Strategy):
    """Holds SPY on the days before it rises, which takes the next day's close."""

    name = "next_close"
    symbols = ["SPY"]

    def target_weights(self, close):
        return (close.shift(-1) > close).astype(float)


@pytest.mark.parametrize("seed", range(20))
def test_a_rule_that_uses_the_next_close_is_refused(seed):
    prices = prices_of(SPY=random_walk(600, seed))
    with pytest.raises(ValueError, match="^next_close looks ahead") as refusal:
        run_backtest(NextClose(), prices)
    [day] = re.findall(r"\d{4}-\d{2}-\d{2}", str(refusal.value))
    assert pd.Timestamp(day) in prices.index[:-1]


class MondayPeek(Strategy):
    """Holds SPY after a rise, but on Mondays it goes by Tuesday's close."""

    name = "monday_peek"
    symbols = ["SPY"]

    def target_weights(self, close):
        rose, mondays = close.diff() > 0, close.index.day_of_week == 0
        rose.loc[mondays] = rose.shift(-1, fill_value=False).loc[mondays]
        return rose.astype(float)


def test_the_error_names_a_day_on_which_the_rule_peeked(walk_prices):
    with pytest.raises(ValueError, match="^monday_peek looks ahead") as refusal:
        run_backtest(MondayPeek(), walk_prices)
    [day] = re.findall(r"\d{4}-\d{2}-\d{2}", str(refusal.value))
    assert pd.Timestamp(day).day_name() == "Monday"


class NextBest(Strategy):
    """Holds whichever ETF does better the next day."""

    name = "next_best"
    symbols = ["SPY", "AGG"]

    def target_weights(self, close):
        next_day = close.pct_change().shift(-1)
        spy = (next_day["SPY"] > next_day["AGG"]).astype(float)
        return pd.DataFrame({"SPY": spy, "AGG": 1 - spy})


class BestWeekday(Strategy):
    """Holds SPY on the weekday that rose most often over the whole period, later days included."""

    name = "best_weekday"
    symbols = ["SPY"]

    def target_weights(self, close):
        weekday = close.index.day_of_week
        rose = (close["SPY"].diff() > 0).groupby(weekday).mean()
        return pd.DataFrame({"SPY": (weekday == rose.idxmax()).astype(float)}, index=close.index)


class BeforeAFall(MonthlyRebalance):
    """Fixed weights, put back on target on the days before SPY falls."""

    name = "before_a_fall"

    def rebalance_days(self, close, targets):
        return close["SPY"].shift(-1) < close["SPY"]


@pytest.mark.parametrize("rule", [NextBest, BestWeekday, BeforeAFall])
def test_other_ways_to_look_ahead_are_refused(rule, walk_prices):
    with pytest.raises(ValueError, match=f"^{rule.name} looks ahead"):
        run_backtest(rule(), walk_prices)


class MonthEnd(MonthlyRebalance):
    """Rebalances on the last trading day of each month."""

    name = "month_end"

    def rebalance_days(self, close, targets):
        month = pd.Series(close.index.to_period("M"), index=close.index)
        return month.ne(month.shift(-1))


def test_a_rule_may_know_the_calendar(walk_prices):
    """Which day is a month's last trading day is known in advance: it takes later dates, but no later price."""
    assert len(run_backtest(MonthEnd(), walk_prices).fills) > 2


def test_each_rule_is_checked_once(walk_prices, monkeypatch):
    """A report runs every rule ten times or more, always on the same prices."""
    checked = []
    check = engine.check_look_ahead

    def noted(strategy, *args):
        checked.append(strategy.name)
        check(strategy, *args)

    monkeypatch.setattr(engine, "check_look_ahead", noted)
    build_report(walk_prices, [make_strategy(n) for n in EXAMPLES], start="2020-06-01", recent_years=2)
    assert sorted(checked) == sorted(REGISTRY)  # the three examples and the benchmark


class Lagged(Strategy):
    """Holds SPY after a rise ``lag`` days ago. It doesn't list its setting in params()."""

    name = "lagged"
    symbols = ["SPY"]

    def __init__(self, lag):
        self.lag = lag

    def target_weights(self, close):
        return (close.diff() > 0).shift(self.lag, fill_value=False).astype(float)


def test_the_same_rule_with_another_setting_is_checked_too(walk_prices):
    run_backtest(Lagged(1), walk_prices)
    with pytest.raises(ValueError, match="^lagged looks ahead"):
        run_backtest(Lagged(-1), walk_prices)


def test_dividends_are_credited_in_raw_mode():
    h = history([100.0] * 6, dividends=[0, 0, 0, 2.0, 0, 0])
    prices = Prices.from_histories({"SPY": h}, adjusted=False)
    r = run_backtest(BuyAndHold("SPY"), prices, Costs(0, 0, 0), cash=1000)
    assert r.account.dividends_received == pytest.approx(10 * 2.0)


class BadStrategy(Strategy):
    name = "bad"

    @property
    def symbols(self):
        return ["SPY"]

    def target_weights(self, close):
        return pd.DataFrame(1.5, index=close.index, columns=["SPY"])


def test_rejects_leverage():
    with pytest.raises(ValueError):
        Simulator(BadStrategy(), prices_of(SPY=[1, 2, 3]), Costs(), Account(cash=100))


def test_missing_symbol_is_an_error():
    with pytest.raises(ValueError):
        run_backtest(make_strategy("monthly_rebalance"), prices_of(SPY=[1, 2, 3]))
