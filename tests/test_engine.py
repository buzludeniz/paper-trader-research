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


def test_buys_of_equal_weight_go_by_name():
    """The cash runs out at the last buy, so another order would leave the account with other shares."""
    names = ["XLF", "AGG", "SPY", "T", "QQQ", "F", "SHV", "PFE"]
    prices = prices_of(**{s: np.full(5, 10.0) for s in names})
    r = run_backtest(MonthlyRebalance({s: 1 / 8 for s in names}), prices, Costs(slippage=0.01), cash=10_000)
    assert [f.symbol for f in r.fills] == sorted(names)
    assert [f.shares for f in r.fills] == [125] * 7 + [109]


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


class SellsBeforeAFall(Strategy):
    """Buys on Mondays. On other days it sells before a fall, and else keeps what it has: a day without a number."""

    name = "sells_before_a_fall"
    symbols = ["SPY"]

    def target_weights(self, close):
        weights = close.where(close.shift(-1) < close) * 0.0
        weights[close.index.day_of_week == 0] = 1.0
        return weights

    def rebalance_days(self, close, targets):
        return pd.Series(True, index=close.index)


@pytest.mark.parametrize("rule", [NextBest, BestWeekday, BeforeAFall, SellsBeforeAFall])
def test_other_ways_to_look_ahead_are_refused(rule, walk_prices):
    with pytest.raises(ValueError, match=f"^{rule.name} looks ahead"):
        run_backtest(rule(), walk_prices)


class BestOverall(Strategy):
    """Holds whichever ETF grows most over the whole period."""

    name = "best_overall"
    symbols = ["SPY", "AGG"]

    def target_weights(self, close):
        best = (close.iloc[-1] / close.iloc[0]).idxmax()
        return pd.DataFrame({s: float(s == best) for s in close}, index=close.index)


def test_a_pick_made_with_hindsight_is_refused_even_with_a_wide_lead():
    """On the real prices SPY grew 30 times and AGG 2 times: SPY stays the best after a small change of later prices."""
    prices = prices_of(SPY=random_walk(3000, 1, drift=0.001), AGG=random_walk(3000, 2, drift=0.0001, vol=0.003))
    growth = prices.close.iloc[-1] / prices.close.iloc[0]
    assert growth["SPY"] > 15 * growth["AGG"]
    with pytest.raises(ValueError, match="^best_overall looks ahead"):
        run_backtest(BestOverall(), prices)


class CalmMarkets(Strategy):
    """Holds SPY after 20 calm days, else AGG or cash. get_dummies has no column for what it never held."""

    name = "calm_markets"
    symbols = ["SPY", "AGG"]

    def __init__(self, otherwise, answer):
        self.otherwise, self.answer = otherwise, answer

    def target_weights(self, close):
        calm = close["SPY"].pct_change().rolling(20).std() < 0.008
        return self.answer(pd.get_dummies(calm.map({True: "SPY", False: self.otherwise}), dtype=float))


@pytest.mark.parametrize("otherwise", ["AGG", None])
@pytest.mark.parametrize("answer", [
    pytest.param(lambda weights: weights, id="no_column"),
    pytest.param(lambda weights: weights.reindex(columns=["SPY", "AGG"]), id="no_number"),
    pytest.param(lambda weights: weights[["SPY"]], id="error"),
])
def test_an_honest_rule_may_leave_out_what_it_never_held(answer, otherwise):
    """SPY calms down after 400 days. On a path that leaves the real prices before that it never does: no SPY then."""
    moves = np.random.default_rng(1).normal(0, np.repeat([0.02, 0.005], 400))
    prices = prices_of(SPY=100 * np.exp(moves.cumsum()), AGG=random_walk(800, 2, vol=0.003))
    fills = run_backtest(CalmMarkets(otherwise, answer), prices).fills
    assert [f.side for f in fills if f.symbol == "SPY"] == ["BUY"]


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


class StopsAtOddPrices(Lagged):
    """The same, but it stops with an error when SPY moves by more than ``limit`` in a day."""

    name = "stops_at_odd_prices"

    def __init__(self, limit, lag=1):
        super().__init__(lag)
        self.limit = limit

    def target_weights(self, close):
        if (close.pct_change().abs() > self.limit).any(axis=None):
            raise RuntimeError("bad data")
        return super().target_weights(close)


def test_a_rule_may_stop_at_odd_prices(walk_prices):
    """Some of the paths begin with a jump of over 25%. The others are enough for the check."""
    run_backtest(StopsAtOddPrices(limit=0.25), walk_prices)
    with pytest.raises(ValueError, match="^stops_at_odd_prices looks ahead"):
        run_backtest(StopsAtOddPrices(limit=0.25, lag=-1), walk_prices)


def test_a_rule_that_fails_on_every_path_is_refused():
    prices = prices_of(SPY=100 * 1.0001 ** np.arange(600))
    with pytest.raises(ValueError, match="^stops_at_odd_prices can't be checked for look-ahead"):
        run_backtest(StopsAtOddPrices(limit=0.01), prices)


class KeepsNotes(Strategy):
    """Holds SPY above its average. It keeps the average, to draw it later, and counts how often it was asked."""

    name = "keeps_notes"
    symbols = ["SPY"]
    average, asked = None, 0

    def target_weights(self, close):
        self.average, self.asked = close.rolling(20).mean(), self.asked + 1
        return (close > self.average).astype(float) if self.asked == 1 else close * 0.0


def test_the_check_leaves_a_rules_own_notes_alone(walk_prices):
    rule = KeepsNotes()
    r = run_backtest(rule, walk_prices)  # asked a second time it would hold nothing, so only a fresh copy may be asked
    assert r.fills and rule.asked == 1
    pd.testing.assert_frame_equal(rule.average, walk_prices.signal_close[["SPY"]].rolling(20).mean())


class RemembersItsAnswer(NextClose):
    """Looks ahead once and gives the same answer ever after, whatever the prices are."""

    name = "remembers_its_answer"
    answer = None

    def target_weights(self, close):
        if self.answer is None:
            self.answer = super().target_weights(close)
        return self.answer


def test_a_rule_can_not_hide_behind_its_first_answer(walk_prices):
    with pytest.raises(ValueError, match="^remembers_its_answer looks ahead"):
        run_backtest(RemembersItsAnswer(), walk_prices)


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
