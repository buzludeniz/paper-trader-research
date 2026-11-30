"""The day-trading bot: a 30-minute opening-range breakout rule, its intraday backtest,
a Monte Carlo on its past trades, a $500 trade screen, and a paper run every 30 minutes.

Signals and simulation only. Nothing here connects to a broker or places an order;
every fill is a row in a file. ``paper_trader.DRY_RUN`` stays on.
"""
