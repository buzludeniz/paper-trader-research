"""The simulation's accounting, checked against numbers worked out by hand. No network.

The hand-worked day (Monday 30 Nov 2026, 30-minute bars, one stock "F"):

    09:30  10.00 10.20  9.90 10.10   opening range: high 10.20, low 9.90
    10:00  10.10 10.25 10.05 10.15   close 10.15 is not above 10.20
    10:30  10.15 10.40 10.12 10.30   close 10.30 > 10.20: the signal
    11:00  10.32 10.45 10.28 10.40   the fill: this bar's open, 10.32
    11:30 to 15:00, eight bars inside 10.35 to 10.50
    15:30  10.50 10.65 10.48 10.60   the last bar: sell at its close, 10.60

Stop 9.90 (the range low). Target 10.32 + 2 x (10.32 - 9.90) = 11.16, never reached.
Slippage on a $10 stock is the one-cent floor (0.05% of $10.32 is half a cent), so the
buy costs 10.33 and the sale gets 10.59. Starting cash $500 keeps 2% ($10) back, plus
both fees:

    CIBC ($6.95):   buffer 23.90, 476.10 / 10.33 -> 46 shares. Cost 475.18, sale 487.14,
                    fees 13.90: P&L -1.94, account 498.06.
    Questrade ($0): 490.00 / 10.33 -> 47 shares. Cost 485.51, sale 497.73: P&L +12.22.
    Wealthsimple:   490.00 / (10.33 x 1.015) -> 46 shares. Cost 475.18, sale 487.14,
                    conversion 1.5% of each: 7.1277 + 7.3071. P&L -2.4748.
    Before costs:   no slippage: 47 shares at 10.32 = 485.04, sold at 10.60 = 498.20: +13.16.

SPYM that day opens at 85.00 and closes at 86.10 (official close; the last intraday bar
says 86.00). CIBC buys at 85.00 + 0.05% = 85.0425: 493.05 // 85.0425 -> 5 shares,
67.8375 left; at 86.10 the hold is worth 498.3375.
"""

from datetime import date

import pandas as pd
import pytest

from paper_trader.daytrade import market_hours
from paper_trader.daytrade.backtest import DIVIDEND_KEPT, hold_benchmark, run_day_backtest, sessions_in
from paper_trader.daytrade.fees import FREE, PRESETS
from paper_trader.daytrade.orb import OrbParams, day_bars, fill, find_signal, trade_for_day

from .daytrade_helpers import flat_day, session_bars

DAY = date(2026, 11, 30)
QUIET = (10.40, 10.50, 10.35, 10.45)
HAND_DAY = [
    (10.00, 10.20, 9.90, 10.10),
    (10.10, 10.25, 10.05, 10.15),
    (10.15, 10.40, 10.12, 10.30),
    (10.32, 10.45, 10.28, 10.40),
    *[QUIET] * 8,
    (10.50, 10.65, 10.48, 10.60),
]


def hand_day() -> pd.DataFrame:
    return session_bars(DAY, HAND_DAY)


def spym_day(day: date = DAY, open_: float = 85.00, close: float = 86.00) -> pd.DataFrame:
    rows = [(open_, open_ + 0.3, open_ - 0.3, open_)] * 12 + [(close, close + 0.1, close - 0.1, close)]
    return session_bars(day, rows)


def daily(rows: dict[date, tuple[float, float, float]]) -> pd.DataFrame:
    """Official daily prices: {day: (open, close, dividend)}."""
    idx = pd.DatetimeIndex([pd.Timestamp(d) for d in rows], name="Date")
    return pd.DataFrame([{"Open": o, "Close": c, "Dividends": dv} for o, c, dv in rows.values()], index=idx)


@pytest.mark.parametrize(
    "key, shares, entry, exit_, pnl",
    [
        ("cibc", 46, 10.33, 10.59, -1.94),
        ("questrade", 47, 10.33, 10.59, 12.22),
        ("wealthsimple", 46, 10.33, 10.59, -2.4748),
        ("free", 47, 10.32, 10.60, 13.16),
    ],
)
def test_the_hand_worked_day_to_the_cent(key, shares, entry, exit_, pnl):
    fees = FREE if key == "free" else PRESETS[key]
    t = trade_for_day({"F": hand_day()}, 30, ["F"], 500.0, fees)
    assert (t.symbol, f"{t.signal_time:%H:%M}", f"{t.entry_time:%H:%M}", f"{t.exit_time:%H:%M}") == (
        "F", "10:30", "11:00", "15:30")
    assert t.exit_reason == "close"
    assert t.stop == 9.90 and t.target == pytest.approx(11.16, abs=1e-12)
    assert t.shares == shares
    assert t.entry == pytest.approx(entry, abs=1e-12) and t.exit == pytest.approx(exit_, abs=1e-12)
    assert round(t.pnl, 4) == pnl
    if key == "wealthsimple":
        assert round(t.fx_buy, 4) == 7.1277 and round(t.fx_sell, 4) == 7.3071
    if key == "cibc":
        assert t.commissions == pytest.approx(13.90)


def test_the_hand_worked_day_end_to_end_with_the_hold():
    bars = {"F": hand_day(), "SPYM": spym_day()}
    bt = run_day_backtest(bars, bars["SPYM"], PRESETS["cibc"], 30, 500.0, ["F"],
                          bench_daily=daily({DAY: (85.00, 86.10, 0.0)}))
    assert bt.days == [DAY]
    assert round(bt.end_value, 2) == 498.06
    assert bt.hold_shares == 5
    assert round(bt.hold_end_value, 4) == 498.3375  # the official close, not the last bar's 86.00
    assert bt.hold_returns.iloc[0] == pytest.approx(86.10 / 85.00 - 1)


def test_the_hold_keeps_dividends_after_withholding_and_conversion():
    d1, d2 = DAY, date(2026, 12, 1)
    bench = pd.concat([spym_day(d1), spym_day(d2, 86.0, 87.0)])
    prices = daily({d1: (85.00, 86.10, 0.50), d2: (86.20, 87.00, 0.30)})  # d1's dividend: bought too late
    equity, shares, returns, kept = hold_benchmark(bench, [d1, d2], 500.0, PRESETS["cibc"], prices)
    assert DIVIDEND_KEPT == 0.85
    assert shares == 5
    assert round(equity.iloc[0], 4) == 498.3375
    assert round(kept, 4) == 1.275  # 5 x 0.30 x 0.85
    assert round(equity.iloc[1], 4) == round(67.8375 + 5 * 87.00 + 1.275, 4)
    assert returns.iloc[1] == pytest.approx((87.00 + 0.255) / 86.10 - 1)

    equity, shares, _, kept = hold_benchmark(bench, [d1, d2], 500.0, PRESETS["wealthsimple"], prices)
    assert shares == 5  # 500 // (85.0425 x 1.015)
    assert round(kept, 6) == round(5 * 0.30 * 0.85 * 0.985, 6)  # converted to CAD too
    assert round(equity.iloc[1], 4) == round(500 - 5 * 85.0425 * 1.015 + 5 * 87.00 + kept, 4)


def test_thanksgiving_bars_are_not_a_session():
    days = [date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27)]
    bars = {"F": pd.concat([flat_day(d, n=7 if d == days[2] else 13) for d in days])}
    assert sessions_in(bars) == [days[0], days[2]]


def test_past_one_off_closures_are_in_the_calendar():
    assert not market_hours.is_trading_day(date(2025, 1, 9))
    assert "Carter" in market_hours.holidays(2025)[date(2025, 1, 9)]
    assert not market_hours.is_trading_day(date(2012, 10, 30))
    assert market_hours.is_trading_day(date(2025, 1, 10))


def early_close_day(signal_row: int) -> pd.DataFrame:
    """Fri 27 Nov 2026 (closes at 13:00): quiet bars, a breakout closing on ``signal_row``,
    and a stray 13:00 bar that isn't part of the session."""
    day = date(2026, 11, 27)
    rows = [(10.00, 10.20, 9.90, 10.10)] + [(10.10, 10.15, 10.05, 10.10)] * 6
    rows[signal_row] = (10.10, 10.40, 10.08, 10.30)
    rows.append((10.30, 99.0, 0.01, 99.0))  # 13:00: after the close, must be ignored
    return session_bars(day, rows)


def test_last_entry_on_an_early_close_is_noon():
    friday = date(2026, 11, 27)
    session = day_bars(early_close_day(4), friday)
    assert len(session) == 7  # the 13:00 bar is dropped
    signal_1130 = trade_for_day({"F": session}, 30, ["F"], 500.0, PRESETS["questrade"])
    assert f"{signal_1130.entry_time:%H:%M}" == "12:00"
    assert f"{signal_1130.exit_time:%H:%M}" == "12:30" and signal_1130.exit_reason == "close"
    assert signal_1130.exit == pytest.approx(10.10 - 0.01)  # the 12:30 bar's close less a cent
    late = day_bars(early_close_day(5), friday)  # the signal bar is 12:00, so the entry would be 12:30
    assert trade_for_day({"F": late}, 30, ["F"], 500.0, PRESETS["questrade"]) is None


def test_no_look_ahead_the_signal_from_any_prefix_is_the_full_days():
    bars = hand_day()
    full = find_signal("F", bars, 30)
    assert full is not None and full.entry_pos == 3
    for k in range(1, len(bars) + 1):
        sig = find_signal("F", bars.iloc[:k], 30)
        assert sig == (full if k >= 3 else None), k  # known once the 10:30 bar has finished, not before


def test_no_look_ahead_later_bars_change_the_exit_not_the_entry():
    bars = hand_day()
    wild = bars.copy()
    wild.iloc[4:, wild.columns.get_loc("Low")] = 1.00  # a crash after the entry bar
    wild.iloc[4:, wild.columns.get_loc("High")] = 50.00
    sig, wild_sig = find_signal("F", bars, 30), find_signal("F", wild, 30)
    assert wild_sig == sig  # the range and the signal ignore what comes later
    a, b = fill(sig, bars, 500.0, PRESETS["cibc"]), fill(wild_sig, wild, 500.0, PRESETS["cibc"])
    assert a == b and a.raw_open == 10.32  # the next bar's open, not the signal bar's close (10.30)
    t = trade_for_day({"F": wild}, 30, ["F"], 500.0, PRESETS["cibc"])
    assert t.exit_reason == "stop" and f"{t.exit_time:%H:%M}" == "11:30"


def test_a_sixty_minute_range_takes_the_first_two_half_hour_bars():
    sig = find_signal("F", hand_day(), 30, OrbParams(range_minutes=60))
    assert (sig.range_high, sig.range_low) == (10.25, 9.90)  # the 09:30 and 10:00 bars
    assert f"{sig.signal_time:%H:%M}" == "10:30"  # the first bar after the range can signal
