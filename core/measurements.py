"""Measurement domain shared by provider results, Worker events and schema-9 storage."""
from __future__ import annotations

import math
from fractions import Fraction

MAX_COUNT = (1 << 63) - 1


def measured_tokens(value: object) -> int | None:
    """Preserve zero. An unreliable measurement is unknown, independently on each side."""
    return value if type(value) is int and 0 <= value <= MAX_COUNT else None


def valid_cost(value: object) -> bool:
    """Exclude booleans, coercible strings and numbers outside the storage domain."""
    if type(value) is int:
        return 0 <= value <= MAX_COUNT
    return type(value) is float and math.isfinite(value) and value >= 0


def add_cost_usd(balance: float, charge: float) -> float:
    """Add decimal amounts before converting the result to the schema-9 REAL."""
    if not valid_cost(balance) or not valid_cost(charge):
        raise ValueError("Invalid session cost.")
    return float(Fraction(str(balance)) + Fraction(str(charge)))
