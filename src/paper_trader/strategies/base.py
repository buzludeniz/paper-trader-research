"""The strategy plug-in interface.

A strategy turns price history into target portfolio weights. It never sees the
account and never places orders. It must not use tomorrow's prices either: what it
decides for a day may only depend on prices up to that day's close, and the engine
fills any change at the next day's open.

The engine checks this once per strategy, before it trades. On up to 20 sample days
it changes every later price and asks the strategy again. What it decided up to that
day must stay the same: if the decision for a day changes, the engine stops with an
error that names the strategy and that day. A sample can miss a strategy that looks
ahead on a few days only.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import pandas as pd

EXAMPLE_LABEL = "Textbook example for testing the tool. Not a recommendation."


class Strategy(ABC):
    #: short id used on the command line
    name: str = "strategy"
    #: one-line plain-language description
    description: str = ""
    label: str = EXAMPLE_LABEL

    @property
    @abstractmethod
    def symbols(self) -> list[str]:
        """Every symbol the strategy may hold."""

    @abstractmethod
    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """Desired weight of each symbol for each day (0..1, rows sum to at most 1).

        ``close`` holds total-return closing prices with one column per symbol. Row t
        of the result may only depend on rows <= t of ``close``. Cash is whatever is
        left over.
        """

    def rebalance_days(self, close: pd.DataFrame, targets: pd.DataFrame) -> pd.Series:
        """Days on whose close the portfolio is moved to the targets (filled next open).

        Default: whenever the targets change. The engine always rebalances on its first day.
        """
        filled = targets.fillna(-1.0)
        changed = filled.ne(filled.shift()).any(axis=1)
        if len(changed):
            changed.iloc[0] = False
        return changed

    def params(self) -> dict[str, Any]:
        return {}

    def describe(self) -> str:
        args = ", ".join(f"{k}={v}" for k, v in self.params().items())
        return f"{self.name}({args})"
