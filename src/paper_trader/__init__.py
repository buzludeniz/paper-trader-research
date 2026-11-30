"""paper-trader: backtest and paper-trade example strategies. Simulation only.

There is no broker connection anywhere in this package. Every trade is simulated
against public daily prices, and DRY_RUN cannot be turned off.
"""

from typing import Final

DRY_RUN: Final = True

__all__ = ["DRY_RUN"]
__version__ = "0.1.0"
