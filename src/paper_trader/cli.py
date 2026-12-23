"""Command line: paper-trader fetch | list | backtest | report | view | paper init/run/status.

Every command is a simulation. There is no live mode: --no-dry-run and --live are refused.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import DRY_RUN
from .data import load_prices
from .engine import CIBC_INVESTORS_EDGE_FEE, Costs
from .strategies import EXAMPLES, REGISTRY, make_strategy, parse_params

PROJECT = Path(__file__).resolve().parents[2]
BANNER = "paper-trader: SIMULATION ONLY. No broker connection, no real orders."
REFUSAL = (
    "Refused: paper-trader has no live mode and cannot place real orders. "
    "It only backtests and paper trades with pretend money."
)


def _costs(args: argparse.Namespace) -> Costs:
    return Costs(fee_per_trade=args.fee, slippage=args.slippage, min_order_value=args.min_order)


def _add_cost_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--cash", type=float, default=10_000.0, help="starting cash in USD (default 10000)")
    p.add_argument("--fee", type=float, default=CIBC_INVESTORS_EDGE_FEE, help="fee per trade (default 6.95)")
    p.add_argument("--slippage", type=float, default=0.0005, help="fraction worse than the open per fill (default 0.0005)")
    p.add_argument("--min-order", type=float, default=100.0, help="skip trims/top-ups smaller than this (default 100)")
    p.add_argument("--benchmark", default="SPY", help="S&P 500 ETF to buy and hold for comparison (default SPY)")


def _add_data_args(p: argparse.ArgumentParser) -> None:
    g = p.add_mutually_exclusive_group()
    g.add_argument("--offline", action="store_true", help="use only the local cache, never download")
    g.add_argument("--refresh", action="store_true", help="re-download prices even if the cache is fresh")


def _refresh(args: argparse.Namespace) -> bool | str:
    return False if args.offline else (True if args.refresh else "auto")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paper-trader", description=BANNER)
    parser.add_argument(
        "--dry-run",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="always on; turning it off is refused",
    )
    parser.add_argument("--live", action="store_true", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("fetch", help="download daily prices into the local cache")
    p.add_argument("symbols", nargs="+")

    sub.add_parser("list", help="list the built-in example strategies")

    p = sub.add_parser("backtest", help="backtest one strategy against buy-and-hold")
    p.add_argument("strategy", help="built-in name, or module.path:ClassName for your own")
    p.add_argument("-p", "--param", action="append", metavar="NAME=VALUE", help="strategy parameter, repeatable")
    p.add_argument("--start", default="2007-01-01")
    p.add_argument("--end", default=None)
    p.add_argument("--trades", action="store_true", help="also print every simulated fill")
    _add_cost_args(p)
    _add_data_args(p)

    p = sub.add_parser("report", help="backtest all example strategies and write a Markdown report")
    p.add_argument("--out", type=Path, default=PROJECT / "reports" / "sample-backtest.md")
    p.add_argument("--start", default="2007-01-01")
    p.add_argument("--recent-years", type=int, default=10)
    _add_cost_args(p)
    _add_data_args(p)

    p = sub.add_parser("view", help="write the day-trade replay page (backtest and Monte Carlo) and its report")
    p.add_argument("--out", type=Path, default=PROJECT / "reports" / "sim-view.html")
    p.add_argument("--report", type=Path, default=PROJECT / "reports" / "daytrade-backtest.md",
                   help="the Markdown report written from the same run")
    p.add_argument("--cash", type=float, default=500.0, help="pretend starting cash in USD (default 500)")
    p.add_argument("--paths", type=int, default=10_000, help="Monte Carlo paths (default 10000)")
    _add_data_args(p)

    p = sub.add_parser("oos", help="run the preregistered out-of-sample test (reports/out-of-sample-plan.md)")
    p.add_argument("--out", type=Path, default=PROJECT / "reports" / "out-of-sample.md")
    _add_data_args(p)

    paper = sub.add_parser("paper", help="paper trade with pretend money").add_subparsers(dest="paper_cmd", required=True)
    p = paper.add_parser("init", help="start a new paper account")
    p.add_argument("strategy")
    p.add_argument("-p", "--param", action="append", metavar="NAME=VALUE")
    p.add_argument("--start", default=None, help="first trading day to process (default: the latest one)")
    p.add_argument("--ledger", type=Path, default=PROJECT / "ledger")
    _add_cost_args(p)
    _add_data_args(p)
    p = paper.add_parser("run", help="process every trading day since the last run and print summaries")
    p.add_argument("--ledger", type=Path, default=PROJECT / "ledger")
    _add_data_args(p)
    p = paper.add_parser("status", help="show the paper account")
    p.add_argument("--ledger", type=Path, default=PROJECT / "ledger")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.live or not args.dry_run or not DRY_RUN:
        print(REFUSAL, file=sys.stderr)
        return 2
    print(BANNER)

    if args.command == "fetch":
        prices = load_prices(args.symbols, refresh=True, fallback=False)
        for sym in prices.symbols:
            col = prices.close[sym].dropna()
            print(f"{sym}: {len(col)} days, {col.index[0].date()} to {col.index[-1].date()}")
        return 0

    if args.command == "list":
        for name, cls in REGISTRY.items():
            role = "benchmark" if name == "buy_hold" else "example, not a recommendation"
            print(f"{name:18s} {cls.description}  ({role})")
        return 0

    if args.command == "backtest":
        from .report import compare, console_summary

        strat = make_strategy(args.strategy, **parse_params(args.param))
        prices = load_prices(set(strat.symbols) | {args.benchmark}, refresh=_refresh(args))
        c = compare(strat, prices, _costs(args), args.cash, args.start, args.end, args.benchmark.upper())
        print(console_summary(c))
        if args.trades:
            for f in c.result.fills:
                print(f"  {f.date.date()} {f.side:4s} {f.shares:6d} {f.symbol:5s} @ {f.price:10.2f}  fee {f.fee:.2f}")
        return 0

    if args.command == "report":
        from .report import build_report

        strategies = [make_strategy(n) for n in EXAMPLES]
        symbols = set().union(*(s.symbols for s in strategies)) | {args.benchmark}
        prices = load_prices(symbols, refresh=_refresh(args))
        chart = args.out.with_name(args.out.stem + "-equity.png")
        text = build_report(
            prices, strategies, _costs(args), args.cash, args.start, args.recent_years,
            benchmark=args.benchmark.upper(), chart_path=chart, chart_link=chart.name,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
        print(f"Wrote {args.out}")
        return 0

    if args.command == "view":
        from .daytrade import view

        variants = view.load_variants(_refresh(args))
        if not variants:
            print("No cached 30-minute bars for SPYM: run without --offline once to download them.", file=sys.stderr)
            return 1
        news = view.load_headlines(_refresh(args))
        view.write_view(variants, args.cash, args.paths, args.out, args.report, news=news)
        print(f"Wrote {args.out} and {args.report}. Open the page in a browser; it needs no network.")
        return 0

    if args.command == "oos":
        from .daytrade import out_of_sample

        result = out_of_sample.run(out_of_sample.load_inputs(_refresh(args)))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(out_of_sample.report(result) + "\n")
        print(f"Wrote {args.out}. Pick: {result.chosen}. The plan's bar met: {'yes' if result.success() else 'no'}.")
        return 0

    if args.command == "paper":
        from .paper import init_paper, run_paper, status_text

        if args.paper_cmd == "status":
            print(status_text(args.ledger))
            return 0
        refresh = _refresh(args)

        def load(symbols: list[str]):
            return load_prices(symbols, adjusted=False, refresh=refresh)

        if args.paper_cmd == "init":
            state = init_paper(
                args.ledger, args.strategy, parse_params(args.param), args.cash, _costs(args),
                args.benchmark, load, args.start,
            )
            print(f"Paper account created in {args.ledger}: {state.strategy}, ${state.initial_cash:,.2f}, "
                  f"first day {state.start}. Run `paper-trader paper run` after each market close.")
            return 0
        if args.paper_cmd == "run":
            run_paper(args.ledger, load)
            return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
