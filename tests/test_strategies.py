import numpy as np
import pandas as pd
import pytest

from paper_trader.strategies import (
    EXAMPLE_LABEL,
    EXAMPLES,
    BuyAndHold,
    MonthlyRebalance,
    make_strategy,
    parse_params,
)

from .conftest import prices_of


def test_examples_are_labelled_as_examples():
    for name in EXAMPLES:
        assert make_strategy(name).label == EXAMPLE_LABEL
        assert "not a recommendation" in EXAMPLE_LABEL.lower()


def test_sma_cross_follows_the_trend():
    up_then_down = np.concatenate([np.linspace(100, 200, 300), np.linspace(200, 100, 300)])
    p = prices_of(SPY=up_then_down, SHV=np.full(600, 100.0))
    w = make_strategy("sma_cross").target_weights(p.signal_close[["SPY", "SHV"]])
    assert w["SPY"].iloc[100] == 0 and w["SHV"].iloc[100] == 1  # warm-up: risk-off
    assert w["SPY"].iloc[299] == 1
    assert w["SPY"].iloc[-1] == 0 and w["SHV"].iloc[-1] == 1
    assert (w.sum(axis=1) == 1).all()


def test_sma_cross_can_sit_in_cash():
    s = make_strategy("sma_cross", risk_off="")
    assert s.symbols == ["SPY"]


def test_monthly_rebalance_days():
    p = prices_of(SPY=np.full(70, 100.0), AGG=np.full(70, 50.0))  # Jan 2 .. Apr 7, 2020
    s = MonthlyRebalance()
    rb = s.rebalance_days(p.signal_close, s.target_weights(p.signal_close))
    assert [d.strftime("%Y-%m-%d") for d in rb[rb].index] == ["2020-02-03", "2020-03-02", "2020-04-01"]


def test_monthly_rebalance_weights_from_text():
    assert MonthlyRebalance("spy=0.5,agg=0.3").weights == {"SPY": 0.5, "AGG": 0.3}
    with pytest.raises(ValueError):
        MonthlyRebalance({"SPY": 0.8, "AGG": 0.4})


def test_rsi2_buys_a_dip_in_an_uptrend_and_sells_the_bounce():
    px = list(np.linspace(100, 150, 260)) + [146, 142] + [150, 151, 152]
    p = prices_of(SPY=px)
    w = make_strategy("rsi2").target_weights(p.signal_close)["SPY"]
    assert w.iloc[259] == 0
    assert w.iloc[261] == 1  # two sharp down days: buy
    assert w.iloc[-1] == 0  # the close is back above the 5-day average: sell


def test_plugin_by_module_path():
    s = make_strategy("paper_trader.strategies.examples:BuyAndHold", symbol="VOO")
    assert isinstance(s, BuyAndHold) and s.symbols == ["VOO"]
    with pytest.raises(KeyError):
        make_strategy("no_such_strategy")
    with pytest.raises(TypeError):
        make_strategy("pandas:DataFrame")


def test_parse_params():
    assert parse_params(["fast=20", "entry=7.5", "risk_off=", "weights=SPY=0.6,AGG=0.4"]) == {
        "fast": 20,
        "entry": 7.5,
        "risk_off": "",
        "weights": "SPY=0.6,AGG=0.4",
    }
    with pytest.raises(ValueError):
        parse_params(["oops"])


def test_buy_and_hold_never_rebalances():
    p = prices_of(SPY=np.linspace(1, 2, 50))
    s = BuyAndHold()
    assert not s.rebalance_days(p.signal_close, s.target_weights(p.signal_close)).any()
    assert isinstance(s.target_weights(p.signal_close), pd.DataFrame)
