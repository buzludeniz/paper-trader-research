# Day-trade backtest: 30-minute opening-range breakout

Made 30 Nov 2026. Simulation only: no broker, no real orders. A textbook opening-range breakout, used to test the tool. Not a recommendation.

**The rule.** Take the high and low of the first 30 minutes. Buy at the next bar's open after the first bar that closes above that high. Stop at the range low, target at twice the risk, sell at the close if neither is hit. One trade a day, none in the last hour.

**Costs.** Each preset's fee on the buy and the sale, conversion where it applies, and slippage of 0.05% or one cent a share (whichever is more) on every market fill. The account keeps both fees plus 2% back as a buffer and buys whole shares with the rest. The SPYM column buys whole SPYM shares at the first open with the same costs, holds them and keeps the dividends after tax.

**No look-ahead.** A signal uses only bars that have finished; the fill is the open of the bar after it; the stop and target are fixed at the fill. Sessions follow the NYSE calendar (holidays, 1 p.m. closes and the one-off closures since 2001), which matches every one of SPY's daily sessions on Yahoo from 2001 on. A day worked out by hand is replayed to the cent in tests/test_daytrade_accuracy.py.

**Monte Carlo.** Each of the paths draws trading sessions at random, with replacement, from the window. A drawn session repeats the rule's trade that day as a return on the shares (or nothing, on a day without a signal), and the preset's dollar fees are charged on every simulated trade. An account too small to pay the fees and buy a share stops trading.

**Past results, not a promise.** The windows are short, and the watchlist was picked today from stocks that are liquid now, which can flatter a backtest. The Monte Carlo only reshuffles the same sessions: it cannot show a market the window didn't have.

## 30-minute bars, last 60 days (the rule as specified)

60 sessions, 04 Sep 2026 to 30 Nov 2026. $500 to start. Watchlist: SPYM, XLF, F, T, PFE, INTC, SOFI, AAL, SNAP, NIO.

Yahoo Finance bars through yfinance. Newest bar: Mon 30 Nov 2026, 15:30 to 16:00 New York time (the last bar of that session).

| Fees | End value | Return | SPYM hold | Trades | Won | Avg win | Avg loss | Commissions | Conversion | Worst drop |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CIBC Investor's Edge ($6.95 a trade) | $10.62 | -97.9% | $470.19 (-6.0%) | 33 | 0% | - | -$14.83 (-10.07%) | $458.70 | $0.00 | -97.8% |
| Questrade ($0 a trade) | $400.16 | -20.0% | $477.14 (-4.6%) | 55 | 29% | $3.34 (+0.80%) | -$3.93 (-0.89%) | $0.00 | $0.00 | -26.5% |
| Wealthsimple ($0, 1.5% conversion each way) | $98.29 | -80.3% | $470.30 (-5.9%) | 55 | 2% | $2.77 (+2.74%) | -$7.49 (-3.01%) | $0.00 | $346.44 | -79.9% |
| before costs (no fee, slippage or conversion) | $439.64 | -12.1% | $477.37 (-4.5%) | 55 | 42% | $3.08 (+0.70%) | -$4.10 (-0.89%) | $0.00 | $0.00 | -20.5% |

Before costs the rule made 55 trades and won 42% of them (exits: close 45, stop 9, target 1); the average trade made -0.23% of the account.

The SPYM column is valued at each official close and keeps SPYM's dividends after the 15% US withholding a TFSA can't recover (converted where the preset converts): $1.02 at CIBC Investor's Edge, $1.02 at Questrade, $1.00 at Wealthsimple. It is not sold at the end; selling at the last close would cost $7.17 at CIBC Investor's Edge, $0.22 at Questrade, $6.67 at Wealthsimple.

### Monte Carlo (10,000 paths). Resampled past results, not a forecast.

**CIBC Investor's Edge ($6.95 a trade)**

| After | Chance below $500 | 5th pct | Median | 95th pct | SPYM hold: below $500 | SPYM median |
|---|---:|---:|---:|---:|---:|---:|
| 1 week (5 sessions) | >99% | $404 | $426 | $456 | 77% | $491 |
| 1 month (21 sessions) | 100% | $164 | $203 | $251 | 72% | $484 |
| 3 months (63 sessions) | 100% | $1 | $7 | $14 | 76% | $468 |

**Questrade ($0 a trade)**

| After | Chance below $500 | 5th pct | Median | 95th pct | SPYM hold: below $500 | SPYM median |
|---|---:|---:|---:|---:|---:|---:|
| 1 week (5 sessions) | 82% | $469 | $490 | $517 | 57% | $498 |
| 1 month (21 sessions) | 92% | $421 | $459 | $507 | 63% | $491 |
| 3 months (63 sessions) | 99% | $334 | $390 | $463 | 71% | $474 |

**Wealthsimple ($0, 1.5% conversion each way)**

| After | Chance below $500 | 5th pct | Median | 95th pct | SPYM hold: below $500 | SPYM median |
|---|---:|---:|---:|---:|---:|---:|
| 1 week (5 sessions) | >99% | $407 | $427 | $456 | 78% | $491 |
| 1 month (21 sessions) | 100% | $234 | $261 | $295 | 72% | $483 |
| 3 months (63 sessions) | 100% | $59 | $71 | $88 | 76% | $467 |

## 60-minute bars, last 2 years (a longer check with a 60-minute range)

728 sessions, 03 Jan 2024 to 30 Nov 2026. $500 to start. Watchlist: XLF, F, T, PFE, INTC, SOFI, AAL, SNAP, NIO. Yahoo keeps 30-minute bars for 60 days only, so this check uses the first hour as the range. SPYM's own hourly history has a gap, so the SPYM column follows SPY (its prices and dividends) scaled to SPYM's price.

Yahoo Finance bars through yfinance. Newest bar: Mon 30 Nov 2026, 15:30 to 16:00 New York time (the last bar of that session).

| Fees | End value | Return | SPYM hold | Trades | Won | Avg win | Avg loss | Commissions | Conversion | Worst drop |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CIBC Investor's Edge ($6.95 a trade) | $12.16 | -97.6% | $755.94 (+51.2%) | 35 | 0% | - | -$13.94 (-9.31%) | $486.50 | $0.00 | -97.5% |
| Questrade ($0 a trade) | $99.90 | -80.0% | $795.75 (+59.1%) | 640 | 38% | $2.21 (+0.85%) | -$2.36 (-0.91%) | $0.00 | $0.00 | -80.4% |
| Wealthsimple ($0, 1.5% conversion each way) | $3.19 | -99.4% | $756.00 (+51.2%) | 179 | 2% | $0.27 (+0.96%) | -$2.83 (-2.84%) | $0.00 | $479.17 | -99.3% |
| before costs (no fee, slippage or conversion) | $267.83 | -46.4% | $796.00 (+59.2%) | 642 | 46% | $3.37 (+0.86%) | -$3.55 (-0.90%) | $0.00 | $0.00 | -51.0% |

Before costs the rule made 642 trades and won 46% of them (exits: close 601, stop 38, target 3); the average trade made -0.09% of the account.

The SPYM column is valued at each official close and keeps SPYM's dividends after the 15% US withholding a TFSA can't recover (converted where the preset converts): $15.96 at CIBC Investor's Edge, $17.95 at Questrade, $15.72 at Wealthsimple. It is not sold at the end; selling at the last close would cost $7.30 at CIBC Investor's Edge, $0.39 at Questrade, $10.69 at Wealthsimple.

### Monte Carlo (10,000 paths). Resampled past results, not a forecast.

**CIBC Investor's Edge ($6.95 a trade)**

| After | Chance below $500 | 5th pct | Median | 95th pct | SPYM hold: below $500 | SPYM median |
|---|---:|---:|---:|---:|---:|---:|
| 1 week (5 sessions) | >99% | $408 | $432 | $462 | 70% | $495 |
| 1 month (21 sessions) | 100% | $179 | $224 | $275 | 50% | $500 |
| 3 months (63 sessions) | 100% | $1 | $7 | $14 | 37% | $513 |

**Questrade ($0 a trade)**

| After | Chance below $500 | 5th pct | Median | 95th pct | SPYM hold: below $500 | SPYM median |
|---|---:|---:|---:|---:|---:|---:|
| 1 week (5 sessions) | 69% | $473 | $494 | $516 | 42% | $502 |
| 1 month (21 sessions) | 82% | $435 | $475 | $522 | 37% | $507 |
| 3 months (63 sessions) | 93% | $368 | $430 | $508 | 31% | $520 |

**Wealthsimple ($0, 1.5% conversion each way)**

| After | Chance below $500 | 5th pct | Median | 95th pct | SPYM hold: below $500 | SPYM median |
|---|---:|---:|---:|---:|---:|---:|
| 1 week (5 sessions) | >99% | $410 | $433 | $461 | 72% | $494 |
| 1 month (21 sessions) | 100% | $245 | $275 | $312 | 51% | $500 |
| 3 months (63 sessions) | 100% | $68 | $84 | $104 | 38% | $513 |

## What this simulation can't capture

- **The real spread and the queue.** Slippage is a flat 0.05% or one cent a share. A thin stock, a fast open or a news spike can cost more; a patient limit order can cost less.
- **What happens inside a bar.** Only each bar's open, high, low and close are known. When a bar reaches both the stop and the target the stop is assumed first, and a stop fills at the stop price (less slippage) unless the next bar opens through it.
- **The time between the signal and the order.** The fill is the next bar's open, at once. A person reading an alert fills later, at another price.
- **Halts, partial fills and rejected orders.** Every order fills in full.
- **Hindsight in the watchlist.** The stocks were picked in November 2026 because they are liquid and cheap now. A stock that fell out of favour or was delisted earlier isn't in the test.
- **Yahoo's data.** Bars are free and unaudited: the hourly history misses 13 and 14 July 2026, has one bar on 30 January 2026, starts at 13:30 on 2 February 2026, and leaves out the 12:30 to 13:00 bar on early-close days (the rule then sells at the last bar there is). SPYM's own hourly history has a long gap, so the two-year window follows SPY scaled to SPYM's price.
- **Taxes and the account.** Gains are untaxed, as in a TFSA, but frequent trading in a TFSA can be treated by the CRA as business income and taxed. Currency rates are fixed at a 1.5% charge each way; real CAD/USD moves are left out.
- **The future.** These are past sessions. Nothing here says what the next ones will do.

