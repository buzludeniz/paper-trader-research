"""Strategy registry and plug-in loader.

Built-in examples are looked up by name. Your own strategy can be loaded with
``module.path:ClassName`` as long as it subclasses ``Strategy``.
"""

from __future__ import annotations

import importlib
from typing import Any

from .base import EXAMPLE_LABEL, Strategy
from .examples import BuyAndHold, MonthlyRebalance, Rsi2MeanReversion, SmaCrossover

REGISTRY: dict[str, type[Strategy]] = {
    cls.name: cls for cls in (BuyAndHold, SmaCrossover, MonthlyRebalance, Rsi2MeanReversion)
}
#: the example strategies compared against buy-and-hold in the sample report
EXAMPLES = ["sma_cross", "monthly_rebalance", "rsi2"]


def make_strategy(spec: str, **params: Any) -> Strategy:
    if ":" in spec:
        module_name, _, cls_name = spec.partition(":")
        cls = getattr(importlib.import_module(module_name), cls_name)
        if not (isinstance(cls, type) and issubclass(cls, Strategy)):
            raise TypeError(f"{spec} is not a Strategy subclass")
    else:
        try:
            cls = REGISTRY[spec]
        except KeyError:
            raise KeyError(f"Unknown strategy {spec!r}. Built-in: {', '.join(REGISTRY)}") from None
    return cls(**params)


def parse_params(pairs: list[str] | None) -> dict[str, Any]:
    """Turn ["fast=20", "risk_off=SHV"] into {"fast": 20, "risk_off": "SHV"}."""
    out: dict[str, Any] = {}
    for pair in pairs or []:
        key, sep, raw = pair.partition("=")
        if not sep:
            raise ValueError(f"Parameter {pair!r} must look like name=value")
        value: Any = raw
        for conv in (int, float):
            try:
                value = conv(raw)
                break
            except ValueError:
                continue
        out[key.strip()] = value
    return out


__all__ = [
    "EXAMPLE_LABEL",
    "EXAMPLES",
    "REGISTRY",
    "BuyAndHold",
    "MonthlyRebalance",
    "Rsi2MeanReversion",
    "SmaCrossover",
    "Strategy",
    "make_strategy",
    "parse_params",
]
