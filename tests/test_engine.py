import numpy as np
import pandas as pd
import pytest

from paper_trader.data import Prices
from paper_trader.engine import Account, Costs, Simulator, run_backtest
from paper_trader.strategies import REGISTRY, BuyAndHold, Strategy, make_strategy

from .conftest import history, prices_of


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
