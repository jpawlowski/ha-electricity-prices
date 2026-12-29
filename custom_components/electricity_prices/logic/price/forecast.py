"""
How the price of a source follows from the one at the exchange, learned from the prices it published.

A source with finished prices does not itemise everything it adds. It is VAT on the exchange price plus amounts that
may depend on the time of day, so `total = factor * exchange + amount of the quarter hour`. Where the known days do not
fit that within their rounding, there is nothing to derive a forecast from.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from statistics import fmean

MIN_DAYS_PER_SLOT = 2
MIN_SLOT_COVERAGE = 0.9
"""Share of the quarter hours of the day that need prices of two days."""
SLOTS_PER_DAY = 96

# What a factor can be: VAT, at most with a percentage margin
MIN_FACTOR = 0.95
MAX_FACTOR = 1.6

MIN_TOLERANCE = 0.002
RELATIVE_TOLERANCE = 0.01
MAX_OUTLIERS = 0.01
"""Share of the intervals that may miss the model by more than the tolerance."""


@dataclass(frozen=True, slots=True)
class ElectricityPricesPriceLink:
    """What a household pays per kWh as a function of the exchange price. The default is the exchange price itself."""

    factor: float = 1.0
    amounts: dict[int, float] = field(default_factory=dict)
    """The amount of each quarter hour of the day, by its number; without any, none."""

    def total(self, moment: datetime, exchange_price: float) -> float | None:
        """
        Return the price of the source at a moment given in the time of the home, or None for an unknown quarter hour.

        Args:
            moment: The start of the interval.
            exchange_price: The price at the exchange.

        """
        if not self.amounts:
            return exchange_price
        if (amount := self.amounts.get(_slot(moment))) is None:
            return None
        return round(self.factor * exchange_price + amount, 6)


def fit_price_link(samples: Iterable[tuple[datetime, float, float]]) -> ElectricityPricesPriceLink | None:
    """
    Return how the price follows from the exchange price, or None if the known prices do not say.

    Args:
        samples: Of each known interval its start in the time of the home, the exchange price and the price.

    """
    slots: dict[int, list[tuple[float, float]]] = defaultdict(list)
    days: dict[int, set[date]] = defaultdict(set)
    for moment, exchange, total in samples:
        slots[_slot(moment)].append((exchange, total))
        days[_slot(moment)].add(moment.date())
    complete = sum(len(dates) >= MIN_DAYS_PER_SLOT for dates in days.values())
    if complete < MIN_SLOT_COVERAGE * SLOTS_PER_DAY:
        return None

    # Only differences within a quarter hour of the day count, so its amount drops out
    covariance = variance = 0.0
    for values in slots.values():
        exchange_mean = fmean(exchange for exchange, _ in values)
        total_mean = fmean(total for _, total in values)
        covariance += sum((exchange - exchange_mean) * (total - total_mean) for exchange, total in values)
        variance += sum((exchange - exchange_mean) ** 2 for exchange, _ in values)
    if variance <= 0:
        return None
    factor = covariance / variance
    if not MIN_FACTOR <= factor <= MAX_FACTOR:
        return None

    amounts = {slot: fmean(total - factor * exchange for exchange, total in values) for slot, values in slots.items()}
    residuals = [
        abs(total - factor * exchange - amounts[slot]) for slot, values in slots.items() for exchange, total in values
    ]
    magnitude = fmean(abs(total) for values in slots.values() for _, total in values)
    tolerance = max(MIN_TOLERANCE, RELATIVE_TOLERANCE * magnitude)
    if sum(residual > tolerance for residual in residuals) > MAX_OUTLIERS * len(residuals):
        return None
    return ElectricityPricesPriceLink(factor=factor, amounts=amounts)


def _slot(moment: datetime) -> int:
    """Return the number of the quarter hour of the day a moment is in."""
    return moment.hour * 4 + moment.minute // 15
