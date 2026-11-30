"""The opening-range rule, its fills and exits, the fee presets and sizing."""

from datetime import date

import pandas as pd
import pytest

from paper_trader.daytrade import market_hours
from paper_trader.daytrade.fees import FREE, PRESETS, FeePreset, preset, size_trade
from paper_trader.daytrade.orb import OrbParams, find_signal, first_signals, fill, trade_for_day, walk_exit

from .daytrade_helpers import breakout_day, flat_day, session_bars, ny

DAY = date(2026, 11, 30)  # a Monday
QUESTRADE = PRESETS["questrade"]


# -- market hours ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "d, name",
    [
        (date(2026, 1, 1), "New Year's Day"),
        (date(2026, 1, 19), "Martin Luther King Jr. Day"),
        (date(2026, 2, 16), "Washington's Birthday"),
        (date(2026, 4, 3), "Good Friday"),
        (date(2026, 5, 25), "Memorial Day"),
        (date(2026, 6, 19), "Juneteenth"),
        (date(2026, 7, 3), "Independence Day"),  # July 4 2026 is a Saturday
        (date(2026, 9, 7), "Labor Day"),
        (date(2026, 11, 26), "Thanksgiving Day"),
        (date(2026, 12, 25), "Christmas Day"),
        (date(2027, 12, 24), "Christmas Day"),  # Christmas 2027 is a Saturday
        (date(2028, 1, 17), "Martin Luther King Jr. Day"),
    ],
)
def test_nyse_holidays(d, name):
    assert market_hours.holidays(d.year)[d] == name
    assert not market_hours.is_trading_day(d)


def test_saturday_new_year_is_not_made_up_on_friday():
    assert date(2021, 12, 31) not in market_hours.holidays(2021)
    assert date(2022, 1, 1) not in market_hours.holidays(2022)
    assert market_hours.is_trading_day(date(2021, 12, 31))


def test_early_closes():
    assert market_hours.early_closes(2026) == {date(2026, 11, 27), date(2026, 12, 24)}  # July 3 is a holiday
    assert date(2025, 7, 3) in market_hours.early_closes(2025)  # a Thursday
    assert date(2027, 12, 24) not in market_hours.early_closes(2027)  # a Friday: the holiday itself
    assert market_hours.session_close(date(2026, 11, 27)).hour == 13
    assert market_hours.session_close(DAY).hour == 16


def test_market_is_open_and_status():
    assert market_hours.market_is_open(ny(2026, 11, 30, 9, 30))
    assert not market_hours.market_is_open(ny(2026, 11, 30, 9, 29))
    assert not market_hours.market_is_open(ny(2026, 11, 30, 16, 0))
    assert not market_hours.market_is_open(ny(2026, 11, 27, 13, 30))
    assert not market_hours.market_is_open(ny(2026, 11, 26, 11, 0))
    assert "Thanksgiving" in market_hours.status_line(ny(2026, 11, 26, 11, 0))
    assert "Saturday" in market_hours.status_line(ny(2026, 11, 28, 11, 0))
    assert "early close" in market_hours.status_line(ny(2026, 11, 27, 14, 0))
    assert market_hours.latest_session_close(ny(2026, 11, 30, 12, 0)) == ny(2026, 11, 27, 13, 0)


# -- fees and sizing ---------------------------------------------------------------------------


def test_presets():
    assert preset("CIBC").per_trade == 6.95
    assert preset("questrade").per_trade == 0.0
    assert preset("wealthsimple").fx == 0.015
    with pytest.raises(ValueError):
        preset("robinhood")


def test_slippage_is_a_cent_on_cheap_stocks_and_a_percentage_on_dear_ones():
    assert QUESTRADE.slip(3.0) == pytest.approx(0.01)
    assert QUESTRADE.slip(100.0) == pytest.approx(0.05)
    assert FREE.slip(3.0) == 0.0


def test_size_trade_keeps_fees_and_a_cushion_back():
    s = size_trade(500.0, 12.0, PRESETS["cibc"])
    assert s.buffer == pytest.approx(13.90 + 10.0)
    assert s.amount == pytest.approx(476.10)
    assert s.shares == 39  # 476.10 / 12.01
    assert s.cost <= s.amount
    ws = size_trade(500.0, 12.0, PRESETS["wealthsimple"])
    assert ws.shares == int(490.0 / (12.01 * 1.015))
    assert size_trade(20.0, 50.0, PRESETS["cibc"]).shares == 0


# -- the signal --------------------------------------------------------------------------------


def test_signal_is_the_first_close_above_the_opening_range():
    bars = breakout_day(DAY, signal_bar=3)
    sig = find_signal("F", bars, 30)
    assert (sig.range_high, sig.range_low) == (10.10, 9.90)
    assert sig.signal_time == pd.Timestamp(ny(2026, 11, 30, 11, 0))
    assert sig.entry_time == pd.Timestamp(ny(2026, 11, 30, 11, 30))
    assert sig.stop == 9.90
    assert sig.target(10.20, 2.0) == pytest.approx(10.80)


def test_no_signal_on_a_quiet_day_or_without_the_opening_bar():
    assert find_signal("F", flat_day(DAY), 30) is None
    assert find_signal("F", breakout_day(DAY).iloc[1:], 30) is None


def test_signal_waits_for_finished_bars_only():
    bars = breakout_day(DAY, signal_bar=2)
    assert find_signal("F", bars.iloc[:2], 30) is None  # signal bar not in yet
    sig = find_signal("F", bars.iloc[:3], 30)
    assert sig is not None and sig.entry_pos == 3  # the entry bar hasn't happened yet: alert now


def test_no_entry_in_the_last_hour():
    late = breakout_day(DAY, signal_bar=11)  # 15:00 bar: entry 15:30, inside the last hour
    assert find_signal("F", late, 30) is None
    ok = breakout_day(DAY, signal_bar=10)  # 14:30 bar: entry at 15:00 exactly
    assert find_signal("F", ok, 30) is not None


def test_sixty_minute_range_needs_sixty_minute_multiples():
    with pytest.raises(ValueError):
        find_signal("F", breakout_day(DAY), 30, OrbParams(range_minutes=45))


# -- fills and exits ---------------------------------------------------------------------------


def _entry(bars, cash=500.0, fees=QUESTRADE):
    sig = find_signal("F", bars, 30)
    return fill(sig, bars, cash, fees)


def test_fill_at_next_open_with_slippage():
    e = _entry(breakout_day(DAY))
    assert e.raw_open == 10.20 and e.price == pytest.approx(10.21)
    assert e.stop == 9.90 and e.target == pytest.approx(10.80)
    assert e.shares == int(490 / 10.21)


def test_no_fill_when_the_next_bar_opens_below_the_stop():
    bars = breakout_day(DAY, after=[(9.85, 9.95, 9.80, 9.90)])
    assert "below the stop" in _entry(bars)


def test_no_fill_when_the_account_cannot_buy_a_share():
    assert "doesn't buy one share" in _entry(breakout_day(DAY), cash=15.0, fees=PRESETS["cibc"])


def test_exit_at_the_close_when_nothing_is_hit():
    bars = breakout_day(DAY)
    e = _entry(bars)
    t, price, reason = walk_exit(bars, e, 30, QUESTRADE)
    assert reason == "close" and t == bars.index[-1] and price == pytest.approx(10.19)


def test_exit_at_the_stop_with_slippage():
    bars = breakout_day(DAY, after=[(10.20, 10.25, 10.15, 10.20), (10.10, 10.12, 9.85, 9.95)])
    t, price, reason = walk_exit(bars, _entry(bars), 30, QUESTRADE)
    assert reason == "stop" and price == pytest.approx(9.89)


def test_exit_at_the_target_exactly():
    bars = breakout_day(DAY, after=[(10.20, 10.25, 10.15, 10.20), (10.30, 10.90, 10.25, 10.60)])
    t, price, reason = walk_exit(bars, _entry(bars), 30, QUESTRADE)
    assert reason == "target" and price == pytest.approx(10.80)


def test_a_bar_that_reaches_both_counts_as_the_stop():
    bars = breakout_day(DAY, after=[(10.20, 10.25, 10.15, 10.20), (10.20, 10.90, 9.80, 10.50)])
    assert walk_exit(bars, _entry(bars), 30, QUESTRADE)[2] == "stop"


def test_a_gap_through_the_stop_fills_at_the_open():
    bars = breakout_day(DAY, after=[(10.20, 10.25, 10.15, 10.20), (9.50, 9.60, 9.40, 9.55)])
    t, price, reason = walk_exit(bars, _entry(bars), 30, QUESTRADE)
    assert reason == "stop" and price == pytest.approx(9.49)


def test_still_open_until_the_last_bar_is_in():
    bars = breakout_day(DAY)
    assert walk_exit(bars.iloc[:6], _entry(bars), 30, QUESTRADE) is None


def test_exit_on_an_early_close_day():
    half = date(2026, 11, 27)
    bars = breakout_day(half, n=7)
    t, _, reason = walk_exit(bars, _entry(bars), 30, QUESTRADE)
    assert reason == "close" and t == pd.Timestamp(ny(2026, 11, 27, 12, 30))


# -- one trade a day ---------------------------------------------------------------------------


def test_one_trade_a_day_and_the_strongest_breakout_on_the_same_bar():
    weak = breakout_day(DAY)  # closes 0.10 above a 0.20 range: strength 0.5
    strong = session_bars(DAY, [(10.0, 10.10, 9.90, 10.0), (10.0, 10.40, 9.98, 10.30)] + [(10.3, 10.35, 10.25, 10.3)] * 11)
    sigs = first_signals({"AAA": weak, "BBB": strong}, 30, ["AAA", "BBB"])
    assert [s.symbol for s in sigs] == ["BBB", "AAA"]
    trade = trade_for_day({"AAA": weak, "BBB": strong}, 30, ["AAA", "BBB"], 500.0, QUESTRADE)
    assert trade.symbol == "BBB"


def test_earlier_signal_wins_over_a_stronger_later_one():
    early = breakout_day(DAY, signal_bar=1)
    later = session_bars(DAY, [(10.0, 10.10, 9.90, 10.0), (10.0, 10.05, 9.95, 10.0), (10.0, 10.60, 9.98, 10.50)]
                         + [(10.5, 10.55, 10.45, 10.5)] * 10)
    assert trade_for_day({"AAA": early, "BBB": later}, 30, ["BBB", "AAA"], 500.0, QUESTRADE).symbol == "AAA"


def test_an_unfilled_signal_lets_a_later_one_through():
    gaps_down = breakout_day(DAY, after=[(9.80, 9.85, 9.70, 9.80)])
    later = breakout_day(DAY, signal_bar=2)
    trade = trade_for_day({"AAA": gaps_down, "BBB": later}, 30, ["AAA", "BBB"], 500.0, QUESTRADE)
    assert trade.symbol == "BBB"


def test_trade_pnl_counts_every_cost():
    bars = breakout_day(DAY)
    fees = FeePreset("x", "x", per_trade=1.0, fx=0.01)
    t = trade_for_day({"F": bars}, 30, ["F"], 500.0, fees)
    buy, sell = t.shares * t.entry, t.shares * t.exit
    assert t.pnl == pytest.approx(sell - buy - 0.01 * (buy + sell) - 2.0)
    assert t.position_return == pytest.approx((sell * 0.99) / (buy * 1.01) - 1)
