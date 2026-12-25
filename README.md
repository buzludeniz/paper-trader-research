# Can a simple trading rule beat holding the S&P 500?

A small research project: free market data, an honest simulator, and one question.

> **Past simulation only.** Nothing here is a forecast or investment advice, and nothing was bought or sold. The code
> has no broker connection, no live mode and no way to place an order. The rules tested are textbook examples, not
> recommendations.

## Headline

**Buying an S&P 500 fund and holding it beat every trading rule tested here.** The day-trading rule lost to it even
before costs, and costs made the gap far wider. A rule chosen on one period and then run once on a later one, as
planned in advance, also lost to the hold, at every broker's prices and before costs.

The message behind this repo is that **you will almost never beat the market**, whether your trades come from a rule
or from an AI model. To be exact about what the runs show: **only rules were tested. No AI model was tested.** The two
reasons the rules lost would hit an AI's day trades just the same: costs come out of every trade, and most of the
market's gain arrived overnight, when a day trader holds nothing. That part is an argument, not a measurement.

## The question

Can a rule that trades on its own, run on free data, end a period with more money than buying an S&P 500 fund on day
one and holding it, once the costs a small account pays are taken out?

## Data

Prices come from Yahoo Finance through [`yfinance`](https://github.com/ranaroussi/yfinance): free, no account, no key.
They are cached in `data/cache/`, which is not committed; the code that fetches them is (`src/paper_trader/data.py`,
`src/paper_trader/daytrade/intraday.py`).

| Study | Prices | Period |
|---|---|---|
| 1. Daily rules | Daily, adjusted for dividends: SPY, AGG, SHV | 3 Jan 2007 to 27 Nov 2026 |
| 2. Day trading | Hourly bars | 3 Jan 2024 to 30 Nov 2026 (728 sessions) |
| | 30-minute bars (Yahoo keeps 60 days) | 4 Sep to 30 Nov 2026 (60 sessions) |
| | Daily official opens, closes and dividends of SPY and SPYM, for the hold | same periods |

SPY and SPYM are both S&P 500 funds. SPYM costs about $86 a share against SPY's $730, so a $500 account can hold it.
Its own hourly history on Yahoo has a gap, so the two-year runs use SPY scaled to SPYM's price.

## Method

**Study 1: three daily rules, $10,000.** These are trend following (50- and 200-day averages), a 60/40 stock and bond
mix rebalanced monthly, and short-term dip buying (RSI-2). A rule decides on a day's close, and its order fills at the
next day's open.

**Study 2: an opening-range breakout, $500.**

- The range is the high and low of the first 30 minutes, or the first hour on hourly bars.
- The rule buys at the next bar's open after the first close above that high.
- It stops at the range low and takes profit at twice the risk; otherwise it sells at the close.
- It makes one trade a day, with no entry in the last hour.
- Watchlist: SPYM, XLF, F, T, PFE, INTC, SOFI, AAL, SNAP and NIO. The hourly runs leave SPYM out, except variant E.

Sessions follow the NYSE calendar: holidays, 1 p.m. closes, and every one-off closure since 2001. It matches all 6,515
of SPY's daily sessions on Yahoo since 2001. A signal uses only finished bars, and tests check that changing later bars
never changes an earlier decision. The hold buys whole SPYM shares at the first official open, at the same costs. It
keeps the dividends after 15% US withholding (the rate a Canadian TFSA can't recover) and is valued at each official
close.

**The out-of-sample test.** The plan was written before anything ran (this repository starts from a single commit, so its history can't show
that order):
[reports/out-of-sample-plan.md](reports/out-of-sample-plan.md).

1. Five variants of the rule (A to E) ran on a training period, 3 Jan 2024 to 30 Jun 2025.
2. The best one under Questrade's prices was picked.
3. The pick ran once on a test period it had never seen, 1 Jul 2025 to 30 Nov 2026.
4. Success meant ending above the hold under Questrade and under one other preset.

The plan said that if the pick failed, no more variants would be tried. It failed, and none were.

## Costs

| Preset | Commission | Currency conversion | Slippage |
|---|---|---|---|
| CIBC Investor's Edge | $6.95 a trade | none | 0.05% or 1¢ a share, whichever is more, on every fill |
| Questrade | $0 | none | same |
| Wealthsimple | $0 | 1.5% each way | same |
| Before costs | none | none | none |

These are each broker's published online prices for US stocks. Study 1 uses the $6.95 fee and 0.05% slippage. Study 2
reports every preset. The account keeps both fees and 2% back, and buys whole shares with the rest.

## Results

All figures are past simulation, not a forecast.

### Study 1: daily rules, $10,000, 3 Jan 2007 to 27 Nov 2026

| | End value | Per year | Per year before costs | Worst drop | Trades |
|---|---:|---:|---:|---:|---:|
| **Hold SPY** | **$73,597** | **+10.6%** | +10.6% | −55% | 1 |
| Trend following | $50,797 | +8.5% | +8.7% | −34% | 37 |
| 60/40, monthly | $39,615 | +7.2% | +7.8% | −36% | 259 |
| Dip buying (RSI-2) | $13,399 | +1.5% | +3.3% | −16% | 320 |

Over the last 10 years the hold made +14.5% a year, against +9.9%, +8.9% and +1.2% for the three rules. The rules fell
less in crashes, and grew much less. Full report: [reports/sample-backtest.md](reports/sample-backtest.md).

### Study 2: the day-trading rule against holding SPYM, $500

| Period | Rule: CIBC | Rule: Questrade | Rule: Wealthsimple | Rule before costs | Hold SPYM (Questrade) |
|---|---:|---:|---:|---:|---:|
| 4 Sep to 30 Nov 2026, 30-minute bars | $10.62 | $400.16 | $98.29 | $439.64 | $477.14 |
| 3 Jan 2024 to 30 Nov 2026, hourly bars | $12.16 | $99.90 | $3.19 | $267.83 | $795.75 |
| **Out of sample:** 1 Jul 2025 to 30 Nov 2026, pick E | **$62.92** | **$406.46** | **$51.88** | **$479.25** | **$587.63** |

The hold column uses Questrade's prices. At CIBC and Wealthsimple the hold ends $7 to $40 lower; the reports give
those values. The hold isn't sold at the end, and the day-trade report states what selling would cost.

- **Training.** Five variants were run. Changing the profit target (A, B, C) made almost no difference: 87% to 94% of
  their trades ended at the close, before either the stop or the target was hit. The pick, E, trades only the two funds
  (XLF and SPYM). It lost least in training: $409.46 from $500, against $665.17 for the hold.
- **Test.** E ended below the hold under every preset and before costs. Full tables:
  [reports/out-of-sample.md](reports/out-of-sample.md). One-page verdict: [reports/verdict.md](reports/verdict.md).
- **Two years.** Over 3 Jan 2024 to 30 Nov 2026 the rule made 640 trades at Questrade and won 38% of them. Detail and
  Monte Carlo: [reports/daytrade-backtest.md](reports/daytrade-backtest.md).

### Why: where the market's return came from

SPY, 3 Jan 2024 to 30 Nov 2026, from Yahoo's daily prices, before costs and tax:

| | Return |
|---|---:|
| Overnight (each close to the next open, dividends included) | +56.1% |
| Daytime (each open to its close) | +3.1% |
| Both | +60.9% |

A day trader is out of the market overnight. Buying SPYM at every open and selling at every close, with no rule at all
and before costs, ended the test period at $474.17 from $500. At $6.95 a trade, a round trip on $500 costs 2.8% of the
account before any gain.

## The replay page

[reports/sim-view.html](reports/sim-view.html) replays the backtest session by session and draws the Monte Carlo
paths. It is one self-contained file that makes no network requests: download it and open it in a browser. It holds
the simulated trades, the account values and the resampled paths, not Yahoo's raw price history.

![The replay page: the rule's account against holding SPYM, and 10,000 resampled paths](docs/replay-page.png)

## What could be wrong

- **One family of rules.** Five variants of one breakout rule and three daily rules were tested. Other rules, other
  markets and other years could differ, and no AI model was tested.
- **Short windows, one kind of market.** 2024 to 2026 was mostly a rising market. In a long fall, stepping aside can
  help: in study 1 the trend rule fell 34% at worst, against 55% for the hold in 2008 to 2009.
- **Hindsight in the watchlist.** The stocks were picked in November 2026 because they are liquid and cheap now. A
  stock that collapsed or was delisted earlier isn't in the test.
- **Fills are idealised.** Slippage is a flat 0.05% or 1¢. Each order fills in full at the next bar's open, with no
  delay, halt or partial fill. When a bar reaches both the stop and the target, the stop is assumed to come first.
- **Yahoo's data is free and unaudited.** The hourly history misses 13 and 14 July 2026, has one bar on 30 January
  2026, starts at 13:30 on 2 February 2026, and leaves out the last half hour on early-close days. The two-year runs
  stand SPY in for SPYM.
- **Tax and currency are simplified.** Gains are untaxed, as in a TFSA, though frequent trading in a TFSA can be taxed
  as business income. The dividend withholding is 15%. CAD/USD conversion is a fixed 1.5% charge with no rate moves.
- **The plan wasn't entirely blind.** Variant A's result over the whole window had been seen before the plan was
  written. B to E had not.
- **The code could be wrong.** The accounting is checked against a day worked out by hand, to the cent, at each
  preset, and the suite has 216 tests. That narrows the room for bugs but doesn't close it.

## How to reproduce

Needs [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer.

```bash
uv sync
```

```bash
uv run pytest
```

```bash
uv run paper-trader report
```

```bash
uv run paper-trader view
```

```bash
uv run paper-trader oos
```

- `report` runs study 1 and writes `reports/sample-backtest.md`.
- `view` runs study 2's backtest and Monte Carlo, and writes `reports/daytrade-backtest.md` and `reports/sim-view.html`.
- `oos` runs the out-of-sample test and writes `reports/out-of-sample.md`.

The tests use made-up prices and need no network. The three commands download from Yahoo into `data/cache/` first; add
`--offline` to use only the cache. Yahoo keeps 60 days of 30-minute bars and about 730 sessions of hourly bars, so a
later run sees a later window and gets different numbers. The figures above came from a cache made on 30 Nov 2026.
`oos` prints how many sessions each period actually had. If any of its prices end before the test period does, it stops
with an error and writes no report; `--refresh` downloads them again.

## Also in the repo

- **Paper trading:** `uv run paper-trader paper init sma_cross`, then `paper run` once a day after the US close.
  `paper status` shows the account. It runs a daily rule forward with pretend money next to a SPY hold. A sample run
  is in [reports/sample-paper-run.txt](reports/sample-paper-run.txt).
- **Your own daily rule:** subclass `Strategy` in `src/paper_trader/strategies/base.py`, give it a `name` and return
  target weights per day. Row *t* may use prices up to day *t* only. The engine checks this once per rule, before it
  trades: on up to 20 sample days it sends all later prices along two other paths and asks a copy of the rule again. What it
  decided up to that day must stay the same: if the decision for a day changes, the engine stops with an error that
  names the rule and that day. A rule that raises an error on all of these paths can't be checked and is refused too.
  The rule is asked up to 40 more times for this, so a slow one takes longer to start. The check is a sample: it can
  miss a rule that looks ahead on a few days only or was fitted to the whole period, and it can't tell that a setting
  was picked with hindsight.
- **Safety:** dry run is always on, and turning it off is refused. Tests check that no module imports a broker or
  networking library, apart from the price download.

## Licence

MIT. See [LICENSE](LICENSE).
