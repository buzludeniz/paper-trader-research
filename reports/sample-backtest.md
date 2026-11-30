# Sample backtest report

Generated 2026-11-30 from daily prices up to 2026-11-27. **Simulation only.** The strategies are textbook examples, not recommendations, and nothing here is investment advice.

## Settings

- Starting cash: $10,000 (USD), whole shares only, leftover cash earns 0%.
- Fee: $6.95 per trade (CIBC Investor's Edge online price). Slippage: 0.05% worse than the open on every fill. Trims and top-ups under $100 are skipped.
- A strategy decides on a day's close; its trades fill at the next day's open.
- Prices: Yahoo Finance daily data via `yfinance` (no account or key), adjusted so dividends are reinvested for every strategy and the benchmark alike.
- Benchmark: buy SPY (an S&P 500 ETF) on the first day and hold it, paying the same fee and slippage.
- Not modelled: currency conversion from CAD, taxes, the 15% US tax withheld on dividends, and the cost of your time.

The example strategies:

- **sma_cross**: Trend following: in the S&P 500 while the 50-day average is above the 200-day, else short-term Treasuries. `sma_cross(symbol=SPY, fast=50, slow=200, risk_off=SHV)`
- **monthly_rebalance**: Classic 60/40: 60% S&P 500 ETF, 40% US bond ETF, rebalanced on the first trading day of each month. `monthly_rebalance(weights=SPY=0.6,AGG=0.4)`
- **rsi2**: Short-term dip buying: buy the S&P 500 ETF after a sharp 2-day drop in an uptrend, sell on the bounce. `rsi2(symbol=SPY, rsi_len=2, entry=10.0, trend=200, exit_ma=5)`

## Full period: 2007-01-03 to 2026-11-27

| Strategy | End value | Total return | Per year | Per year before costs | vs buy-and-hold, per year | Worst drop | Trades | Fees paid |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Buy and hold SPY** (benchmark) | $73,597 | +636.0% | +10.6% | +10.6% | — | -55.0% | 1 | $6.95 |
| sma_cross | $50,797 | +408.0% | +8.5% | +8.7% | **-2.0%** | -33.6% | 37 | $257.15 |
| monthly_rebalance | $39,615 | +296.1% | +7.2% | +7.8% | **-3.4%** | -36.3% | 259 | $1,800.05 |
| rsi2 | $13,399 | +34.0% | +1.5% | +3.3% | **-9.1%** | -15.7% | 320 | $2,224.00 |

"Per year" is the compounded average yearly return after fees and slippage. "Before costs" reruns the same strategy with no fee and no slippage, to show how much the costs took. "Worst drop" is the largest fall from a high to a later low.

## Last 10 years: 2016-11-28 to 2026-11-27

| Strategy | End value | Total return | Per year | Per year before costs | vs buy-and-hold, per year | Worst drop | Trades | Fees paid |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Buy and hold SPY** (benchmark) | $38,608 | +286.1% | +14.5% | +14.5% | — | -33.7% | 1 | $6.95 |
| sma_cross | $25,671 | +156.7% | +9.9% | +10.1% | **-4.6%** | -33.2% | 17 | $118.15 |
| monthly_rebalance | $23,400 | +134.0% | +8.9% | +9.4% | **-5.6%** | -21.1% | 92 | $639.40 |
| rsi2 | $11,213 | +12.1% | +1.2% | +3.2% | **-13.3%** | -15.0% | 176 | $1,223.20 |

"Per year" is the compounded average yearly return after fees and slippage. "Before costs" reruns the same strategy with no fee and no slippage, to show how much the costs took. "Worst drop" is the largest fall from a high to a later low.

## Growth of $10,000, full period

![Account value over time](sample-backtest-equity.png)

## Year by year, full period

| Year | Buy and hold SPY | sma_cross | monthly_rebalance | rsi2 |
|---|---:|---:|---:|---:|
| 2007 | +5.3% | +5.6% | +4.9% | -4.3% |
| 2008 | -36.7% | +2.8% | -21.5% | +0.0% |
| 2009 | +26.2% | +21.3% | +15.7% | +9.0% |
| 2010 | +15.0% | +3.5% | +11.1% | +0.6% |
| 2011 | +1.9% | -6.6% | +4.0% | -8.4% |
| 2012 | +15.9% | +11.0% | +10.2% | +10.8% |
| 2013 | +32.2% | +32.2% | +16.7% | +5.5% |
| 2014 | +13.4% | +13.4% | +9.9% | +0.1% |
| 2015 | +1.2% | -5.8% | +0.8% | +2.4% |
| 2016 | +12.0% | +0.5% | +7.6% | +1.9% |
| 2017 | +21.7% | +21.6% | +13.8% | +2.6% |
| 2018 | -4.6% | +1.1% | -2.7% | -8.0% |
| 2019 | +31.2% | +16.6% | +21.2% | +1.2% |
| 2020 | +18.3% | -7.8% | +14.4% | +5.0% |
| 2021 | +28.7% | +28.5% | +15.1% | +8.1% |
| 2022 | -18.2% | -7.8% | -16.0% | -3.3% |
| 2023 | +26.1% | +19.5% | +17.1% | -2.5% |
| 2024 | +24.9% | +24.7% | +14.5% | +8.6% |
| 2025 | +17.7% | +0.8% | +13.1% | +4.8% |
| 2026 (to date) | +7.6% | +7.6% | +4.3% | -1.9% |

## Worst drops, full period

| Strategy | Worst drop | From the high on | To the low on | Back to the high on |
|---|---:|---|---|---|
| Buy and hold SPY | -55.0% | 2007-10-09 | 2009-03-09 | 2012-08-16 |
| sma_cross | -33.6% | 2020-02-19 | 2020-03-23 | 2021-06-14 |
| monthly_rebalance | -36.3% | 2007-10-09 | 2009-03-09 | 2011-01-27 |
| rsi2 | -15.7% | 2010-05-10 | 2011-08-08 | 2013-01-02 |

## Does the starting amount matter?

The fee is a flat $6.95 per trade, so it costs a small account more, as a share of the money, than a large one. Each cell is the strategy's yearly return minus buy-and-hold's over the full period.

| Starting cash | sma_cross | monthly_rebalance | rsi2 |
|---:|---:|---:|---:|
| $5,000 | -2.1% (fees $257) | -3.4% (fees $945) | -10.3% (fees $2,224) |
| $10,000 | -2.0% (fees $257) | -3.4% (fees $1,800) | -9.1% (fees $2,224) |
| $50,000 | -2.0% (fees $257) | -3.0% (fees $2,961) | -8.3% (fees $2,224) |

## Caveats

- One historical path. A rule that worked from 2007 to now can stop working, and these rules were already famous before 2007, so the results are not a forecast.
- The start date matters: the full period begins just before the 2008 crash, which flatters rules that step aside in downturns. Compare it with the last-10-years table.
- Daily data only; fills at the open with a fixed slippage are an approximation.
- Frequent trading inside a TFSA can lead the CRA to treat gains as business income.
