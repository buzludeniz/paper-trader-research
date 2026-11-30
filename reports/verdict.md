# Verdict: no rule tested here beat holding the S&P 500 fund

30 Nov 2026. Past simulation only: not a forecast, not advice. Nothing was bought or sold.

**The question.** Could a simple day-trading rule, run on free Yahoo Finance data with a $500 account, beat buying an
S&P 500 fund (SPYM) and holding it, after the costs a small Canadian account pays?

**The answer here is no.** Five variations of an opening-range breakout were run on January 2024 to June 2025. The best
one (E: trade only the two funds, XLF and SPYM) was then run alone on July 2025 to November 2026, which it had not been
chosen on. It ended below the hold under every fee preset. It also ended below the hold before any cost at all.

| Test period, $500 at the start | CIBC ($6.95 a trade) | Questrade ($0) | Wealthsimple (1.5% FX each way) | Before costs |
|---|---:|---:|---:|---:|
| The rule (E) | $62.92 | $406.46 | $51.88 | $479.25 |
| Holding SPYM | $580.68 | $587.63 | $581.02 | $587.85 |

The full tables are in [out-of-sample.md](out-of-sample.md). The plan behind them,
[out-of-sample-plan.md](out-of-sample-plan.md), was written before the run.

## Why, from the numbers

1. **The market's gain came overnight.** From January 2024 to November 2026, SPY gained 56.1% from each close to the
   next open (dividends included) and 3.1% from each open to its close. A day trader is out of the market overnight. Even
   SPYM itself, bought at every open and sold at every close before costs, ended the test period at $474.17.
2. **Costs come out of every trade, and a small account feels them.** On $500, CIBC's two $6.95 fees are 2.8% of the
   account per round trip, and Wealthsimple's conversion is 3% per round trip. Even at $0 commission, the simulation
   charges 0.05% or one cent a share on each side, whichever is more. One cent on a $5 stock is 0.2%.
3. **The rule had nothing to overcome those with.** Before costs, the chosen rule lost 4.2% while the hold gained 17.6%.

## What this shows and what it doesn't

- It tested five variations of one well-known rule, on nine US stocks and funds, over 35 months of hourly bars. It says
  nothing about other rules, other markets or other years.
- **No AI model was tested.** A local language-model news filter was planned. The free headlines on hand were 10 per
  symbol over three weeks, far too few to calibrate it, so it was left out.
- The point that "you will almost never beat the market using an AI model" goes further than these runs. The reasons
  above are an argument for it: an AI that picks day trades still pays the same costs, and still misses the overnight
  return. They are not a test of it.
- Rule A's result over the whole window had been seen before the plan was written. Rules B to E had not.
- Per the plan, no further variants were tried after this result.

Reproduce with `uv run paper-trader oos` (it fetches from Yahoo Finance into a local cache first).
