import csv
import json

import numpy as np
import pytest

from paper_trader.data import Prices, load_prices
from paper_trader.engine import Costs
from paper_trader.paper import DAILY, STATE, TRADES, init_paper, load_state, run_paper, save_state

from .conftest import history, random_walk


def make_loader(n_days: int, scale: dict | None = None):
    """A price loader over the first n_days of fixed synthetic data (no network)."""
    spy = random_walk(400, 11)
    agg = random_walk(400, 12, drift=0.0001, vol=0.003)
    scale = scale or {}

    def load(symbols):
        hist = {
            "SPY": history(spy[:n_days] / scale.get("SPY", 1.0)),
            "AGG": history(agg[:n_days] / scale.get("AGG", 1.0)),
        }
        return Prices.from_histories({s: hist[s] for s in symbols}, adjusted=False)

    return load


def rows(path):
    with open(path) as f:
        return list(csv.DictReader(f))


def test_paper_account_runs_forward_day_by_day(tmp_path):
    ledger = tmp_path / "ledger"
    state = init_paper(ledger, "monthly_rebalance", {}, 10_000, Costs(), "SPY", make_loader(300), start="2020-09-01")
    assert state.dry_run is True
    assert (ledger / STATE).exists() and rows(ledger / TRADES) == [] and rows(ledger / DAILY) == []

    out: list[str] = []
    first = run_paper(ledger, make_loader(300), out.append)
    assert len(first) > 50
    assert all("DRY RUN" in block for block in out)

    trades = rows(ledger / TRADES)
    assert {t["account"] for t in trades} == {"strategy", "benchmark"}
    assert sum(t["account"] == "benchmark" for t in trades) == 1
    # the first decision is on the start day's close; fills come on the next open
    assert min(t["date"] for t in trades) > "2020-09-01"

    # A second run the same day has nothing new to do.
    assert run_paper(ledger, make_loader(300), out.append) == []
    assert "No new trading day" in out[-1]

    # Five more trading days: only those five are processed.
    more = run_paper(ledger, make_loader(305), out.append)
    assert len(more) == 5
    daily = rows(ledger / DAILY)
    assert len(daily) == len(first) + 5
    assert len({d["date"] for d in daily}) == len(daily)

    st = load_state(ledger)
    assert st.last_date == daily[-1]["date"]
    assert st.account.trades == sum(t["account"] == "strategy" for t in rows(ledger / TRADES))
    assert float(daily[-1]["equity"]) == pytest.approx(st.last_equity, abs=0.01)


def test_a_failed_download_makes_the_ledger_wait_and_then_catch_up(tmp_path):
    """Stepping into a day SPY has no price for would read as "sell SPY", and the ledger never goes back to a day."""
    closes = {"SPY": 100 * 1.001 ** np.arange(262), "SHV": 100 * 1.0001 ** np.arange(262)}  # the trend rule holds SPY
    days, failing = 260, []

    def fetch(sym):
        if sym in failing:
            raise ConnectionError("Too Many Requests")
        return history(closes[sym][:days])

    def load(symbols):
        return load_prices(symbols, adjusted=False, cache_dir=tmp_path / "cache", refresh=True, fetcher=fetch)

    def run():
        return len(run_paper(tmp_path / "ledger", load, lambda s: None))

    init_paper(tmp_path / "ledger", "sma_cross", {}, 10_000, Costs(), "SPY", load)
    assert run() == 1
    days, failing = 261, ["SPY"]  # the next day SHV's download works and SPY's fails
    assert run() == 0
    days, failing = 262, ["SHV", "SPY"]  # then both fail, and SHV's cache is a day newer than SPY's
    assert run() == 0
    failing = []
    assert run() == 2
    assert list(load_state(tmp_path / "ledger").account.positions) == ["SPY"]


def test_init_refuses_to_overwrite(tmp_path):
    init_paper(tmp_path, "buy_hold", {}, 1000, Costs(), "SPY", make_loader(50))
    with pytest.raises(FileExistsError):
        init_paper(tmp_path, "buy_hold", {}, 1000, Costs(), "SPY", make_loader(50))


def test_shares_follow_a_split(tmp_path):
    init_paper(tmp_path, "buy_hold", {}, 10_000, Costs(), "SPY", make_loader(100), start="2020-02-03")
    run_paper(tmp_path, make_loader(100), lambda s: None)
    before = load_state(tmp_path)
    shares = before.account.positions["SPY"]
    value = before.last_equity

    # Yahoo rescales the whole history after a 4-for-1 split.
    notes: list[str] = []
    run_paper(tmp_path, make_loader(101, scale={"SPY": 4.0}), notes.append)
    after = load_state(tmp_path)
    assert after.account.positions["SPY"] == shares * 4
    assert any("split" in n for n in notes)
    assert after.last_equity == pytest.approx(value, rel=0.1)


def test_a_ledger_cannot_be_switched_to_live(tmp_path):
    init_paper(tmp_path, "buy_hold", {}, 1000, Costs(), "SPY", make_loader(50))
    st = load_state(tmp_path)
    st.dry_run = False
    save_state(tmp_path, st)
    with pytest.raises(RuntimeError):
        run_paper(tmp_path, make_loader(60), lambda s: None)
    assert json.loads((tmp_path / STATE).read_text())["dry_run"] is False  # untouched


def test_dividends_reach_the_paper_account(tmp_path):
    divs = np.zeros(60)
    divs[40] = 1.0

    def load(symbols):
        return Prices.from_histories({"SPY": history(np.full(60, 100.0), dividends=divs)}, adjusted=False)

    init_paper(tmp_path, "buy_hold", {}, 10_000, Costs(), "SPY", load, start="2020-01-03")
    run_paper(tmp_path, load, lambda s: None)
    st = load_state(tmp_path)
    assert st.account.dividends_received == pytest.approx(st.account.positions["SPY"] * 1.0)
