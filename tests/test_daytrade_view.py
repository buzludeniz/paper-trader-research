"""The replay page: its numbers are the report's, it needs no network, and it says what it is."""

import os
import re
from dataclasses import asdict
from datetime import date

import numpy as np
import pandas as pd
import pytest

from paper_trader.cli import main
from paper_trader.daytrade import montecarlo, view
from paper_trader.daytrade.fees import CUSHION
from paper_trader.daytrade.orb import OrbParams
from paper_trader.daytrade.report import Variant, build

from .conftest import history, write_cache
from .daytrade_helpers import breakout_day, flat_day, ny

DAYS = [date(2026, 11, d) for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13)]
PATHS = 300
MADE = date(2026, 11, 30)


def _day(k: int, d: date) -> pd.DataFrame:
    """Entry near 10.20, stop 9.90, target about 10.80: a target day, a stop day, then a day sold at the close."""
    kind = k % 3
    if kind == 0:
        return breakout_day(d, after=[(10.20, 10.95, 10.15, 10.90)])
    if kind == 1:
        return breakout_day(d, after=[(10.20, 10.25, 9.80, 9.85)])
    return breakout_day(d)


@pytest.fixture
def bars30():
    return {
        "F": pd.concat([_day(k, d) for k, d in enumerate(DAYS)]),
        "T": pd.concat([flat_day(d) for d in DAYS]),
        "SPYM": pd.concat([flat_day(d, 80.0 + 0.4 * k - 0.1 * k * k / 3) for k, d in enumerate(DAYS)]),
    }


@pytest.fixture
def run(bars30, tmp_path):
    v = Variant("30-minute test window", 30, OrbParams(30), bars30, bars30["SPYM"])
    text, data = view.write_view([v], 500.0, PATHS, tmp_path / "v.html", tmp_path / "r.md", made=MADE)
    _, results = build([v], cash=500.0, paths=PATHS, today=MADE)
    return v, text, data, results[v.name], (tmp_path / "v.html").read_text()


def test_the_run_has_wins_losses_and_every_exit(run):
    _, _, data, _, _ = run
    trades = data["windows"][0]["presets"]["free"]["trades"]
    assert {t["reason"] for t in trades} == {"target", "stop", "close"}
    assert any(t["pnl"] > 0 for t in trades) and any(t["pnl"] < 0 for t in trades)


def test_the_page_carries_the_reports_backtest_numbers(run):
    _, text, data, results, html = run
    assert view.embedded_data(html) == data
    w = data["windows"][0]
    assert list(w["presets"]) == ["cibc", "questrade", "wealthsimple", "free"]
    for key, bt in results.items():
        p, s = w["presets"][key], bt.stats()
        assert p["equity"] == [float(x) for x in bt.equity]
        assert p["hold_equity"] == [float(x) for x in bt.hold_equity]
        assert p["stats"]["trades"] == s["trades"]
        for k in ("end_value", "total_return", "hold_end_value", "commissions", "conversion", "worst_drop"):
            assert p["stats"][k] == s[k], k
        assert sum(t["commissions"] for t in p["trades"]) == pytest.approx(s["commissions"])
        assert sum(t["conversion"] for t in p["trades"]) == pytest.approx(s["conversion"])
        # the strings the page's table shows are the report's own
        assert f"{p['shown']['end_value']} | {p['shown']['total_return']} |" in text


def test_the_page_carries_the_reports_monte_carlo(run):
    _, text, data, results, _ = run
    for key, bt in results.items():
        mc = data["windows"][0]["presets"][key]["mc"]
        want = montecarlo.simulate(bt, paths=PATHS, seed=montecarlo.SEED)
        assert [{k: v for k, v in m.items() if k != "shown"} for m in mc] == [asdict(o) for o in want]
        if key == "free":
            continue  # the report's Monte Carlo tables cover the three fee presets
        for m in mc:
            s = m["shown"]
            row = (f"| {m['horizon']} ({m['sessions']} sessions) | {s['p_below_start']} | {s['p5']} | {s['median']} | "
                   f"{s['p95']} | {s['hold_p_below_start']} | {s['hold_median']} |")
            assert row in text


def _replay(data: dict, w: dict, key: str) -> list[dict]:
    """What the page's script computes, step for step, from what the page carries."""
    p, cash, L = w["presets"][key], data["cash"], data["longest"]
    draws = view.decode_draws(w["draws"], w["width"], data["paths"], L)
    r = np.array([np.nan if x is None else x for x in p["rule_returns"]])
    hr = np.array(p["hold_returns"])
    fee, fx = p["per_trade"], p["fx"]
    invested = (cash - fee) / (1 + fx)
    left = cash - fee - invested * (1 + fx)
    acct = np.empty((data["paths"], L + 1))
    hold = np.empty((data["paths"], L + 1))
    for i in range(data["paths"]):
        e, g = cash, 1.0
        acct[i, 0] = hold[i, 0] = cash
        for s in range(L):
            j = draws[i, s]
            if not np.isnan(r[j]):
                amount = max(e - (2 * fee + data["cushion"] * e), 0.0)
                if amount > 0:
                    e = e + amount * r[j] - 2 * fee
            g *= 1 + hr[j]
            acct[i, s + 1] = e
            hold[i, s + 1] = left + invested * g
    out = []
    for name, h in data["horizons"].items():
        a, b = acct[:, h], hold[:, h]
        out.append({
            "p_below_start": float((a < cash).mean()), "p5": float(np.percentile(a, 5)),
            "median": float(np.median(a)), "p95": float(np.percentile(a, 95)),
            "hold_p_below_start": float((b < cash).mean()), "hold_median": float(np.median(b)),
            "hold_p5": float(np.percentile(b, 5)), "hold_p95": float(np.percentile(b, 95)),
        })
    return out


def test_the_embedded_draws_rebuild_the_monte_carlo(run):
    _, _, data, _, _ = run
    assert data["cushion"] == CUSHION and data["seed"] == montecarlo.SEED
    w = data["windows"][0]
    for key, p in w["presets"].items():
        for got, want in zip(_replay(data, w, key), p["mc"]):
            for k, v in got.items():
                assert v == pytest.approx(want[k], rel=1e-12, abs=1e-9), (key, want["horizon"], k)


@pytest.mark.parametrize("n", [1, 60, 62, 63, 728, 3844])
def test_draws_round_trip(n):
    draws = montecarlo.draw_sessions(n, 50, 63, seed=7)
    text, width = view.encode_draws(draws, n)
    assert width == (1 if n <= 62 else 2) and len(text) == draws.size * width
    assert (view.decode_draws(text, width, 50, 63) == draws).all()


def test_draws_out_of_range_are_refused():
    with pytest.raises(ValueError):
        view.encode_draws(np.array([[0, 5]]), 5)
    with pytest.raises(ValueError):
        view.encode_draws(np.zeros((1, 1), dtype=int), 3845)


def test_the_page_needs_no_network_and_says_what_it_is(run):
    _, _, _, _, html = run
    lowered = html.lower()
    for banned in ("http://", "https://", "<script src", "<link", "@import", "url(", "fetch(", "xmlhttprequest",
                   "websocket", "<iframe", "<img"):
        assert banned not in lowered, banned
    start = html.index('id="sim-data">')
    page_only = html[:start] + html[html.index("</script>", start):]
    assert page_only.count(view.LABEL) == 2  # the sticky banner and the footer, with or without the script
    assert "/*SIM_DATA*/" not in html
    assert "<" not in html[start + len('id="sim-data">'):html.index("</script>", start)]


def test_script_json_cannot_close_the_script_element():
    assert "</script>" not in view.script_json({"x": "</script><b>"})
    with pytest.raises(ValueError):
        view.script_json({"x": float("nan")})


def test_view_command_writes_the_page_and_report_from_the_cache_only(bars30, tmp_path, monkeypatch, capsys):
    calls = []

    def loader(symbols, interval, refresh):
        calls.append((interval, refresh))
        return {s: bars30[s] for s in symbols if s in bars30} if interval == "30m" else {}

    def news_loader(symbols, offline):
        calls.append(("news", offline))
        return {"F": [{"title": "F news", "published": "2026-11-13T20:05:00Z", "provider": "Wire", "url": "u/f"}],
                "T": []}

    monkeypatch.setattr(view, "load_many", loader)
    monkeypatch.setattr(view, "load_news_many", news_loader)
    out, md = tmp_path / "page" / "sim-view.html", tmp_path / "page" / "report.md"
    assert main(["view", "--offline", "--paths", "200", "--out", str(out), "--report", str(md)]) == 0
    assert {r for i, r in calls if i != "news"} == {False} and ("news", True) in calls
    data = view.embedded_data(out.read_text())
    assert [w["short"] for w in data["windows"]] == ["30-min bars, 10 sessions"]
    assert data["paths"] == 200 and "not a forecast" in md.read_text()
    assert data["news"]["shown"] == "Headlines cached: 1 for 2 symbols, newest Fri 13 Nov 2026, 15:05 New York time."
    assert "SIMULATION ONLY" in capsys.readouterr().out


@pytest.mark.parametrize("cached_days, stop", [(10, []), (8, ["11 Nov 2026"])])
def test_view_command_keeps_the_dividends_when_yahoo_fails_but_daily_prices_are_cached(
        cached_days, stop, bars30, tmp_path, cache_dir, yahoo_down, monkeypatch):
    monkeypatch.setattr(view, "load_many", lambda symbols, interval, refresh: bars30 if interval == "30m" else {})
    monkeypatch.setattr(view, "load_news_many", lambda symbols, offline: {})
    # SPYM at $80 over the bars' ten sessions, 2 to 13 November, with $1 a share paid on the 9th
    spym = history([80.0] * 10, start="2026-11-02", dividends=[0, 0, 0, 0, 0, 1, 0, 0, 0, 0])
    write_cache(cache_dir, SPYM=spym.iloc[:cached_days])
    os.utime(cache_dir / "SPYM.csv", (0, 0))  # written long ago
    md = tmp_path / "r.md"
    assert main(["view", "--paths", "200", "--out", str(tmp_path / "v.html"), "--report", str(md)]) == 0
    text = md.read_text()
    assert "$5.10 at Questrade" in text  # 6 shares x $1 x 85% after the US withholding tax
    assert re.findall("daily prices stop on (.*?):", text) == stop  # said only when they end before the bars do


def test_every_window_is_stamped_with_its_newest_bar(run):
    _, text, data, _, html = run
    s = data["windows"][0]["stamp"]
    assert s["start"] == "2026-11-13T15:30:00-05:00" and s["end"] == "2026-11-13T16:00:00-05:00"
    assert s["behind"] == {}
    assert f"Yahoo Finance bars through yfinance. {s['shown']}" in text
    assert 'id="bt-stamp"' in html and 'id="mc-stamp"' in html


def test_a_session_still_running_is_left_out(bars30):
    today = date(2026, 11, 30)
    with_today = {s: pd.concat([df, flat_day(today, n=4)]) for s, df in bars30.items()}

    def loader(symbols, interval, refresh):
        return {s: with_today[s] for s in symbols if s in with_today} if interval == "30m" else {}

    def no_daily(symbol, refresh):
        raise FileNotFoundError(symbol)

    midday = view.load_variants(False, loader, now=ny(2026, 11, 30, 11, 45), daily_loader=no_daily)
    assert max(midday[0].bars["F"].index.date) == date(2026, 11, 13)
    assert max(midday[0].bench.index.date) == date(2026, 11, 13)
    assert midday[0].daily is None  # no daily prices: the report says the hold has no dividends
    evening = view.load_variants(False, loader, now=ny(2026, 11, 30, 16, 1), daily_loader=no_daily)
    assert max(evening[0].bars["F"].index.date) == today


def test_view_command_without_bars_says_so(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(view, "load_many", lambda symbols, interval, refresh: {})
    assert main(["view", "--offline", "--out", str(tmp_path / "v.html"), "--report", str(tmp_path / "r.md")]) == 1
    assert "No cached" in capsys.readouterr().err
    assert not (tmp_path / "v.html").exists()
