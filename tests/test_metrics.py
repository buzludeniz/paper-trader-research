import pandas as pd
import pytest

from paper_trader.engine import Costs, run_backtest
from paper_trader.metrics import cagr, max_drawdown, summarize, yearly_returns
from paper_trader.report import build_report, compare, console_summary
from paper_trader.strategies import make_strategy


def series(values, start="2020-01-01", freq="D"):
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq=freq), dtype=float)


def test_max_drawdown_and_recovery():
    eq = series([100, 120, 90, 60, 100, 130, 125])
    dd, peak, trough, recovered = max_drawdown(eq)
    assert dd == pytest.approx(-0.5)
    assert (peak, trough, recovered) == (eq.index[1], eq.index[3], eq.index[5])


def test_drawdown_not_recovered():
    _, _, _, recovered = max_drawdown(series([100, 50, 60]))
    assert recovered is None


def test_cagr_doubling_in_two_years():
    eq = pd.Series([100.0, 200.0], index=pd.to_datetime(["2020-01-01", "2022-01-01"]))
    assert cagr(eq, 100.0) == pytest.approx(2 ** (1 / (731 / 365.25)) - 1)


def test_yearly_returns_chain_from_starting_cash():
    eq = pd.Series([100.0, 110.0, 99.0], index=pd.to_datetime(["2020-06-01", "2020-12-31", "2021-12-31"]))
    yr = yearly_returns(eq, 100.0)
    assert yr.loc[2020] == pytest.approx(0.10)
    assert yr.loc[2021] == pytest.approx(-0.10)


def test_report_compares_with_buy_and_hold(walk_prices):
    strategies = [make_strategy(n) for n in ["sma_cross", "monthly_rebalance", "rsi2"]]
    text = build_report(walk_prices, strategies, Costs(), 10_000, start="2020-06-01", recent_years=2,
                        capital_levels=(10_000,))
    assert "Buy and hold SPY" in text
    for s in strategies:
        assert s.name in text
    assert "not recommendations" in text
    assert "Worst drop" in text and "Fees paid" in text
    assert "- Fee: $6.95 per trade (CIBC Investor's Edge online price). " in text
    assert "- Benchmark: buy SPY (an S&P 500 ETF) on the first day" in text


@pytest.mark.parametrize("fee", [4.95, 0])
def test_report_is_labelled_by_its_options(fee, walk_prices, tmp_path, monkeypatch):
    from matplotlib.figure import Figure

    charts = []
    monkeypatch.setattr(Figure, "savefig", lambda figure, path: charts.append(figure))
    text = build_report(walk_prices, [make_strategy("sma_cross")], Costs(fee_per_trade=fee), 25_000, start="2020-06-01",
                        recent_years=2, benchmark="AGG", chart_path=tmp_path / "chart.png")
    [axes] = charts[0].axes
    text = "\n".join([text, axes.get_title(), *(label.get_text() for label in axes.get_legend().get_texts())])

    assert text.count("Buy and hold AGG") == 5  # two result tables, the years, the worst drops and the chart
    assert "- Benchmark: buy AGG on the first day" in text  # and not "an S&P 500 ETF"
    assert text.count("rowth of $25,000") == 2  # the chart's heading and its title
    assert "| $25,000 | " in text  # the table of starting amounts
    assert f"- Fee: ${fee:.2f} per trade. " in text
    assert ("The fee is a flat $4.95 per trade" in text) == (fee > 0)  # no fee, nothing to explain
    for default in ("hold SPY", "$10,000", "6.95", "CIBC"):
        assert default not in text


def test_console_summary(walk_prices):
    c = compare(make_strategy("sma_cross"), walk_prices, Costs(), 10_000, "2020-06-01")
    out = console_summary(c)
    assert "buy-and-hold" in out and "Not a recommendation" in out
    assert c.benchmark.trades == 1
    s = summarize(run_backtest(make_strategy("buy_hold"), walk_prices))
    assert s.exposure > 0.95
