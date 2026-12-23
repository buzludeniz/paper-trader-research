"""The replay page: one self-contained HTML file that plays back a real run.

``paper-trader view`` runs the day-trade backtest and the Monte Carlo (the same code
and the same seed as the report), then writes reports/sim-view.html and the Markdown
report from that one run, so the two always agree.

The page needs no network and no other file. It carries the run as JSON:

- the backtest, session by session: the account, the SPYM hold, every trade and its fees;
- the Monte Carlo's inputs: the rule's per-session returns, SPYM's, each preset's fees
  and the seeded draws (which past session each path repeats at each step).

The page recomputes every path from those draws with the arithmetic of
``montecarlo.simulate``, then checks its numbers against the report's, which are
embedded too. Nothing is invented or smoothed: what it draws is what the run did.
"""

from __future__ import annotations

import json
import logging
import math
import string
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from ..data import NEW_YORK, load_history
from . import montecarlo
from .backtest import BENCHMARK, WATCHLIST, DayBacktest
from .fees import CUSHION, PRESETS
from .intraday import closed_sessions, load_many, load_news_many
from .report import Variant, build, data_stamp, default_variants, usd

log = logging.getLogger(__name__)
TEMPLATE = Path(__file__).with_name("sim_view.html")
PLACEHOLDER = "/*SIM_DATA*/null"
ALPHABET = string.digits + string.ascii_uppercase + string.ascii_lowercase  # 62 symbols, none needs escaping
LABEL = "Simulation: past results resampled, not a forecast, not advice. Nothing is bought."
ORDER = [*PRESETS, "free"]
SHORT = {"cibc": "CIBC $6.95", "questrade": "Questrade $0", "wealthsimple": "Wealthsimple 1.5% FX",
         "free": "Before costs"}


def encode_draws(draws: np.ndarray, n: int) -> tuple[str, int]:
    """The draw matrix as text: one symbol per draw (two when there are more than 62 sessions)."""
    if n <= len(ALPHABET):
        width = 1
    elif n <= len(ALPHABET) ** 2:
        width = 2
    else:
        raise ValueError(f"{n} sessions is too many to encode")
    flat = np.asarray(draws).ravel()
    if flat.size and (flat.min() < 0 or flat.max() >= n):
        raise ValueError("a draw points outside the backtest window")
    sym = np.array(list(ALPHABET))
    if width == 1:
        return "".join(sym[flat]), 1
    return "".join(np.column_stack([sym[flat // len(ALPHABET)], sym[flat % len(ALPHABET)]]).ravel()), 2


def decode_draws(text: str, width: int, paths: int, longest: int) -> np.ndarray:
    index = {c: k for k, c in enumerate(ALPHABET)}
    vals = [index[c] for c in text]
    if width == 2:
        vals = [a * len(ALPHABET) + b for a, b in zip(vals[0::2], vals[1::2])]
    return np.array(vals, dtype=int).reshape(paths, longest)


def _num(x) -> float | None:
    """JSON has no NaN: a missing number is null."""
    x = float(x)
    return x if math.isfinite(x) else None


def _shown_outcome(o: montecarlo.Outcome) -> dict:
    """The Monte Carlo numbers exactly as the report prints them."""
    return {
        "p_below_start": montecarlo.chance(o.p_below_start),
        "p5": f"${o.p5:,.0f}",
        "median": f"${o.median:,.0f}",
        "p95": f"${o.p95:,.0f}",
        "hold_p_below_start": montecarlo.chance(o.hold_p_below_start),
        "hold_median": f"${o.hold_median:,.0f}",
        "hold_p5": f"${o.hold_p5:,.0f}",
        "hold_p95": f"${o.hold_p95:,.0f}",
    }


def preset_data(bt: DayBacktest, paths: int, seed: int) -> dict:
    s = bt.stats()
    where = {d: k for k, d in enumerate(bt.days)}
    outcomes = montecarlo.simulate(bt, paths=paths, seed=seed)
    n = s["trades"]
    return {
        "label": bt.fees.label,
        "short": SHORT.get(bt.fees.name, bt.fees.name),
        "per_trade": bt.fees.per_trade,
        "fx": bt.fees.fx,
        "equity": [float(v) for v in bt.equity],
        "hold_equity": [float(v) for v in bt.hold_equity],
        "hold_shares": int(bt.hold_shares),
        "rule_returns": [_num(v) for v in bt.rule_returns.reindex(bt.days)],
        "hold_returns": [float(v) for v in bt.hold_returns.reindex(bt.days)],
        "trades": [
            {
                "i": where[t.day], "symbol": t.symbol, "shares": t.shares, "entry": t.entry, "exit": t.exit,
                "reason": t.exit_reason.split(" ")[0], "pnl": t.pnl, "commissions": t.commissions,
                "conversion": t.fx_buy + t.fx_sell,
            }
            for t in bt.trades
        ],
        "stats": {
            "trades": n,
            **{k: _num(s[k]) for k in ("win_rate", "end_value", "total_return", "hold_end_value", "hold_return",
                                       "commissions", "conversion", "worst_drop")},
        },
        "shown": {
            "end_value": usd(s["end_value"]),
            "total_return": f"{s['total_return']:+.1%}",
            "hold_end_value": usd(s["hold_end_value"]),
            "hold_return": f"{s['hold_return']:+.1%}",
            "won": f"{s['win_rate']:.0%}" if n else "-",
            "commissions": usd(s["commissions"]),
            "conversion": usd(s["conversion"]),
            "worst_drop": f"{s['worst_drop']:.1%}",
        },
        "mc": [{**asdict(o), "shown": _shown_outcome(o)} for o in outcomes],
    }


def window_data(v: Variant, results: dict[str, DayBacktest], paths: int, seed: int) -> dict:
    any_bt = results["free"]
    days = any_bt.days
    longest = max(montecarlo.HORIZONS.values())
    text, width = encode_draws(montecarlo.draw_sessions(len(days), paths, longest, seed), len(days))
    return {
        "name": v.name,
        "short": f"{v.bar_minutes}-min bars, {len(days)} sessions",
        "bar_minutes": v.bar_minutes,
        "note": v.note,
        "days": [d.isoformat() for d in days],
        "watchlist": list(any_bt.watchlist),
        "stamp": data_stamp(v),
        "draws": text,
        "width": width,
        "presets": {key: preset_data(results[key], paths, seed) for key in ORDER if key in results},
    }


def news_summary(news: dict[str, list[dict]] | None) -> dict | None:
    """How many headlines the run has cached, and the newest one's time (not used by the rule yet)."""
    if news is None:
        return None
    items = [it for v in news.values() for it in v]
    newest = max((it["published"] for it in items if it.get("published")), default=None)
    shown = f"Headlines cached: {len(items)} for {len(news)} symbols"
    if newest:
        t = pd.Timestamp(newest)
        t = (t.tz_localize("UTC") if t.tzinfo is None else t).tz_convert(NEW_YORK)
        shown += f", newest {t:%a %d %b %Y, %H:%M} New York time"
    return {"symbols": len(news), "headlines": len(items), "newest": newest, "shown": shown + "."}


def view_data(variants: list[Variant], all_results: dict[str, dict[str, DayBacktest]], cash: float,
              paths: int, seed: int = montecarlo.SEED, made: date | None = None,
              news: dict[str, list[dict]] | None = None) -> dict:
    return {
        "label": LABEL,
        "made": (made or date.today()).isoformat(),
        "news": news_summary(news),
        "cash": float(cash),
        "cushion": CUSHION,
        "paths": paths,
        "seed": seed,
        "benchmark": BENCHMARK,
        "horizons": montecarlo.HORIZONS,
        "longest": max(montecarlo.HORIZONS.values()),
        "alphabet": ALPHABET,
        "windows": [window_data(v, all_results[v.name], paths, seed) for v in variants],
    }


def script_json(data: dict) -> str:
    """JSON that is safe inside a <script> element: no '<' at all, so no '</script>'."""
    return json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")


def render(data: dict) -> str:
    page = TEMPLATE.read_text()
    if page.count(PLACEHOLDER) != 1:
        raise RuntimeError(f"{TEMPLATE.name} must hold the data placeholder exactly once")
    return page.replace(PLACEHOLDER, script_json(data))


def embedded_data(html: str) -> dict:
    """Read the data back out of a written page (for tests and checks)."""
    start = html.index('<script type="application/json" id="sim-data">') + len(
        '<script type="application/json" id="sim-data">')
    return json.loads(html[start:html.index("</script>", start)])


def load_variants(refresh: bool | str = "auto", loader=None, now: datetime | None = None,
                  daily_loader=None) -> list[Variant]:
    """Both backtest windows, from the bar cache (downloading only what is missing or stale).

    Only sessions that have closed by ``now`` are kept: see intraday.closed_sessions.
    """
    loader = loader or load_many
    now = now or datetime.now(NEW_YORK)
    bars30 = closed_sessions(loader(WATCHLIST, "30m", refresh=refresh), now)
    bars60 = closed_sessions(loader([s for s in WATCHLIST if s != BENCHMARK], "60m", refresh=refresh), now)
    spy60 = closed_sessions(loader(["SPY"], "60m", refresh=refresh), now).get("SPY")
    if BENCHMARK not in bars30:
        return []
    daily = {s: daily_prices(s, refresh, daily_loader) for s in (BENCHMARK, "SPY")}
    return default_variants(bars30, bars60, spy60, daily[BENCHMARK], daily["SPY"])


def daily_prices(symbol: str, refresh: bool | str, loader=None) -> pd.DataFrame | None:
    """One fund's daily Open, Close and Dividends from the price cache, or None (logged) if there are none.

    The report then says its hold has no dividends, rather than stopping the run.
    """
    try:
        return (loader or load_history)(symbol, refresh=refresh)
    except Exception as exc:  # nothing cached, and offline or Yahoo refused: the report says so
        log.warning("No daily prices for %s, so its hold has no dividends: %s", symbol, exc)
        return None


def load_headlines(refresh: bool | str = "auto", loader=None) -> dict[str, list[dict]]:
    """The watchlist's cached headlines, refreshed from Yahoo unless the run is offline."""
    return (loader or load_news_many)(WATCHLIST, offline=refresh is False)


def write_view(variants: list[Variant], cash: float, paths: int, out_html: Path, out_md: Path | None,
               made: date | None = None, news: dict[str, list[dict]] | None = None) -> tuple[str, dict]:
    """Run the backtests and Monte Carlo once; write the page and (unless None) the Markdown report."""
    text, all_results = build(variants, cash=cash, paths=paths, today=made)
    data = view_data(variants, all_results, cash, paths, montecarlo.SEED, made, news)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(render(data))
    if out_md is not None:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(text + "\n")
    return text, data
