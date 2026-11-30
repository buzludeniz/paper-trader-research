"""What a trade costs at each broker, and how a small account is sized.

Fee presets (US-listed stocks, USD):

    cibc          CIBC Investor's Edge: $6.95 a trade
    questrade     Questrade: $0 a trade
    wealthsimple  Wealthsimple: $0 a trade, plus 1.5% currency conversion on each side
                  (a plain account holds CAD and converts every US trade)
    free          no fee, no slippage, no conversion: the rule's result before costs

Slippage: every market fill is worse than the bar's price by 0.05% or one cent a share,
whichever is more. A cent matters on a $3 stock (0.3%), so a flat percentage would
flatter cheap stocks. A target is a limit order and fills at the target price exactly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class FeePreset:
    name: str
    label: str
    per_trade: float  # dollars per buy or sell
    fx: float = 0.0  # currency conversion, fraction of the traded value, each side
    slippage_pct: float = 0.0005
    slippage_cents: float = 0.01

    def slip(self, price: float) -> float:
        """Dollars per share a market fill loses to the spread and to slippage."""
        return max(price * self.slippage_pct, self.slippage_cents)

    def buy_price(self, price: float) -> float:
        return price + self.slip(price)

    def sell_price(self, price: float) -> float:
        return max(price - self.slip(price), 0.0)


PRESETS: dict[str, FeePreset] = {
    "cibc": FeePreset("cibc", "CIBC Investor's Edge ($6.95 a trade)", 6.95),
    "questrade": FeePreset("questrade", "Questrade ($0 a trade)", 0.0),
    "wealthsimple": FeePreset("wealthsimple", "Wealthsimple ($0, 1.5% conversion each way)", 0.0, fx=0.015),
}
FREE = FeePreset("free", "before costs (no fee, slippage or conversion)", 0.0, 0.0, 0.0, 0.0)


def preset(name: str) -> FeePreset:
    key = name.strip().lower()
    if key == "free":
        return FREE
    if key not in PRESETS:
        raise ValueError(f"Unknown fee preset {name!r}. Choose one of: {', '.join(PRESETS)}")
    return PRESETS[key]


#: Part of the account kept back on top of the round-trip fees, for a price that moves
#: between the alert and the fill and for the conversion charge.
CUSHION = 0.02


@dataclass(frozen=True)
class Sizing:
    cash: float
    buffer: float  # kept in cash: both fees plus the cushion
    amount: float  # what is spent on shares, conversion included
    shares: int
    price: float  # the price the shares were counted at, slippage included

    @property
    def cost(self) -> float:
        return self.shares * self.price


def size_trade(cash: float, price: float, fees: FeePreset, cushion: float = CUSHION) -> Sizing:
    """Whole shares to buy with ``cash`` at about ``price``, keeping a buffer back."""
    buffer = 2 * fees.per_trade + cushion * cash
    amount = max(cash - buffer, 0.0)
    px = fees.buy_price(price)
    shares = int(math.floor(amount / (px * (1 + fees.fx)))) if px > 0 else 0
    return Sizing(cash=cash, buffer=buffer, amount=amount, shares=max(shares, 0), price=px)
