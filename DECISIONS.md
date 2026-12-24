# Decisions

The choices behind the simulator and the reports, and why each was made.

- **Prices from Yahoo through yfinance**, cached in `data/cache/` (gitignored). Stooq shows a bot check, which isn't
  bypassed. On a rate limit or fetch error the run logs it and uses the cache. Daily prices then end, for every symbol,
  where that cache ends: a day without one symbol's price would read as a signal, and the paper ledger never goes back
  to a day. `paper-trader fetch` is only the download, so it reports the error instead. `paper-trader oos` has a fixed
  test period, so it stops with an error when a cache ends before that period does.
- **Fills at the next bar's open**, with slippage of 0.05% or 1¢ a share, whichever is more, and each preset's fee and
  conversion on every trade. When one bar reaches both the stop and the target, the stop counts first. A daily rule's
  sales come first, then its buys: the largest weight first, equal weights by name.
- **The hold uses official prices.** It buys at the first official daily open, not the first bar's open, and is valued
  at each official close, not the last intraday bar.
- **Dividends** are paid on the ex-date to shares held the night before, after 15% US withholding (what a TFSA can't
  recover), and converted where the preset converts. Intraday bars aren't dividend-adjusted, so the rule's trades need
  no adjustment.
- **The hold isn't sold at the end.** The day-trade report states what selling would cost.
- **The NYSE calendar** includes holidays, early closes and the one-off closures since 2001 (`SPECIAL_CLOSURES`). It
  matches all 6,515 of SPY's daily sessions on Yahoo since 2001.
- **SPYM is the benchmark** because a $500 account can buy whole shares of it. In the two-year runs, SPY's bars,
  prices and dividends stand in for it, scaled to SPYM's price, because SPYM's own hourly history has a gap.
- **The out-of-sample split** was fixed before the run. Training: 3 Jan 2024 to 30 Jun 2025. Test: 1 Jul 2025 to 30 Nov
  2026. The pick goes by the end value under Questrade, with ties to the earlier letter.
- **The news filter was not tested.** A local language model scoring headlines was planned. The free headlines on hand
  were 10 per symbol over about three weeks: too few to calibrate or to test out of sample. So no AI model was tested,
  and the README says so.
- **The replay page** defaults to the dark theme. It is committed: it carries the simulated trades, the account values
  and the resampled paths, not Yahoo's raw bars.
- **The README's message** is the author's: "you will almost never beat the market using an AI model". The README
  states it as the repo's point, and says plainly that only rules were tested.
