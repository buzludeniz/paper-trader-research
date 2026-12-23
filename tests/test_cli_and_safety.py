"""The safety promises: dry-run is always on, and nothing can reach a broker."""

import re
from pathlib import Path

import pytest

import paper_trader
from paper_trader.cli import main

from .conftest import history, random_walk, write_cache

SRC = Path(paper_trader.__file__).parent


def test_dry_run_is_a_constant():
    assert paper_trader.DRY_RUN is True


@pytest.mark.parametrize("flag", ["--no-dry-run", "--live"])
def test_live_mode_is_refused(flag, capsys):
    assert main([flag, "list"]) == 2
    assert "Refused" in capsys.readouterr().err


def test_only_the_data_modules_reach_the_network():
    """No module may import a networking or broker library, except the price and news downloads."""
    pattern = re.compile(r"^\s*(import|from)\s+(requests|urllib|http|socket|aiohttp|httpx|websocket|yfinance|ib_insync|ibapi|questrade)", re.M)
    offenders = {}
    for path in SRC.rglob("*.py"):
        hits = pattern.findall(path.read_text())
        if hits:
            offenders[path.name] = hits
    assert offenders == {"data.py": [("import", "yfinance")], "intraday.py": [("import", "yfinance")] * 2}


def test_no_order_placing_code():
    words = re.compile(r"place_?order|submit_?order|api_?key|password|account_?number", re.I)
    for path in SRC.rglob("*.py"):
        assert not words.search(path.read_text()), path.name


def test_fetch_reports_a_failed_download_even_with_a_cache(cache_dir, yahoo_down, capsys):
    """fetch is nothing but the download, so falling back to the cache would look as if it had worked."""
    write_cache(cache_dir, SPY=history([100, 101, 102]))
    with pytest.raises(ConnectionError):
        main(["fetch", "SPY"])
    assert "SPY" not in capsys.readouterr().out


def test_cli_end_to_end_offline(cache_dir, tmp_path, capsys):
    n = 700
    write_cache(
        cache_dir,
        SPY=history(random_walk(n, 21)),
        AGG=history(random_walk(n, 22, drift=0.0001, vol=0.003)),
        SHV=history(random_walk(n, 23, drift=0.00005, vol=0.0003)),
    )
    assert main(["list"]) == 0
    assert main(["backtest", "sma_cross", "-p", "fast=20", "-p", "slow=100", "--start", "2020-06-01", "--offline"]) == 0
    out = capsys.readouterr().out
    assert "SIMULATION ONLY" in out and "buy-and-hold" in out

    report = tmp_path / "r.md"
    assert main(["report", "--out", str(report), "--start", "2020-06-01", "--recent-years", "1", "--offline"]) == 0
    assert "Buy and hold SPY" in report.read_text()

    ledger = tmp_path / "ledger"
    assert main(["paper", "init", "sma_cross", "--start", "2022-01-03", "--ledger", str(ledger), "--offline"]) == 0
    assert main(["paper", "run", "--ledger", str(ledger), "--offline"]) == 0
    assert main(["paper", "status", "--ledger", str(ledger)]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and (ledger / "daily.csv").exists()
