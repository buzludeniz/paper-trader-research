# Out-of-sample test: results

Made 30 Nov 2026. Simulation: past results, not a forecast, not advice. Nothing is bought.

The plan, the split and the candidates are in [out-of-sample-plan.md](out-of-sample-plan.md), written before any of this ran (this repository starts from a single commit, so its history can't show that order). $500 at the start of each period. SPYM is SPY's hourly bars and daily prices scaled to SPYM's price (×0.11754), because SPYM's own hourly history on Yahoo has a gap.

## 1. Training period: choosing the rule (03 Jan 2024 to 30 Jun 2025, 373 sessions)

All five candidates under Questrade ($0 a trade). The SPYM hold over the same sessions ends at $665.17 (+33.0%).

| | Rule | End value | Return | Trades | Won |
|---|---|---:|---:|---:|---:|
| A | The report's rule: target at twice the risk | $200.03 | -60.0% | 334 | 38% |
| B | Target at once the risk | $205.21 | -59.0% | 334 | 38% |
| C | Target at three times the risk | $204.28 | -59.1% | 334 | 38% |
| D | Rule A, only after SPY closed above its 20-session average | $257.95 | -48.4% | 247 | 37% |
| E **(the pick)** | Rule A on the two funds only (XLF, SPYM) | $409.46 | -18.1% | 223 | 44% |

The pick is **E**, the highest end value under Questrade ($0 a trade).

## 2. Test period: the pick alone (01 Jul 2025 to 30 Nov 2026, 355 sessions)

| Fees | Rule end value | Rule return | SPYM hold | Hold return | Above the hold? |
|---|---:|---:|---:|---:|---|
| CIBC Investor's Edge ($6.95 a trade) | $62.92 | -87.4% | $580.68 | +16.1% | no |
| Questrade ($0 a trade) | $406.46 | -18.7% | $587.63 | +17.5% | no |
| Wealthsimple ($0, 1.5% conversion each way) | $51.88 | -89.6% | $581.02 | +16.2% | no |
| before costs (no fee, slippage or conversion) | $479.25 | -4.2% | $587.85 | +17.6% | no |

**The pick did not end above the hold under Questrade and another fee preset: the plan's bar is not met. Per the plan, no further variants are tried (see [verdict.md](verdict.md)).**

The hold keeps SPYM's dividends after the 15% US withholding a TFSA can't recover, and is valued at the last official close without being sold.

## 3. Every candidate on the test period (shown for transparency; the verdict rests on the pick)

Under Questrade ($0 a trade). The SPYM hold ends at $587.63 (+17.5%).

| | Rule | End value | Return | Trades |
|---|---|---:|---:|---:|
| A | The report's rule: target at twice the risk | $234.46 | -53.1% | 308 |
| B | Target at once the risk | $232.72 | -53.5% | 308 |
| C | Target at three times the risk | $238.86 | -52.2% | 308 |
| D | Rule A, only after SPY closed above its 20-session average | $280.57 | -43.9% | 196 |
| E | Rule A on the two funds only (XLF, SPYM) | $406.46 | -18.7% | 189 |

## 4. Baseline G: SPYM bought at every open and sold at every close

No rule at all: the daytime part of the market's return, with the same costs and sizing.

| Fees | Training end value | Test end value |
|---|---:|---:|
| CIBC Investor's Edge ($6.95 a trade) | $59.91 | $79.49 |
| Questrade ($0 a trade) | $396.61 | $340.50 |
| Wealthsimple ($0, 1.5% conversion each way) | $62.30 | $75.41 |
| before costs (no fee, slippage or conversion) | $547.38 | $474.17 |

## 5. Where SPY's return came from, 03 Jan 2024 to 30 Nov 2026

Over 730 sessions, from Yahoo's daily prices, before costs and tax:

| Part | Return |
|---|---:|
| Overnight (each close to the next open, dividends included) | +56.1% |
| Daytime (each open to its close) | +3.1% |
| Both | +60.9% |

A day trader is out of the market overnight, so the most a day trader could have had from the S&P 500 itself is the daytime part, before costs.

