# Out-of-sample plan

Written on 30 Nov 2026, before any of the candidates below was run on either period. It is committed on its own, so its
commit comes before the commit that holds the results (`git log -- reports/out-of-sample-plan.md`).

> Note added on publication: the two commits above are in the project's private working history. This public repository
> starts from a single commit, so its history can't show that order. Nothing else in this plan was changed.

## The question

Does any of a few simple variations of the opening-range breakout beat holding SPYM (an S&P 500 fund) after fees, on
sessions the variation was not chosen on?

## What was already seen

Rule A below was run over the whole window (2024-01-03 to 2026-11-30) for `reports/daytrade-backtest.md`, so its
whole-window result was seen before this plan: it lost to the hold at every fee preset. The test period is therefore not
untouched for rule A. Rules B to E and the baseline have not been run on any period.

## Data

- Yahoo Finance 60-minute bars from the local cache, 2024-01-03 to 2026-11-30, for XLF, F, T, PFE, INTC, SOFI, AAL,
  SNAP and NIO (the report's 60-minute watchlist), and SPY.
- SPYM's own hourly history has a gap, so SPYM is SPY's hourly bars scaled to SPYM's price, as in the report.
- Yahoo Finance daily prices for SPY (official open, close and dividends), scaled the same way, for the hold.

## Split

- **Train:** 2024-01-03 to 2025-06-30.
- **Test:** 2025-07-01 to 2026-11-30.

Fixed here, before anything runs.

## Candidates

All are long only, with one trade a day, a 60-minute range on 60-minute bars, a stop at the range low, no entry in the
last hour, and the fills, slippage and fees of the report.

| | Rule |
|---|---|
| A | The report's rule: target at twice the risk |
| B | Target at once the risk |
| C | Target at three times the risk |
| D | Rule A, but only on sessions when SPY's close on the session before is above the average of the 20 SPY closes ending on that session before (nothing from the trading session itself) |
| E | Rule A on the two funds only: XLF and SPYM |

Baseline G is not a candidate. It buys SPYM at every session's open and sells at that session's close, with the same
costs. This is the rule-free version of "trade only during the day".

## Selection

Each candidate starts with $500 on the first training session. The pick is the candidate with the highest end value
under the Questrade preset ($0 a trade, slippage only), the cheapest realistic one, on the training period. A tie goes
to the earlier letter. Nothing is tuned on the test period.

## Test

The pick alone starts again with $500 on the first test session. It runs under every fee preset and before costs. The
comparison is SPYM bought at that session's official open with the same preset's costs, then held, keeping its
dividends after the 15% US withholding. The other candidates' test numbers are printed too, for transparency only; the
verdict rests on the pick.

**Success** means the pick ends the test period above the hold under the same preset, after fees, at Questrade and at
least one other preset.

## If it fails

Stop. No further variants. Write a one-page verdict in `reports/verdict.md`.

## Also reported

SPY's return over the whole window split into its overnight part (close to next open, with dividends) and its
daytime part (open to close), from Yahoo's daily prices. A day trader holds only the daytime part.

## Not part of this attempt

No AI model is tested. A local language-model news filter was planned, but the cached Yahoo headlines are 10 a symbol
over about three weeks (11 to 30 Nov 2026). That is far too few to calibrate a probability, or to test one, out of
sample. Only the rules above are tested.
