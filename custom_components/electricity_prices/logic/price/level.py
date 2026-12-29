"""Price level of each quarter hour against the average of the three days before it."""

from collections import deque
from datetime import datetime, timedelta

from custom_components.electricity_prices.logic.const import (
    PRICE_LEVEL_CHEAP,
    PRICE_LEVEL_EXPENSIVE,
    PRICE_LEVEL_NORMAL,
    PRICE_LEVEL_VERY_CHEAP,
    PRICE_LEVEL_VERY_EXPENSIVE,
)

LEVEL_WINDOW = timedelta(hours=72)
LEVEL_WINDOW_INTERVALS = 288
LEVEL_MIN_COVERAGE = 0.9
"""Share of the window that must have prices; below it the average would describe other days than it claims."""

VERY_CHEAP_MAX = 0.60
CHEAP_MAX = 0.90
EXPENSIVE_MIN = 1.15
VERY_EXPENSIVE_MIN = 1.40


def classify_level(price: float, average: float) -> str | None:
    """Return the level of `price` against `average`, or None for an average of zero."""
    if average == 0:
        return None
    # Equals price / average for a positive average, and keeps "dearer" above 1 for a negative one
    ratio = 1 + (price - average) / abs(average)
    if ratio <= VERY_CHEAP_MAX:
        return PRICE_LEVEL_VERY_CHEAP
    if ratio <= CHEAP_MAX:
        return PRICE_LEVEL_CHEAP
    if ratio < EXPENSIVE_MIN:
        return PRICE_LEVEL_NORMAL
    if ratio < VERY_EXPENSIVE_MIN:
        return PRICE_LEVEL_EXPENSIVE
    return PRICE_LEVEL_VERY_EXPENSIVE


def calculate_levels(prices: list[tuple[datetime, float]]) -> list[str | None]:
    """
    Return the level of every quarter hour, by the rule Tibber applies to its own prices.

    Args:
        prices: Start in UTC and price of each quarter hour, sorted by start.

    Returns:
        One level per price, or None where the 72 hours before it are not covered well enough.

    """
    levels: list[str | None] = []
    window: deque[tuple[datetime, float]] = deque()
    for start, price in prices:
        while window and window[0][0] < start - LEVEL_WINDOW:
            window.popleft()
        if len(window) < LEVEL_WINDOW_INTERVALS * LEVEL_MIN_COVERAGE:
            levels.append(None)
        else:
            levels.append(classify_level(price, sum(value for _, value in window) / len(window)))
        window.append((start, price))
    return levels
