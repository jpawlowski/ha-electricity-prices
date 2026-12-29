"""
How the price of a source follows from the one at the exchange, learned from the prices it published.

A source with finished prices does not itemise everything it adds. It is VAT on the exchange price plus amounts that
may depend on the time of day, so `total = factor * exchange + amount of the quarter hour`. Where the known days do not
fit that within their rounding, there is nothing to derive a forecast from.

An amount may also differ between working days and weekends, which nothing shows while only one kind of day is known.
So the price is only told for the kinds of days among the known ones.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from statistics import fmean

MIN_DAYS_PER_SLOT = 2
MIN_SLOT_COVERAGE = 0.9
"""Share of the quarter hours of the day that need prices of two days."""
SLOTS_PER_DAY = 96
SATURDAY = 5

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
    weekends: frozenset[bool] = frozenset()
    """The kinds of days the amounts are known for: True for Saturday and Sunday."""

    def total(self, moment: datetime, exchange_price: float) -> float | None:
        """
        Return the price of the source at a moment given in the time of the home.

        None for a quarter hour of the day or a kind of day the known prices do not cover.

        Args:
            moment: The start of the interval.
            exchange_price: The price at the exchange.

        """
        if not self.amounts:
            return exchange_price
        if _is_weekend(moment) not in self.weekends or (amount := self.amounts.get(_slot(moment))) is None:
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
    of_kind: Counter[bool] = Counter()
    for moment, exchange, total in samples:
        of_kind[_is_weekend(moment)] += 1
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
    # A kind of day counts once about a whole day of it is known
    weekends = frozenset(kind for kind, count in of_kind.items() if count >= MIN_SLOT_COVERAGE * SLOTS_PER_DAY)
    return ElectricityPricesPriceLink(factor=factor, amounts=amounts, weekends=weekends)


def _is_weekend(moment: datetime) -> bool:
    return moment.weekday() >= SATURDAY


def _slot(moment: datetime) -> int:
    """Return the number of the quarter hour of the day a moment is in."""
    return moment.hour * 4 + moment.minute // 15
